from uuid import uuid4

import pytest
from sqlalchemy import select

from src.models.model_team import TeamConfig
from src.models.model_user import User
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


async def test_toggle_only_notes_not_chat(workflow):
    w = workflow
    task = await new_task(w, comment="preserved")
    task_id = task["id"]
    path = f"{task_path(w, task_id)}/comments"
    config_path = f"{w.base}/config"
    first_chat = ok(await w.client.post(path, headers=w.employee, json={"text": "first chat"}), 201)
    assert ok(await w.client.get(config_path, headers=w.employee))["comments_enabled"]
    assert (
        await w.client.patch(config_path, headers=w.manager, json={"comments_enabled": False})
    ).status_code == 403
    assert not ok(
        await w.client.patch(config_path, headers=w.admin, json={"comments_enabled": False})
    )["comments_enabled"]
    assert ok(await latest_history(w, task_id)) == []
    assert ok(await return_history(w, task_id)) == []
    assert (await note(w, task_id, "blocked")).status_code == 409
    # The flag does not restrict any of the existing mini-chat operations.
    second_chat = ok(
        await w.client.post(path, headers=w.employee, json={"text": "while disabled"}), 201
    )
    edited = ok(
        await w.client.patch(
            f"{path}/{first_chat['id']}", headers=w.employee, json={"text": "edited while disabled"}
        )
    )
    assert edited["text"] == "edited while disabled"
    assert [item["text"] for item in ok(await w.client.get(path, headers=w.employee))] == [
        "edited while disabled",
        "while disabled",
    ]
    assert (
        await w.client.delete(f"{path}/{second_chat['id']}", headers=w.employee)
    ).status_code == 204
    assert await count_comments(w, task_id) == 1
    ok(await stage(w, task_id, w.stages[1]["id"]))
    assert (await stage(w, task_id, w.stages[0]["id"], return_reason="blocked")).status_code == 409
    result = ok(await stage(w, task_id, w.stages[0]["id"]))
    assert "comments_enabled" not in result
    assert await count_notes(w, task_id) == 1
    assert ok(await w.client.get(f"/api/v1/teams/{w.ids.other_team}/config", headers=w.admin))[
        "comments_enabled"
    ]
    ok(await w.client.patch(config_path, headers=w.admin, json={"comments_enabled": True}))
    assert ok(await latest_history(w, task_id))[0]["text"] == "preserved"
    assert ok(await w.client.get(path, headers=w.employee))[0]["text"] == "edited while disabled"


async def test_disabled_create_release_and_legacy_fields(workflow):
    w = workflow
    ok(await w.client.patch(f"{w.base}/config", headers=w.admin, json={"comments_enabled": False}))
    response = await w.client.post(
        f"{w.base}/tasks/create-task",
        headers=w.admin,
        json={
            "title": "Blocked",
            "description": "Blocked",
            "deadline": "2030-01-01T10:00:00Z",
            "latest_comment": "not allowed",
        },
    )
    assert response.status_code == 409
    task = await new_task(w)
    path = f"{w.base}/tasks/update-task/{task['id']}/executor"
    assert (
        await w.client.patch(
            path, headers=w.employee, json={"executor_user_id": None, "return_reason": "blocked"}
        )
    ).status_code == 409
    result = ok(await w.client.patch(path, headers=w.employee, json={"executor_user_id": None}))
    assert result["executor_user_id"] is None
    assert "return_reason" not in result
    assert result["change_stage_at"] == task["change_stage_at"]
    assert await count_notes(w, task["id"]) == 0
    assert await count_comments(w, task["id"]) == 0


async def test_sqladmin_team_switch(workflow, monkeypatch):
    from types import SimpleNamespace

    from src.admin.view_admin_panel.team_class_admin import TeamAdmin, TeamConfigAdmin
    from src.main import admin

    w = workflow
    config_view = next(view for view in admin.views if isinstance(view, TeamConfigAdmin))
    team_view = next(view for view in admin.views if isinstance(view, TeamAdmin))
    monkeypatch.setattr(config_view, "session_maker", w.sessions)
    monkeypatch.setattr(team_view, "session_maker", w.sessions)
    async with w.sessions() as session:
        flag_id = await session.scalar(
            select(TeamConfig.id).where(TeamConfig.team_id == w.ids.team)
        )
        global_admin = await session.get(User, w.ids.admin)
    request = SimpleNamespace(
        state=SimpleNamespace(is_global_admin=True, current_user=global_admin)
    )
    changed = await config_view.update_model(request, str(flag_id), {"enabled": False})
    assert changed.enabled is False
    assert (
        ok(await w.client.get(f"{w.base}/config", headers=w.employee))["comments_enabled"] is False
    )
    new_team = await team_view.insert_model(
        request, {"name": "SQLAdmin team", "invite_code": str(uuid4())}
    )
    base = f"/api/v1/teams/{new_team.id}"
    assert ok(await w.client.get(f"{base}/config", headers=w.admin))["comments_enabled"]
    stages = ok(await w.client.get(f"{base}/stage", headers=w.admin))["stages"]
    assert [stage["type"] for stage in stages] == ["OPEN", "END"]


