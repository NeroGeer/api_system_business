from pathlib import Path

from sqlalchemy import text

from src.core.security.rbac import TASK_POSITION_UPDATE, TASK_TEAM_FAVORITE_MANAGE, admin_key
from src.database.config import settings
from src.database.insert_perm import insert_rbac_data
from tests.api.workflow_helpers import new_task, ok, stage


async def revoke(engine, permission, role_id=None):
    async with engine.begin() as conn:
        await conn.execute(text("""
            DELETE FROM role_permissions WHERE role_id=:role
            AND permission_id=(SELECT id FROM permissions WHERE name=:name)
        """), {"role": role_id or settings.app.default_role_id, "name": permission})


async def test_default_permissions_and_team_boundary(workflow):
    w = workflow
    url = w.base + "/tasks/permissions"
    for actor in (w.admin, w.manager, w.employee):
        assert ok(await w.client.get(url, headers=actor)) == {
            "can_move_tasks": True, "can_manage_team_favorites": True,
        }
    assert (await w.client.get(url, headers=w.outsider)).status_code in (403, 404)
    foreign = f"/api/v1/teams/{w.ids.other_team}/tasks/permissions"
    assert (await w.client.get(foreign, headers=w.employee)).status_code in (403, 404)


async def test_position_revocation_survives_init_and_blocks_status_placement(workflow, database):
    w = workflow
    _, engine = database
    card = await new_task(w)
    for role in ("employee", "manager"):
        ok(await w.client.patch(f"{w.base}/roles/{role}/permissions", headers=w.admin,
                                json={TASK_POSITION_UPDATE: False}))
    async with engine.begin() as conn:
        await insert_rbac_data(conn)
    base = w.base + "/tasks"
    assert ok(await w.client.get(base + "/permissions", headers=w.employee)) == {
        "can_move_tasks": False, "can_manage_team_favorites": True,
    }
    move = f"{base}/update-task/{card['id']}/position"
    for actor in (w.manager, w.employee):
        assert (await w.client.patch(move, headers=actor, json={"position": 1})).status_code == 403
    target = w.stages[1]["id"]
    assert (await stage(w, card["id"], target, position="end")).status_code == 403
    assert (await stage(w, card["id"], target, before_task_id=99)).status_code == 403
    ok(await stage(w, card["id"], target))
    ok(await w.client.patch(move, headers=w.admin, json={"position": "start"}))


async def test_private_favorites_and_personal_override(workflow):
    w = workflow
    card = await new_task(w)
    base = w.base + "/tasks"
    flags = f"{base}/{card['id']}/favorites/"
    ok(await w.client.patch(w.base + "/roles/employee/permissions", headers=w.manager,
                            json={TASK_TEAM_FAVORITE_MANAGE: False}))
    for method in (w.client.put, w.client.delete):
        assert (await method(flags + "team", headers=w.employee)).status_code == 403
        assert (await method(flags + "personal", headers=w.employee)).status_code == 204
    assert ok(await w.client.get(base + "/permissions", headers=w.employee)) == {
        "can_move_tasks": True, "can_manage_team_favorites": False,
    }
    ok(await w.client.patch(f"{w.base}/members/{w.ids.employee}/permissions", headers=w.manager,
                            json={TASK_TEAM_FAVORITE_MANAGE: True}))
    assert (await w.client.put(flags + "team", headers=w.employee)).status_code == 204
    assert (await w.client.delete(flags + "team", headers=w.other)).status_code == 403
    assert (await w.client.delete(flags + "team", headers=w.employee)).status_code == 204


async def test_admin_requires_board_permission_too(workflow, database):
    w = workflow
    card = await new_task(w)
    await revoke(database[1], admin_key(TASK_POSITION_UPDATE), role_id=1)
    move = f"{w.base}/tasks/update-task/{card['id']}/position"
    assert (await w.client.patch(move, headers=w.admin, json={"position": 1})).status_code == 403


