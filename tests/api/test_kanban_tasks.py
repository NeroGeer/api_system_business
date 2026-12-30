import asyncio

import pytest
from sqlalchemy import text

from tests.api.workflow_helpers import new_task, ok, stage


async def column(w, stage_id, headers=None, **params):
    response = await w.client.get(w.base + "/tasks", headers=headers or w.manager,
                                  params={"view": "columns", "stage_id": stage_id, **params})
    return ok(response)["columns"][0]


async def reorder(w, task_id, headers=None, **placement):
    return await w.client.patch(f"{w.base}/tasks/update-task/{task_id}/position",
                                headers=headers or w.manager, json=placement)


def ids(page):
    return [task["id"] for task in page["items"]]


async def test_filter_before_pagination_and_cursor_scope(workflow, database):
    w = workflow
    open_id, work_id = [s["id"] for s in w.stages[:2]]
    _, engine = database
    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO tasks(team_id,stage_id,title,description,deadline,executor_user_id,relative_position)
            SELECT :team, :stage, 'Card ' || n, 'test',
                CASE WHEN n <= 24 THEN '2030-01-01T23:59:59Z'::timestamptz ELSE '2030-01-02Z'::timestamptz END,
                CASE WHEN n % 2 = 0 THEN CAST(:employee AS integer) ELSE CAST(:other AS integer) END, n * 1000
            FROM generate_series(1,30) n
        """), {"team": w.ids.team, "stage": open_id, "employee": w.ids.employee, "other": w.ids.other})
    filters = {"only_my": True, "start_date": "2030-01-01", "end_date": "2030-01-01"}
    board = ok(await w.client.get(w.base + "/tasks", headers=w.employee, params={"view": "columns", **filters}))["columns"]
    first = board[0]
    assert first["total_count"] == 12 and len(first["items"]) == 10
    assert all(c["total_count"] == 0 for c in board[1:])
    next_page = await column(w, open_id, w.employee, **filters, cursor=first["next_cursor"])
    assert [t["title"] for t in next_page["items"]] == ["Card 22", "Card 24"]
    assert next_page["next_cursor"] is None and next_page["total_count"] == 12
    for changed in ({"stage_id": work_id}, {"end_date": "2030-01-02"}, {"only_my": False}):
        params = {"stage_id": open_id, **filters, "cursor": first["next_cursor"], **changed}
        assert (await w.client.get(w.base + "/tasks", headers=w.employee, params=params)).status_code == 422
    params = {"stage_id": open_id, **filters, "cursor": first["next_cursor"]}
    assert (await w.client.get(w.base + "/tasks", headers=w.other, params=params)).status_code == 422
    token = first["next_cursor"]
    params["cursor"] = ("A" if token[0] != "A" else "B") + token[1:]
    assert (await w.client.get(w.base + "/tasks", headers=w.employee, params=params)).status_code == 422
    explicit = await column(w, open_id, executor_user_id=w.ids.other, limit=3)
    assert explicit["total_count"] == 15 and len(explicit["items"]) == 3


async def test_reorder_and_cross_stage_use_absolute_neighbors(workflow):
    w = workflow
    open_id, work_id = [s["id"] for s in w.stages[:2]]
    a, b, hidden, c = [await new_task(w) for _ in range(4)]
    ok(await w.client.patch(f"{w.base}/tasks/update-task/{hidden['id']}/executor",
                           headers=w.manager, json={"executor_user_id": w.ids.other}))
    assert ids(await column(w, open_id)) == [c["id"], hidden["id"], b["id"], a["id"]]
    moved = ok(await reorder(w, a["id"], headers=w.employee, after_task_id=c["id"]))
    assert moved["change_stage_at"] == a["change_stage_at"]
    assert isinstance(moved["relative_position"], str)
    assert ids(await column(w, open_id)) == [c["id"], a["id"], hidden["id"], b["id"]]
    assert ok(await w.client.get(f"{w.base}/tasks/{a['id']}/transactions", headers=w.manager)) == []
    ok(await reorder(w, c["id"], position="end"))
    ok(await reorder(w, b["id"], position="start"))
    assert ids(await column(w, open_id)) == [b["id"], a["id"], hidden["id"], c["id"]]
    moved = ok(await stage(w, a["id"], work_id, position="end"))
    assert ids(await column(w, work_id)) == [a["id"]]
    assert moved["change_stage_at"] != a["change_stage_at"]
    ok(await stage(w, b["id"], work_id, before_task_id=a["id"]))
    ok(await stage(w, c["id"], work_id, after_task_id=a["id"]))
    assert ids(await column(w, work_id)) == [b["id"], a["id"], c["id"]]
    assert ids(await column(w, open_id)) == [hidden["id"]]
    closed = ok(await stage(w, a["id"], w.stages[-1]["id"], headers_=w.manager, grade=5, position="start"))
    assert closed["grade"] == 5 and closed["executor_user_id"] is None and closed["close_date"]


async def test_cursor_survives_moving_and_deleting_page_boundary(workflow):
    w = workflow
    open_id, work_id = [s["id"] for s in w.stages[:2]]
    tasks = [await new_task(w) for _ in range(5)]
    first = await column(w, open_id, limit=2)
    boundary = first["items"][-1]
    ok(await stage(w, boundary["id"], work_id, position="start"))
    second = await column(w, open_id, cursor=first["next_cursor"], limit=2)
    assert ids(second) == [tasks[2]["id"], tasks[1]["id"]]
    assert second["total_count"] == 4
    unassigned = await new_task(w, assigned=False)
    first = await column(w, open_id, limit=1)
    assert ids(first) == [unassigned["id"]]
    assert (await w.client.delete(f"{w.base}/tasks/delete-task/{unassigned['id']}", headers=w.manager)).status_code == 204
    assert ids(await column(w, open_id, cursor=first["next_cursor"], limit=1)) == [tasks[4]["id"]]
    first = await column(w, open_id, limit=1)
    ok(await reorder(w, tasks[4]["id"], position="end"))
    later = await column(w, open_id, cursor=first["next_cursor"])
    assert ids(later) == [tasks[2]["id"], tasks[1]["id"], tasks[0]["id"], tasks[4]["id"]]


async def test_placement_validation_and_permissions(workflow, database):
    w = workflow
    a, b = [await new_task(w) for _ in range(2)]
    target = w.stages[1]["id"]
    for data in ({}, {"position": "middle"}, {"before_task_id": True},
                 {"position": "start", "before_task_id": b["id"]},
                 {"before_task_id": a["id"]}, {"after_task_id": 999999}):
        assert (await reorder(w, a["id"], **data)).status_code == 422
    ok(await reorder(w, a["id"], headers=w.other, position="end"))
    assert (await reorder(w, a["id"], headers=w.outsider, position="end")).status_code in (403, 404)
    assert (await stage(w, a["id"], target, before_task_id=b["id"])).status_code == 422
    assert (await stage(w, a["id"], target, position="start", after_task_id=b["id"])).status_code == 422
    assert (await stage(w, a["id"], target, position=None)).status_code == 422
    assert ids(await column(w, target)) == []
    assert (await w.client.get(f"{w.base}/tasks/{a['id']}/transactions", headers=w.manager)).json() == []
    ok(await stage(w, b["id"], target, position="start"))
    assert (await reorder(w, a["id"], after_task_id=b["id"])).status_code == 422
    _, engine = database
    async with engine.begin() as conn:
        foreign = await conn.scalar(text("""INSERT INTO tasks(team_id,stage_id,title,description,deadline)
            SELECT team_id,id,'Foreign','test',now() FROM team_task_stages
            WHERE team_id=:team AND position=0 RETURNING id"""), {"team": w.ids.other_team})
    assert (await reorder(w, a["id"], after_task_id=foreign)).status_code == 422
    assert (await stage(w, a["id"], target, before_task_id=foreign)).status_code == 422
    assert (await w.client.patch(f"{w.base}/tasks/update-task/{foreign}/position", headers=w.admin,
                                 json={"position": "start"})).status_code == 404


@pytest.mark.asyncio
async def test_concurrent_rebalance_invalidates_only_destination_cursor(workflow, database):
    w = workflow
    open_id, work_id = [s["id"] for s in w.stages[:2]]
    left, right, a, b, x, y = [await new_task(w) for _ in range(6)]
    for task in (x, y):
        ok(await stage(w, task["id"], work_id, position="start"))
    _, engine = database
    async with engine.begin() as conn:
        for task, rank in zip((left, right, a, b), (10, 11, 100, 200)):
            await conn.execute(text("UPDATE tasks SET relative_position=:rank WHERE id=:id"),
                               {"rank": rank, "id": task["id"]})
    old = await column(w, open_id, limit=1)
    unaffected = await column(w, work_id, limit=1)
    responses = await asyncio.gather(*(reorder(w, task["id"], before_task_id=right["id"]) for task in (a, b)))
    for response, task in zip(responses, (a, b)):
        assert ok(response)["change_stage_at"] == task["change_stage_at"]
    current = await column(w, open_id)
    assert ids(current)[0] == left["id"] and ids(current)[-1] == right["id"]
    assert set(ids(current)[1:3]) == {a["id"], b["id"]}
    ranks = [int(task["relative_position"]) for task in current["items"]]
    assert ranks == sorted(set(ranks))
    assert [task["change_stage_at"] for task in (current["items"][0], current["items"][-1])] == [left["change_stage_at"], right["change_stage_at"]]
    stale = await w.client.get(w.base + "/tasks", headers=w.manager,
                               params={"stage_id": open_id, "cursor": old["next_cursor"]})
    assert stale.status_code == 409
    assert ids(await column(w, work_id, cursor=unaffected["next_cursor"])) == [x["id"]]
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT rank_version FROM team_task_stages WHERE id=:id"), {"id": open_id}) == 1


@pytest.mark.asyncio
async def test_complete_transition_matrix(workflow):
    w = workflow
    path = w.base + "/stage"
    for i in range(7):
        ok(await w.client.post(path + "/create-stage", headers=w.manager, json={"name": f"New {i}"}), 201)
    ids = [s["id"] for s in ok(await w.client.get(path, headers=w.manager))["stages"]]
    pairs = list(zip(ids, ids[1:])) + list(zip(ids[1:], ids)) + [(ids[0], ids[2])]
    url = path + "/transitions"
    data = {"transitions": [dict(from_stage_id=a, to_stage_id=b, requires_privilege=False) for a, b in pairs]}
    saved = ok(await w.client.put(url, headers=w.manager, json=data))
    listed = ok(await w.client.get(url, headers=w.manager))
    assert len(listed["transitions"]) == 23
    assert saved == ok(await w.client.put(url, headers=w.manager, json={"transitions": listed["transitions"]}))


@pytest.mark.asyncio
async def test_inbox_and_numeric_positions(workflow):
    w = workflow
    a, b, c = [await new_task(w) for _ in range(3)]
    assert a["position"] == b["position"] == c["position"] == 1
    first = w.stages[0]["id"]
    assert ids(await column(w, first)) == [c["id"], b["id"], a["id"]]
    moved = ok(await reorder(w, a["id"], headers=w.other, position=2))
    assert moved["position"] == 2 and a["change_stage_at"] == moved["change_stage_at"]
    assert ids(await column(w, first)) == [c["id"], a["id"], b["id"]]
    for invalid in [True, 0, 4, -1]:
        assert (await reorder(w, a["id"], position=invalid)).status_code == 422


@pytest.mark.asyncio
async def test_independent_flags_follow_task(workflow):
    w = workflow
    a, b = [await new_task(w) for _ in range(2)]
    base = w.base + "/tasks"
    flags = f"{base}/{a['id']}/favorites/"
    personal, shared = flags + "personal", flags + "team"
    assert (await w.client.put(shared, headers=w.outsider)).status_code in (403, 404)
    for url in (personal, shared, personal, shared):
        assert (await w.client.put(url, headers=w.employee)).status_code == 204

    async def favorites(scope, actor, **params):
        return ok(await w.client.get(base + "/favorites/" + scope, headers=actor, params=params))

    assert await favorites("personal", w.other) == []
    inbox = "/api/v1/users/me/favorites"
    assert ok(await w.client.get(inbox, headers=w.other)) == []
    assert [row["id"] for row in ok(await w.client.get(inbox, headers=w.employee))] == [a["id"]]
    team_rows = await favorites("team", w.other)
    assert len(team_rows) == 1 and not team_rows[0]["is_favorite"] and team_rows[0]["is_team_favorite"]
    first, second = [s["id"] for s in w.stages[:2]]
    assert ids(await column(w, first, w.other, favorites_first="personal")) == [b["id"], a["id"]]
    page = await column(w, first, w.employee, favorites_first="personal", limit=1)
    assert ids(page) == [a["id"]]
    rest = await column(w, first, w.employee, favorites_first="personal", cursor=page["next_cursor"])
    assert ids(rest) == [b["id"]]
    assert ids(await column(w, first, w.other, favorites_first="team")) == [a["id"], b["id"]]
    assert ids(await column(w, first)) == [b["id"], a["id"]]
    moved = ok(await stage(w, a["id"], second))
    assert moved["is_favorite"] and moved["is_team_favorite"]
    assert await favorites("personal", w.employee, stage_id=first) == []
    assert (await favorites("personal", w.employee, stage_id=second))[0]["id"] == a["id"]
    for _ in range(2):
        assert (await w.client.delete(shared, headers=w.other)).status_code == 204
    assert await favorites("team", w.manager) == []
    assert len(await favorites("personal", w.employee)) == 1
    assert (await w.client.delete(personal, headers=w.employee)).status_code == 204
    assert await favorites("personal", w.employee) == []


async def test_default_cursor_and_explicit_team_limit(workflow):
    w = workflow
    url = w.base + "/tasks"
    first, second = [s["id"] for s in w.stages[:2]]
    for _ in range(3):
        card = await new_task(w)
        ok(await stage(w, card["id"], second))
        await new_task(w)
    for extra in ({}, {"only_my": False}, {"search": "Task"}):
        params = {"limit": 2, **extra}
        cols = ok(await w.client.get(url, headers=w.employee, params=params))["columns"]
        assert [(len(c["items"]), c["total_count"]) for c in cols[:2]] == [(2, 3), (2, 3)]
        assert cols[-1]["items"] == []
        params.update(stage_id=first, cursor=cols[0]["next_cursor"])
        more = ok(await w.client.get(url, headers=w.employee, params=params))["columns"]
        assert len(more) == 1 and len(more[0]["items"]) == 1 and more[0]["next_cursor"] is None
        assert not set(ids(more[0])) & set(ids(cols[0]))
    assert len(ok(await w.client.get(url, headers=w.employee, params={"view": "flat", "limit": 2}))) == 2
    assert (await w.client.get(url, headers=w.employee, params={"offset": 1, "view": "columns"})).status_code == 422


async def test_stale_move_and_star_audit(workflow, database):
    w = workflow
    a = await new_task(w)
    first, second = [s["id"] for s in w.stages[:2]]
    ok(await stage(w, a["id"], second, expected_stage_id=first))
    assert (await reorder(w, a["id"], position=1, expected_stage_id=first)).status_code == 409
    assert (await stage(w, a["id"], first, expected_stage_id=first)).status_code == 409
    assert ids(await column(w, second)) == [a["id"]]
    for scope in ("personal", "team"):
        path = f"{w.base}/tasks/{a['id']}/favorites/{scope}"
        for method in (w.client.put, w.client.delete):
            responses = await asyncio.gather(*(method(path, headers=w.employee) for _ in range(2)))
            assert all(r.status_code == 204 for r in responses)
    async with database[1].connect() as conn:
        actions = await conn.scalars(text("SELECT action FROM activity WHERE task_id=:id ORDER BY id"), {"id": a["id"]})
        assert list(actions) == ["task.created", "task.stage", "task.team_favorite_added", "task.team_favorite_removed"]


async def test_two_drops_on_third_slot(workflow, database):
    w = workflow
    a, b, *_ = [await new_task(w) for _ in range(6)]
    first = w.stages[0]["id"]
    responses = await asyncio.gather(*(reorder(w, task["id"], headers=w.other,
                                                expected_stage_id=first, position=3) for task in (a, b)))
    assert [ok(r)["position"] for r in responses] == [3, 3]
    async with database[1].connect() as conn:
        order = list(await conn.scalars(text("SELECT task_id FROM activity WHERE action='task.position_changed' ORDER BY id")))
    assert set(order) == {a["id"], b["id"]}
    current = await column(w, first)
    assert ids(current)[2:4] == order[::-1]
    assert len({t["relative_position"] for t in current["items"]}) == 6


async def test_board_read_and_other_column_do_not_wait(workflow, database):
    w = workflow
    a, b = await new_task(w), await new_task(w)
    first, second = [s["id"] for s in w.stages[:2]]
    ok(await stage(w, a["id"], second))
    async with database[1].begin() as conn:
        await conn.execute(text("SELECT id FROM team_task_stages WHERE id=:id FOR UPDATE"), {"id": first})
        async with asyncio.timeout(4):
            assert ids(await column(w, first)) == [b["id"]]
            ok(await reorder(w, a["id"], position=1))


async def test_opposite_moves_and_status_positions(workflow, database):
    w = workflow
    a, b = await new_task(w), await new_task(w)
    first, second = [s["id"] for s in w.stages[:2]]
    ok(await stage(w, a["id"], second, expected_stage_id=first))
    async with asyncio.timeout(6):
        result = await asyncio.gather(
            stage(w, a["id"], first, expected_stage_id=second, return_reason="Rework"),
            stage(w, b["id"], second, expected_stage_id=first),
        )
    for response in result:
        ok(response)
    assert ids(await column(w, first)) == [a["id"]]
    assert ids(await column(w, second)) == [b["id"]]
    async with database[1].connect() as conn:
        details = await conn.scalar(text("SELECT details FROM activity WHERE action='task.stage' ORDER BY id LIMIT 1"))
    assert details["previous_position"] == 2 and details["current_position"] == 1
