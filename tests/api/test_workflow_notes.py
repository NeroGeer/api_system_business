import asyncio

import pytest

from tests.api.workflow_helpers import (
    count_comments,
    count_notes,
    latest_history,
    new_task,
    note,
    ok,
    return_history,
    stage,
    task_path,
)

pytestmark = pytest.mark.asyncio


async def test_workflow_history_per_kind_limit_and_chat_isolation(workflow):
    w = workflow
    task = await new_task(w, comment="initial")
    task_id = task["id"]
    path = f"{task_path(w, task_id)}/comments"
    assert "latest_comment" not in task
    assert ok(await latest_history(w, task_id))[0]["text"] == "initial"
    assert ok(await w.client.get(path, headers=w.employee)) == []
    for i in range(7):
        created = ok(await w.client.post(path, headers=w.employee, json={"text": f"chat {i}"}), 201)
        assert set(created) == {"id", "task_id", "user_id", "text", "created_at"}
    conversation = ok(await w.client.get(path, headers=w.employee))
    assert len(conversation) == 7
    assert [entry["text"] for entry in conversation] == [f"chat {i}" for i in range(7)]

    for i in range(4):
        ok(await note(w, task_id, f"note {i}"))
    assert await count_notes(w, task_id) == 5
    assert [entry["text"] for entry in ok(await latest_history(w, task_id))] == [
        "note 3",
        "note 2",
        "note 1",
    ]

    # A backward stage change adds two separate entries to the note table.
    ok(await stage(w, task_id, w.stages[1]["id"]))
    result = ok(
        await stage(
            w,
            task_id,
            w.stages[0]["id"],
            return_reason="Need clarification",
            latest_comment="Waiting",
        )
    )
    assert {"latest_comment", "return_reason", "comments_enabled"}.isdisjoint(result)
    latest = ok(await latest_history(w, task_id, w.other))
    reasons = ok(await return_history(w, task_id, w.other))
    assert len(latest) == 3 and len(reasons) == 1
    assert await count_notes(w, task_id) == 7
    assert [entry["text"] for entry in latest] == ["Waiting", "note 3", "note 2"]
    assert [entry["text"] for entry in reasons] == ["Need clarification"]
    assert all(entry["kind"] == "latest_comment" for entry in latest)
    assert all(entry["kind"] == "return_reason" for entry in reasons)
    assert all(entry["user_id"] == w.ids.employee for entry in latest + reasons)
    assert [(entry["created_at"], entry["id"]) for entry in latest] == sorted(
        [(entry["created_at"], entry["id"]) for entry in latest], reverse=True
    )

    for value in ("one", "two", "three"):
        ok(await note(w, task_id, value))
    assert ok(await return_history(w, task_id)) == reasons
    assert [row["text"] for row in ok(await latest_history(w, task_id))] == ["three", "two", "one"]
    assert await count_notes(w, task_id) == 10
    assert await count_comments(w, task_id) == 7
    assert ok(await w.client.get(path, headers=w.employee)) == conversation


async def test_workflow_note_permissions_and_team_scope(workflow):
    w = workflow
    task = await new_task(w)
    task_id = task["id"]
    assert (await note(w, task_id, "unauthorized", w.other)).status_code == 403
    assert (await latest_history(w, task_id, w.outsider)).status_code in (403, 404)
    assert (await return_history(w, task_id, w.outsider)).status_code in (403, 404)
    for endpoint in ("latest-comments", "return-reasons"):
        assert (
            await w.client.get(
                f"/api/v1/teams/{w.ids.other_team}/tasks/{task_id}/{endpoint}",
                headers=w.admin,
            )
        ).status_code == 404
    assert (
        await stage(w, task_id, w.stages[1]["id"], return_reason="not a return")
    ).status_code == 422
    assert await count_notes(w, task_id) == 0
    assert await count_comments(w, task_id) == 0


async def test_history_concurrent_writes(workflow):
    w = workflow
    task = await new_task(w)
    responses = await asyncio.gather(*[note(w, task["id"], f"parallel {i}") for i in range(10)])
    for response in responses:
        ok(response)
    assert await count_notes(w, task["id"]) == 10
    assert len(ok(await latest_history(w, task["id"]))) == 3
    assert await count_comments(w, task["id"]) == 0


