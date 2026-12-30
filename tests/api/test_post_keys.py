import asyncio
from datetime import timedelta

from sqlalchemy import func, update

from src.main import app
from src.models.model_activity import PostReceipt
from tests.api.workflow_helpers import new_task, ok


def test_every_post_documents_key():
    routes = {path: item["post"] for path, item in app.openapi()["paths"].items() if "post" in item}
    assert len(routes) == 12
    for path, operation in routes.items():
        assert any(
            p["in"] == "header" and p["name"].lower() == "idempotency-key" for p in operation["parameters"]
        ), path


async def test_auth_keys_never_replay_credentials(ac):
    key = {"Idempotency-Key": "request-1"}
    registration = {"email": "new@test.com", "password": "Secret!135"}
    ok(await ac.post("/api/v1/users/register", headers=key, json=registration), 201)
    assert (await ac.post("/api/v1/users/register", headers=key, json=registration)).status_code == 409
    credentials = {"username": registration["email"], "password": registration["password"]}
    ok(await ac.post("/api/v1/users/login", headers=key, data=credentials))
    duplicate = await ac.post("/api/v1/users/login", headers=key, data=credentials)
    assert duplicate.status_code == 409 and not duplicate.cookies and "access_token" not in duplicate.text
    first = ok(await ac.post("/api/v1/jwt/refresh", headers=key))
    duplicate = await ac.post("/api/v1/jwt/refresh", headers=key)
    assert duplicate.status_code == 409 and not duplicate.cookies
    bearer = {**key, "Authorization": "Bearer " + first["access_token"]}
    for _ in range(2):
        ok(await ac.post("/api/v1/users/logout", headers=bearer))
    assert (await ac.get("/api/v1/users/me", headers=bearer)).status_code == 401


async def test_teams_join_and_members(admin_client, user_client, test_user):
    key = {"Idempotency-Key": "same"}
    data = {"name": "First", "invite_code": "code1"}
    url = "/api/v1/admin/create-team"
    a, b = await asyncio.gather(*(admin_client.post(url, json=data, headers=key) for _ in range(2)))
    assert ok(a, 201) == ok(b, 201)
    assert (await admin_client.post(url, json={**data, "name": "Other"}, headers=key)).status_code == 409
    join = "/api/v1/users/join-team?invite_code=code1"
    one = ok(await user_client.post(join, headers=key), 201)
    assert one == ok(await user_client.post(join, headers=key), 201)
    assert set(one) == {"id", "team_id", "user_id", "role"}
    other = ok(await admin_client.post(url, json={"name": "Second", "invite_code": "code2"}), 201)
    members = f"/api/v1/teams/{other['id']}/members"
    args = {"headers": key, "json": {"user_id": test_user["id"]}}
    created = ok(await admin_client.post(members, **args), 201)
    assert created == ok(await admin_client.post(members, **args), 201)
    assert len(ok(await admin_client.get(members))["members"]) == 1
    assert len(ok(await user_client.get("/api/v1/users/me?limit=1&offset=1"))["teams"]) == 1
    assert ok(await user_client.get("/api/v1/users/me?search=SeCoNd"))["teams"][0]["team"]["id"] == other["id"]


async def test_stage_retries_rollback_and_conflict(workflow):
    w = workflow
    url = w.base + "/stage/create-stage"
    headers = {**w.manager, "Idempotency-Key": "stage"}
    invalid = await w.client.post(url, headers=headers, json={"name": "Try", "position": 999})
    assert invalid.status_code >= 400
    responses = await asyncio.gather(
        *(w.client.post(url, headers=headers, json={"name": "Try"}) for _ in range(3))
    )
    assert len({ok(r, 201)["id"] for r in responses}) == 1
    assert (await w.client.post(url, headers=headers, json={"name": "Changed"})).status_code == 409
    assert len(ok(await w.client.get(w.base + "/stage", headers=w.admin))["stages"]) == len(w.stages) + 1


async def test_comment_and_attachment_parallel_retries(workflow):
    w = workflow
    task = await new_task(w)
    base = f"{w.base}/tasks/{task['id']}"
    headers = {**w.employee, "Idempotency-Key": "same"}
    for suffix, payload, changed in (
        ("/comments", {"json": {"text": "Hi%"}}, {"json": {"text": "Hi"}}),
        ("/attachments", {"files": {"file": ("Hi%.txt", b"a")}}, {"files": {"file": ("Hi%.txt", b"b")}}),
    ):
        url = base + suffix
        responses = await asyncio.gather(*(w.client.post(url, headers=headers, **payload) for _ in range(3)))
        assert len({ok(r, 201)["id"] for r in responses}) == 1
        assert (await w.client.post(url, headers=headers, **changed)).status_code == 409
        assert len(ok(await w.client.get(url + "?search=hi%25", headers=w.admin))) == 1
        assert ok(await w.client.get(url + "?search=absent", headers=w.admin)) == []
        assert len(ok(await w.client.get(url, headers=w.admin))) == 1
    assert len(ok(await w.client.get(w.base + "/audit?search=attachment", headers=w.admin))) == 1


async def test_expired_receipt_allows_new_action(workflow):
    w = workflow
    task = await new_task(w)
    path = f"{w.base}/tasks/{task['id']}/comments"
    args = {"headers": {**w.employee, "Idempotency-Key": "short"}, "json": {"text": "retry"}}
    original = ok(await w.client.post(path, **args), 201)
    async with w.sessions() as session:
        await session.execute(update(PostReceipt).values(created_at=func.now() - timedelta(days=2)))
        await session.commit()
    assert original["id"] != ok(await w.client.post(path, **args), 201)["id"]


async def test_key_scope_and_permission_recheck(workflow):
    w = workflow
    task = await new_task(w)
    path = f"{w.base}/tasks/{task['id']}/comments"
    data = {"text": "same text"}
    key = {"Idempotency-Key": "repeat"}
    a = ok(await w.client.post(path, headers={**w.manager, **key}, json=data), 201)
    b = ok(await w.client.post(path, headers={**w.employee, **key}, json=data), 201)
    assert a["id"] != b["id"]
    assert (await w.client.delete(f"{w.base}/members/{w.ids.manager}", headers=w.admin)).status_code == 204
    denied = await w.client.post(path, headers={**w.manager, **key}, json=data)
    assert denied.status_code == 404
    for value in ("", " ", "x" * 129):
        r = await w.client.post(path, headers={**w.admin, "Idempotency-Key": value}, json=data)
        assert r.status_code == 422