async def test_real_admin_form_toggles_flag(workflow, monkeypatch):
    from src.admin.class_admin import auth_class
    from src.admin.view_admin_panel.team_class_admin import TeamConfigAdmin
    from src.core.security.hash_password import hash_password
    from src.main import admin

    w = workflow
    view = next(item for item in admin.views if isinstance(item, TeamConfigAdmin))
    monkeypatch.setattr(auth_class, "async_session", w.sessions)
    monkeypatch.setattr(view, "session_maker", w.sessions)
    password = "test-only-form-password"
    async with w.sessions() as session:
        flag_id = await session.scalar(select(TeamConfig.id).where(TeamConfig.team_id.is_(None), TeamConfig.name == "task.workflow_notes"))
        user = await session.get(User, w.ids.admin)
        user.hashed_password = hash_password(password)
        assert "admin.panel.access" in {p.name for p in user.roles[0].permissions}
        await session.commit()
        email = user.email

    login = await w.client.post("/admin/login", data={"username": email, "password": password})
    assert login.status_code in (302, 303), login.text
    edit_url = f"/admin/{view.identity}/edit/{flag_id}"
    form = await w.client.get(edit_url)
    assert form.status_code == 200, form.text
    assert 'role="switch"' in form.text
    # An unchecked HTML checkbox is omitted from the POST.
    changed = await w.client.post(edit_url, data={"save": "Save"})
    assert changed.status_code in (200, 302, 303), changed.text
    assert not ok(await w.client.get(f"{w.base}/config", headers=w.admin))["comments_enabled"]

    assert (
        ok(await w.client.get(f"/api/v1/teams/{w.ids.other_team}/config", headers=w.admin))["flags"]
        == []
    )
    assert (
        ok(
            await w.client.patch(
                f"{w.base}/config", headers=w.admin, json={"comments_enabled": True}
            )
        )["flags"]
        == []
    )
    task = await new_task(w)
    assert (await note(w, task["id"], "disabled")).status_code == 409
    changed = await w.client.post(edit_url, data={"save": "Save", "enabled": "y"})
    assert changed.status_code in (200, 302, 303)
    assert ok(await w.client.get(f"{w.base}/config", headers=w.employee))["flags"] == [
        "task.workflow_notes"
    ]


async def test_seed_adds_new_switch_without_resetting_admin_choices(
    workflow, database, monkeypatch
):
    from sqlalchemy import update

    from src.database.team_config import DEFAULT_FLAGS, WORKFLOW_NOTES, seed_team_config

    w = workflow
    _, engine = database
    monkeypatch.setitem(DEFAULT_FLAGS, "test.calendar", True)
    async with engine.begin() as conn:
        await conn.execute(
            update(TeamConfig)
            .where(TeamConfig.team_id.is_(None), TeamConfig.name == WORKFLOW_NOTES)
            .values(enabled=False)
        )
        await seed_team_config(conn)
        await seed_team_config(conn)
    config = ok(await w.client.get(f"{w.base}/config", headers=w.employee))
    assert config == {"team_id": w.ids.team, "flags": ["test.calendar"], "comments_enabled": False}
    async with engine.begin() as conn:
        rows = (
            (
                await conn.execute(
                    select(TeamConfig.team_id).where(TeamConfig.name == "test.calendar")
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 3
        assert set(rows) == {None, w.ids.team, w.ids.other_team}


async def test_local_disable_survives_server_toggle(workflow, database):
    from sqlalchemy import update

    w = workflow
    _, engine = database
    url = f"{w.base}/config"
    ok(await w.client.patch(url, headers=w.admin, json={"comments_enabled": False}))
    for enabled in (False, True):
        async with engine.begin() as conn:
            await conn.execute(
                update(TeamConfig).where(TeamConfig.team_id.is_(None), TeamConfig.name == "task.workflow_notes").values(enabled=enabled)
            )
        assert not ok(await w.client.get(url, headers=w.employee))["flags"]
    other = ok(await w.client.get(f"/api/v1/teams/{w.ids.other_team}/config", headers=w.admin))
    assert other["flags"] == ["task.workflow_notes"]