async def test_note_and_chat_timestamp_independence(workflow):
    w = workflow
    task = await new_task(w)
    task_id = task["id"]
    path = f"{task_path(w, task_id)}/comments"
    updated = ok(await note(w, task_id, "operational note"))
    assert updated["change_stage_at"] == task["change_stage_at"]
    assert ok(await w.client.get(path, headers=w.employee)) == []

    chat = ok(await w.client.post(path, headers=w.employee, json={"text": "chat message"}), 201)
    chat_path = f"{path}/{chat['id']}"
    assert (
        await w.client.patch(chat_path, headers=w.other, json={"text": "unauthorized"})
    ).status_code == 403
    changed = ok(await w.client.patch(chat_path, headers=w.employee, json={"text": "edited"}))
    assert changed["created_at"] == chat["created_at"]
    assert changed["text"] == "edited"
    assert (await w.client.delete(chat_path, headers=w.employee)).status_code == 204
    assert await count_comments(w, task_id) == 0
    assert await count_notes(w, task_id) == 1
    current = ok(await w.client.get(task_path(w, task_id), headers=w.employee))
    assert ok(await latest_history(w, task_id))[0]["text"] == "operational note"
    assert current["change_stage_at"] == task["change_stage_at"]


async def test_notes_do_not_depend_on_redis(workflow, offline_redis):
    w = workflow
    task = await new_task(w, comment="initial")
    task_id = task["id"]
    ok(await note(w, task_id, "redis offline"))
    ok(await stage(w, task_id, w.stages[1]["id"]))
    ok(await stage(w, task_id, w.stages[0]["id"], return_reason="needs work"))
    assert len(ok(await latest_history(w, task_id))) == 2
    assert ok(await return_history(w, task_id))[0]["text"] == "needs work"


async def test_failed_stage_event_rolls_back_notes(workflow, database):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    w = workflow
    task = await new_task(w, comment="initial")
    task_id = task["id"]
    for value in ("second", "third"):
        ok(await note(w, task_id, value))
    moved = ok(await stage(w, task_id, w.stages[1]["id"]))
    before_notes = ok(await latest_history(w, task_id))
    _, engine = database
    async with engine.begin() as conn:
        await conn.execute(
            text("""
            CREATE FUNCTION reject_stage_event() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'injected event failure';
            END $$;
        """)
        )
        await conn.execute(
            text("""
            CREATE TRIGGER reject_stage_event BEFORE INSERT ON task_stage_events
            FOR EACH ROW EXECUTE FUNCTION reject_stage_event();
        """)
        )
    with pytest.raises(DBAPIError):
        await stage(
            w, task_id, w.stages[0]["id"], return_reason="rollback", latest_comment="rollback note"
        )
    assert await count_notes(w, task_id) == 3
    assert ok(await latest_history(w, task_id)) == before_notes
    assert ok(await return_history(w, task_id)) == []
    assert ok(await w.client.get(task_path(w, task_id), headers=w.employee)) == moved


async def test_return_reason_history_is_sorted_and_independent_from_chat(workflow):
    w = workflow
    task = await new_task(w)
    task_id = task["id"]
    for i in range(4):
        ok(await stage(w, task_id, w.stages[1]["id"]))
        ok(await stage(w, task_id, w.stages[0]["id"], return_reason=f"reason {i}"))
    reasons = ok(await return_history(w, task_id))
    assert [entry["text"] for entry in reasons] == ["reason 3", "reason 2", "reason 1"]
    assert [(entry["created_at"], entry["id"]) for entry in reasons] == sorted(
        [(entry["created_at"], entry["id"]) for entry in reasons], reverse=True
    )
    assert ok(await latest_history(w, task_id)) == []
    assert await count_notes(w, task_id) == 4
    assert await count_comments(w, task_id) == 0


async def test_latest_three_per_kind_at_equal_time(workflow):
    from sqlalchemy import text

    w = workflow
    task_id = (await new_task(w))["id"]
    async with w.sessions() as session:
        for kind in ("latest_comment", "return_reason"):
            await session.execute(
                text("""INSERT INTO task_workflow_notes(task_id,kind,text,created_at)
                SELECT :t,:kind,'entry '||n,now() FROM generate_series(1,8) n ORDER BY n"""),
                {"t": task_id, "kind": kind},
            )
        await session.commit()
    assert await count_notes(w, task_id) == 16
    for handler in (latest_history, return_history):
        result = ok(await handler(w, task_id))
        assert [row["text"] for row in result] == ["entry 8", "entry 7", "entry 6"]
        assert all(row["task_id"] == task_id for row in result)


async def test_soft_delete_hides_but_preserves_history(workflow):
    w = workflow
    task_id = (await new_task(w, assigned=False, comment="retained"))["id"]
    response = await w.client.delete(f"{w.base}/tasks/delete-task/{task_id}", headers=w.admin)
    assert response.status_code == 204
    assert (await latest_history(w, task_id)).status_code == 404
    assert (await return_history(w, task_id)).status_code == 404
    assert await count_notes(w, task_id) == 1
