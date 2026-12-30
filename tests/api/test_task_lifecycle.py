import pytest
from sqlalchemy import event, func, select

from src.models.model_tasks import TaskStageEvent
from src.models.model_user import User
from tests.api.workflow_helpers import (
    count_comments,
    new_task,
    ok,
    return_history,
    stage,
)

pytestmark = pytest.mark.asyncio


async def test_timestamp_only_stage_changes_and_sort(workflow, require_return_reason):
    w = workflow
    first = await new_task(w)
    second = await new_task(w)
    first_id = first["id"]
    path = f"{w.base}/tasks/{first_id}/comments"
    assert ok(await w.client.post(path, headers=w.employee, json={"text": "keep time"}), 201)
    edited = ok(
        await w.client.patch(
            f"{w.base}/tasks/update-task/{first_id}", headers=w.manager, json={"title": "Changed"}
        )
    )
    assert edited["change_stage_at"] == first["change_stage_at"]
    moved = ok(await stage(w, first_id, w.stages[1]["id"]))
    assert moved["change_stage_at"] > first["change_stage_at"]
    assert (await stage(w, first_id, w.stages[0]["id"])).status_code == 422
    current = ok(await w.client.get(f"{w.base}/tasks/{first_id}", headers=w.employee))
    assert current["change_stage_at"] == moved["change_stage_at"]
    assert current["stage"]["id"] == w.stages[1]["id"]
    result = ok(await w.client.get(f"{w.base}/tasks?view=flat", headers=w.employee))
    assert [task["id"] for task in result] == [second["id"], first_id]
    # The deprecated direction parameter is no longer used.
    result = ok(
        await w.client.get(f"{w.base}/tasks?view=flat", headers=w.employee, params={"view":"flat", "stage_order": "asc"})
    )
    assert [task["id"] for task in result] == [second["id"], first_id]
    async with w.sessions() as session:
        count = await session.scalar(select(func.count()).select_from(TaskStageEvent))
        assert count == 1


async def test_employee_claim_release_and_close_privilege(workflow, require_return_reason):
    w = workflow
    task = await new_task(w, assigned=False)
    task_id = task["id"]
    path = f"{w.base}/tasks/update-task/{task_id}/executor"
    assert (await stage(w, task_id, w.stages[1]["id"], headers_=w.admin)).status_code == 422
    assert (
        await w.client.patch(path, headers=w.other, json={"executor_user_id": w.ids.employee})
    ).status_code == 403
    claimed = ok(
        await w.client.patch(path, headers=w.employee, json={"executor_user_id": w.ids.employee})
    )
    assert claimed["executor_user_id"] == w.ids.employee
    assert claimed["change_stage_at"] == task["change_stage_at"]
    assert (
        await w.client.patch(path, headers=w.other, json={"executor_user_id": w.ids.other})
    ).status_code == 403
    assert (
        await w.client.patch(path, headers=w.employee, json={"executor_user_id": None})
    ).status_code == 422
    released = ok(
        await w.client.patch(
            path, headers=w.employee, json={"executor_user_id": None, "return_reason": "No access"}
        )
    )
    assert released["executor_user_id"] is None
    assert "return_reason" not in released
    assert ok(await return_history(w, task_id))[0]["text"] == "No access"
    assert await count_comments(w, task_id) == 0
    ok(await w.client.patch(path, headers=w.employee, json={"executor_user_id": w.ids.employee}))
    ok(await stage(w, task_id, w.stages[1]["id"]))
    assert (await stage(w, task_id, w.stages[-1]["id"], grade=5)).status_code == 403
    closed = ok(await stage(w, task_id, w.stages[-1]["id"], headers_=w.manager, grade=5))
    assert closed["executor_user_id"] is None and closed["grade"] == 5
    reopened = ok(await stage(w, task_id, w.stages[1]["id"], headers_=w.manager))
    assert reopened["executor_user_id"] == w.ids.employee and reopened["grade"] is None


async def test_member_and_user_delete_guards_for_active_and_closed_tasks(workflow):
    w = workflow
    task = await new_task(w)
    path = f"{w.base}/members/{w.ids.employee}"
    assert (await w.client.delete(path, headers=w.admin)).status_code == 422
    assert (await w.client.delete("/api/v1/users/me", headers=w.employee)).status_code == 422
    ok(await stage(w, task["id"], w.stages[-1]["id"], headers_=w.manager, grade=5))
    # Closed tasks still retain their previous executor even though active executor is NULL.
    assert (await w.client.delete(path, headers=w.admin)).status_code == 422
    assert (await w.client.delete("/api/v1/users/me", headers=w.employee)).status_code == 422


async def test_task_list_skips_notes_and_config(workflow, database):

    w = workflow
    _, engine = database
    await new_task(w, comment="first")
    statements = []

    def count_select(conn, cursor, statement, params, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", count_select)
    try:
        assert len(ok(await w.client.get(f"{w.base}/tasks?view=flat", headers=w.employee))) == 1
        assert all(
            "task_workflow_notes" not in sql and "team_configs" not in sql for sql in statements
        )
        single = len(statements)
        for i in range(8):
            await new_task(w, comment=f"note {i}")
        statements.clear()
        assert len(ok(await w.client.get(f"{w.base}/tasks?view=flat", headers=w.employee))) == 9
        assert len(statements) == single
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count_select)


@pytest.mark.asyncio
async def test_read_query_budget(workflow, database):
    w = workflow
    task = await new_task(w, comment="example")
    _, engine = database
    statements = []

    def capture(conn, cursor, statement, params, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", capture)
    try:
        for path in ("/tasks", f"/tasks/{task['id']}/latest-comments"):
            statements.clear()
            ok(await w.client.get(w.base + path, headers=w.employee))
            assert len(statements) <= 11
            for sql in statements:
                assert "task_comments" not in sql
                assert "meeting_participants" not in sql
                assert "FROM meetings" not in sql
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", capture)


async def test_profile_keeps_team_and_role_after_auth_query_optimization(workflow):
    w = workflow
    async with w.sessions() as session:
        employee = await session.get(User, w.ids.employee)
        employee.email = "profile@example.com"
        await session.commit()

    profile = ok(await w.client.get("/api/v1/users/me", headers=w.employee))
    assert profile["id"] == w.ids.employee
    assert profile["roles"] == [{"name": "user"}]
    assert profile["teams"] == [
        {"team": {"id": w.ids.team, "name": "Test team"}, "role": "employee"}
    ]
