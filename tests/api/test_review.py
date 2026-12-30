import asyncio
from pathlib import Path

import pytest
from dotenv import dotenv_values

from src.main import app
from src.scheme.schemas_task_stage import TransitionReplaceRequest
from tests.api.workflow_helpers import new_task, ok
from tools.local_env import generate


def test_compose_env_generation(tmp_path):
    template = Path("src/.env.example").read_text(encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / ".env.example").write_text(template, encoding="utf-8")
    generate(tmp_path)
    path = tmp_path / ".env"
    values = dotenv_values(path)
    assert len(values["APP_CONFIG__JWT__SECRET_KEY"]) >= 32
    assert values["POSTGRES_PASSWORD"] in values["DOCKER_DB_URL"]
    assert values["PGADMIN_PASSWORD"] and values["PGADMIN_PASSWORD"] != "admin123"
    with pytest.raises(FileExistsError):
        generate(tmp_path)
    assert dotenv_values(path) == values


def test_workload_contract_has_no_get_body():
    operation = app.openapi()["paths"]["/api/v1/teams/{team_id}/reports/workload"]["get"]
    assert "requestBody" not in operation
    query = {p["name"] for p in operation["parameters"] if p["in"] == "query"}
    assert {"executor_user_id", "overdue_deadline", "limit", "offset", "search"} <= query


async def test_transition_snapshot_rejects_competing_writes(workflow):
    w = workflow
    url = w.base + "/stage"
    board = ok(await w.client.get(url + "/board", headers=w.manager))
    ids = [s["id"] for s in board["stages"]]
    original = {
        "expected_stage_ids": ids,
        "expected_transitions": list(reversed(board["transitions"])),
    }

    async def save(privileged):
        edge = dict(from_stage_id=ids[0], to_stage_id=ids[1], requires_privilege=privileged)
        return await w.client.put(url + "/transitions", headers=w.manager,
                                  json={**original, "transitions": [edge]})

    results = await asyncio.gather(save(True), save(False))
    assert sorted(r.status_code for r in results) == [200, 409]
    winner = next(r.json() for r in results if r.status_code == 200)
    assert ok(await w.client.get(url + "/transitions", headers=w.manager)) == winner
    ok(await w.client.patch(url + f"/{ids[1]}/position", headers=w.manager, json={"position": 2}))
    stale = await w.client.put(url + "/transitions", headers=w.manager,
                               json={"expected_stage_ids": ids, "transitions": []})
    assert stale.status_code == 409
    assert ok(await w.client.get(url + "/transitions", headers=w.manager))["transitions"]


async def test_history_offset_workload_and_compatibility(workflow):
    w = workflow
    task = await new_task(w)
    task_id = task["id"]
    ok(await w.client.patch(f"{w.base}/tasks/update-task/{task_id}", headers=w.manager,
                            json={"title": "Updated"}))
    for url in (w.base + "/audit", f"{w.base}/tasks/{task_id}/history"):
        events = ok(await w.client.get(url, headers=w.admin))
        assert len(events) == 2
        assert ok(await w.client.get(url + "?offset=1&limit=1", headers=w.admin)) == events[1:]
    old = f"/api/v1/teams/tasks/{task_id}/history?team_id={w.ids.team}"
    assert ok(await w.client.get(old, headers=w.employee)) == events
    path = w.base + "/reports/workload"
    report = ok(await w.client.get(path, headers=w.admin, params={"executor_user_id": w.ids.employee}))
    assert report[0]["active"] == 1
    assert report[0]["overdue_deadline"] == 0
    assert ok(await w.client.get(path + "?search=absent", headers=w.manager)) == []
    old_config = f"/api/v1/admin/teams/{w.ids.team}/config"
    assert ok(await w.client.get(old_config, headers=w.employee)) == ok(
        await w.client.get(w.base + "/config", headers=w.employee)
    )


async def test_concurrent_member_receipt(team, admin_client, test_user):
    url = f"/api/v1/teams/{team['id']}/members"
    args = {"headers": {"Idempotency-Key": "parallel-member"}, "json": {"user_id": test_user["id"]}}
    responses = await asyncio.gather(*(admin_client.post(url, **args) for _ in range(3)))
    assert len({ok(r, 201)["id"] for r in responses}) == 1
    assert len(ok(await admin_client.get(url))["members"]) == 1


async def test_chat_filter_and_attachment_alias(workflow):
    w = workflow
    task = await new_task(w)
    url = f"{w.base}/tasks/{task['id']}"
    for text in ("One", "Two%"):
        ok(await w.client.post(url + "/comments", json={"text": text}, headers=w.employee), 201)
    items = ok(await w.client.get(url + "/comments", params={"search": "%"}, headers=w.employee))
    assert [row["text"] for row in items] == ["Two%"]
    item = ok(await w.client.post(url + "/attachments/", headers=w.manager,
                                  files={"file": ("sample.txt", b"sample")}), 201)
    for suffix in ("/attachments/", "/attachments"):
        assert ok(await w.client.get(url + suffix, headers=w.employee)) == [item]


def test_empty_snapshot_is_distinct_from_no_snapshot():

    payload = {"transitions": [], "expected_stage_ids": [1, 2], "expected_transitions": []}
    assert TransitionReplaceRequest.model_validate(payload).model_dump() == payload