async def test_existing_pin_permission_is_not_reused(database):
    async with database[1].begin() as conn:
        await conn.execute(text("INSERT INTO permissions(id,name) VALUES (5,'task.pin')"))
        await insert_rbac_data(conn)
        await insert_rbac_data(conn)
        assert await conn.scalar(text("SELECT name FROM permissions WHERE id=5")) == "task.pin"
        grants = await conn.execute(text("""
            SELECT r.name, p.name FROM role_permissions rp
            JOIN permissions p ON rp.permission_id=p.id
            JOIN roles r ON rp.role_id=r.id
            WHERE p.name LIKE 'admin.task.%'
        """))
        assert set(grants) == {
            ("admin", admin_key(perm))
            for perm in (TASK_POSITION_UPDATE, TASK_TEAM_FAVORITE_MANAGE)
        }


async def test_sqladmin_revoke_position_preserves_other_grants(workflow, monkeypatch):
    from src.admin.class_admin import auth_class
    from src.admin.view_admin_panel.user_class_admin import RoleAdmin
    from src.core.security.hash_password import hash_password
    from src.main import admin
    from src.models.model_user import Role, User

    w = workflow
    view = next(item for item in admin.views if isinstance(item, RoleAdmin))
    monkeypatch.setattr(auth_class, "async_session", w.sessions)
    monkeypatch.setattr(view, "session_maker", w.sessions)
    password = "test-only-form-password"
    async with w.sessions() as session:
        user = await session.get(User, w.ids.admin)
        user.hashed_password = hash_password(password)
        role = await session.get(Role, 1)
        await session.refresh(role, ["users", "permissions"])
        form = {
            "name": role.name,
            "users": [str(member.id) for member in role.users],
            "permissions": [str(p.id) for p in role.permissions if p.name != admin_key(TASK_POSITION_UPDATE)],
            "save": "Save",
        }
        await session.commit()
        email = user.email
    login = await w.client.post("/admin/login", data={"username": email, "password": password})
    assert login.status_code in (302, 303)
    path = f"/admin/{view.identity}/edit/{role.id}"
    page = await w.client.get(path)
    assert page.status_code == 200 and 'name="permissions"' in page.text
    result = await w.client.post(path, data=form)
    assert result.status_code in (302, 303), result.text[-500:]
    assert ok(await w.client.get(w.base + "/tasks/permissions", headers=w.admin)) == {
        "can_move_tasks": False, "can_manage_team_favorites": True,
    }


async def test_same_user_different_teams_and_reset(workflow, database):
    w = workflow
    other = f"/api/v1/teams/{w.ids.other_team}"
    async with database[1].begin() as conn:
        await conn.execute(text("INSERT INTO team_members(team_id,user_id,role) VALUES (:t,:u,'employee')"),
                           {"t": w.ids.other_team, "u": w.ids.employee})
    key = TASK_POSITION_UPDATE
    role = "/roles/employee/permissions"
    path = f"/members/{w.ids.employee}/permissions"
    mine = "/tasks/permissions"
    ok(await w.client.patch(w.base + role, headers=w.manager, json={key: False}))
    assert not ok(await w.client.get(w.base + mine, headers=w.employee))["can_move_tasks"]
    assert ok(await w.client.get(other + mine, headers=w.employee))["can_move_tasks"]
    for team_path, expected in ((w.base, 403), (other, 200)):
        card = ok(await w.client.post(team_path + "/tasks/create-task", headers=w.admin, json={
            "title": "Isolation", "description": "Board", "deadline": "2030-01-01T10:00:00Z",
        }), 201)
        move = team_path + f"/tasks/update-task/{card['id']}/position"
        response = await w.client.patch(move, headers=w.employee, json={"position": 1})
        assert response.status_code == expected, response.text
    assert (await w.client.patch(other + path, headers=w.manager, json={key: False})).status_code in (403, 404)
    ok(await w.client.patch(w.base + path, headers=w.manager, json={key: True}))
    assert ok(await w.client.get(w.base + mine, headers=w.employee))["can_move_tasks"]
    result = ok(await w.client.patch(w.base + path, headers=w.manager, json={key: None}))
    assert result["overrides"] == {} and not result["effective"][key]
    assert ok(await w.client.get(other + path, headers=w.admin))["effective"][key]
    assert ok(await w.client.get(w.base + role, headers=w.manager))["overrides"] == {key: False}
    events = ok(await w.client.get(w.base + "/audit", headers=w.admin))
    assert sum(e["action"] == "team.permissions_changed" for e in events) == 3


