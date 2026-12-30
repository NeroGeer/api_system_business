from collections import Counter

from sqlalchemy import text, update

from src.database.team_config import RETURN_REASON_REQUIRED
from src.models.model_team import TeamConfig
from tests.api.workflow_helpers import new_task, ok, stage


async def test_default_board_filters_and_ties(workflow, database):
    w = workflow
    _, engine = database
    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO tasks(team_id,stage_id,title,description,deadline,deleted_at)
            SELECT s.team_id,s.id,'Card '||n,'test',now(),
                   CASE WHEN n=16 THEN now() END
            FROM team_task_stages s CROSS JOIN generate_series(1,16) n
            WHERE s.position < 3 OR (s.position=3 AND n<=3)
            ORDER BY s.id,n
        """))
    url = f"/api/v1/teams/{w.ids.team}/tasks"

    async def get(**params):
        return ok(await w.client.get(url, params={"view": "flat", **params}, headers=w.employee))

    rows = await get()
    assert {row["team_id"] for row in rows} == {w.ids.team}
    assert Counter(row["stage"]["position"] for row in rows) == {0: 10, 1: 10, 2: 10, 3: 3}
    assert len(await get(limit=20, offset=0)) == 20
    stage_id = w.stages[1]["id"]
    page = await get(stage_id=stage_id, limit=4, offset=10)
    assert {row["stage"]["id"] for row in page} == {stage_id}
    assert [row["title"] for row in page] == ["Card 11", "Card 12", "Card 13", "Card 14"]
    assert await get(stage_id=stage_id, offset=15) == []
    assert len(await get(stage_id=stage_id, search="Card 15")) == 1
    assert await get(stage_id=w.stages[-1]["id"]) == []
    assert await get(stage_id=999999) == []
    for params in ({"limit": 0}, {"limit": 201}, {"offset": -1}):
        assert (await w.client.get(url, headers=w.manager, params=params)).status_code == 422
    assert (await w.client.get(url, headers=w.outsider)).status_code in (403, 404)


async def test_reorder_preserves_position_rules_and_task_ids(workflow):
    w = workflow
    path = w.base + "/stage"
    ids = [s["id"] for s in w.stages]
    wanted = [ids[0], ids[2], ids[3], ids[1], ids[4]]
    edges = [dict(from_stage_id=a, to_stage_id=b, requires_privilege=i == 1)
             for i, (a, b) in enumerate(zip(ids, ids[1:]))]
    edges.append(dict(from_stage_id=ids[0], to_stage_id=ids[2], requires_privilege=False))
    result = ok(await w.client.put(path + "/transitions", headers=w.manager, json={"transitions": edges}))
    task = await new_task(w)
    ok(await stage(w, task["id"], ids[2]))

    async def rules(order):
        board = ok(await w.client.get(path + "/board", headers=w.manager))
        assert [s["id"] for s in board["stages"]] == order
        assert ok(await w.client.get(path + "/transitions", headers=w.manager))["transitions"] == board["transitions"]
        return [(order.index(e["from_stage_id"]), order.index(e["to_stage_id"]), e["requires_privilege"])
                for e in board["transitions"]]

    before = await rules(ids)
    assert len(before) == len(result["transitions"]) == 5
    body = {"expected_stage_ids": ids, "stage_ids": wanted}
    for _ in range(2):
        ok(await w.client.put(path + "/order", headers=w.manager, json=body))
        assert await rules(wanted) == before
    current = ok(await w.client.get(f"{w.base}/tasks/{task['id']}", headers=w.manager))
    assert current["stage"]["id"] == ids[2] and current["stage"]["position"] == 1
    ok(await w.client.patch(f"{path}/{ids[1]}/position", headers=w.manager, json={"position": 1}))
    assert await rules(ids) == before


async def test_manager_return_reason_and_rollback(workflow):
    w = workflow
    async with w.sessions() as session:
        await session.execute(
            update(TeamConfig)
            .where(TeamConfig.name == RETURN_REASON_REQUIRED, TeamConfig.team_id.is_(None))
            .values(enabled=True)
        )
        await session.commit()
    task = await new_task(w)
    task_id = task["id"]
    ok(await stage(w, task_id, w.stages[1]["id"], headers_=w.manager))
    response = await stage(w, task_id, w.stages[0]["id"], headers_=w.manager)
    assert response.status_code == 422
    assert response.json()["detail"] == "Return reason is required"
    current = ok(await w.client.get(f"{w.base}/tasks/{task_id}", headers=w.manager))
    assert current["stage"]["position"] == 1
    returned = ok(await stage(w, task_id, w.stages[0]["id"], headers_=w.manager, return_reason="Needs review"))
    assert returned["stage"]["position"] == 0
    notes = ok(await w.client.get(f"{w.base}/tasks/{task_id}/return-reasons", headers=w.manager))
    assert [item["text"] for item in notes] == ["Needs review"]


async def test_shortcut_cannot_replace_primary_path(workflow):
    w = workflow
    url = w.base + "/stage/transitions"
    before = ok(await w.client.get(url, headers=w.admin))
    ids = [s["id"] for s in w.stages]
    links = [dict(from_stage_id=ids[a], to_stage_id=ids[b], requires_privilege=False)
             for a, b in [(0, 2), (2, 1), (2, 3), (3, 4)]]
    response = await w.client.put(url, headers=w.manager, json={"transitions": links})
    assert response.status_code == 422
    assert ok(await w.client.get(url, headers=w.admin)) == before


async def test_return_without_notes_and_insert_stage(workflow):
    w = workflow
    task = await new_task(w)
    ok(await stage(w, task["id"], w.stages[1]["id"]))
    ok(await w.client.patch(f"/api/v1/admin/teams/{w.ids.team}/config", headers=w.admin,
                            json={"comments_enabled": False}))
    result = ok(await stage(w, task["id"], w.stages[0]["id"]))
    assert result["stage"]["position"] == 0

    url = w.base + "/stage"
    before = ok(await w.client.get(url + "/board", headers=w.manager))
    a, b = [s["id"] for s in before["stages"][:2]]
    inserted = ok(await w.client.post(url + "/create-stage", headers=w.manager,
                                      json={"position": 1, "name": "Planning"}), 201)
    board = ok(await w.client.get(url + "/board", headers=w.manager))
    pairs = {(e["from_stage_id"], e["to_stage_id"]) for e in board["transitions"]}
    assert (a, inserted["id"]) in pairs and (inserted["id"], b) in pairs
    assert (a, b) not in pairs