async def test_no_escalation_or_invalid_keys(workflow):
    w = workflow
    body = {TASK_POSITION_UPDATE: True}
    for path, actor in (("/roles/manager/permissions", w.manager),
                        (f"/members/{w.ids.manager}/permissions", w.manager),
                        ("/roles/employee/permissions", w.employee),
                        (f"/members/{w.ids.employee}/permissions", w.employee)):
        assert (await w.client.patch(w.base + path, headers=actor, json=body)).status_code == 403
    for data in ({}, {"admin.panel.access": True}, {"task.position.update": True},
                 {"move": True}, {TASK_POSITION_UPDATE: 1}):
        r = await w.client.patch(w.base + "/roles/employee/permissions", headers=w.admin, json=data)
        assert r.status_code == 422


async def test_role_change_clears_previous_exceptions(workflow):
    w = workflow
    url = f"{w.base}/members/{w.ids.employee}"
    ok(await w.client.patch(url + "/permissions", headers=w.manager, json={TASK_POSITION_UPDATE: True}))
    ok(await w.client.patch(w.base + "/roles/manager/permissions", headers=w.admin,
                            json={TASK_POSITION_UPDATE: False}))
    ok(await w.client.patch(url, headers=w.admin, json={"role": "manager"}))
    current = ok(await w.client.get(url + "/permissions", headers=w.admin))
    assert current["overrides"] == {} and not current["effective"][TASK_POSITION_UPDATE]


async def test_legacy_permission_upgrade(workflow, database):
    w = workflow
    sql = (Path("migrations") / "team_permissions.sql").read_text()
    async with database[1].begin() as conn:
        await conn.execute(text("DROP TABLE team_permissions"))
        await conn.execute(text("UPDATE permissions SET name=substr(name,7) WHERE name LIKE 'admin.task.%'"))
        await conn.execute(text("""INSERT INTO role_permissions(role_id,permission_id)
            SELECT :role,id FROM permissions WHERE name='task.favorite.team.manage'"""),
            {"role": settings.app.default_role_id})
        for _ in range(2):
            for statement in sql.split(";"):
                if statement.strip():
                    await conn.execute(text(statement))
            await insert_rbac_data(conn)
        assert await conn.scalar(text("SELECT count(*) FROM role_permissions WHERE role_id <> 1")) == 0
    assert ok(await w.client.get(w.base + "/tasks/permissions", headers=w.employee)) == {
        "can_move_tasks": False, "can_manage_team_favorites": True,
    }


async def test_removal_clears_grants_and_admin_key_on_user_is_ignored(workflow, database):
    w = workflow
    member = f"{w.base}/members/{w.ids.other}"
    ok(await w.client.patch(member + "/permissions", headers=w.manager, json={TASK_POSITION_UPDATE: False}))
    assert (await w.client.delete(member, headers=w.admin)).status_code == 204
    async with database[1].begin() as conn:
        assert not await conn.scalar(text("SELECT count(*) FROM team_permissions WHERE user_id=:u"),
                                     {"u": w.ids.other})
        await conn.execute(text("INSERT INTO role_permissions(role_id,permission_id) VALUES (:r,1)"),
                           {"r": settings.app.default_role_id})
    assert (await w.client.get("/api/v1/admin", headers=w.employee)).status_code == 403
    assert (await w.client.get(w.base + "/tasks/permissions", headers=w.other)).status_code in (403, 404)
