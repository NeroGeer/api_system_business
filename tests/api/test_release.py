import asyncio
from datetime import datetime, UTC, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select, update

from src.database.config import AppConfig, settings
from src.main import app
from src.models.model_jwt import AuthWindow, RefreshToken
from src.services.refresh_token_service import digest
from tests.api.workflow_helpers import new_task, ok


async def test_rotation_race_and_revocation(ac, admin_auth, test_db_session):
    old = admin_auth["cookies"]["refresh_token"]
    assert await test_db_session.scalar(select(RefreshToken.token)) == digest(old)

    async def refresh():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", cookies={"refresh_token": old}
        ) as client:
            return await client.post("/api/v1/jwt/refresh")

    results = await asyncio.gather(refresh(), refresh())
    assert sorted(r.status_code for r in results) == [200, 401]
    success = next(r for r in results if r.status_code == 200)
    ac.cookies.clear()
    ac.cookies.update(success.cookies)
    headers = {"Authorization": "Bearer " + success.json()["access_token"]}
    ok(await ac.get("/api/v1/users/me", headers=headers))
    ok(await ac.post("/api/v1/users/logout"))
    for token in (headers, admin_auth["headers"]):
        assert (await ac.get("/api/v1/users/me", headers=token)).status_code == 401


async def test_password_change_ends_sessions(ac, admin_auth):
    ok(await ac.patch("/api/v1/users/me", headers=admin_auth["headers"], json={"password": "NewSecret!47"}))
    assert (await ac.post("/api/v1/jwt/refresh")).status_code == 401
    assert (await ac.get("/api/v1/users/me", headers=admin_auth["headers"])).status_code == 401


async def test_login_lock_and_expiry(ac, test_db_session, monkeypatch):
    monkeypatch.setattr(settings.app, "failed_attempts", 2)
    data = {"username": "admin@test.com", "password": "wrong"}
    for _ in range(2):
        assert (await ac.post("/api/v1/users/login", data=data)).status_code == 401
    data["password"] = "admin123"
    locked = await ac.post("/api/v1/users/login", data=data)
    assert locked.status_code == 429 and int(locked.headers["retry-after"]) > 0
    await test_db_session.execute(
        update(AuthWindow).values(expires_at=datetime.now(UTC) - timedelta(days=1))
    )
    await test_db_session.commit()
    ok(await ac.post("/api/v1/users/login", data=data))
    assert not await test_db_session.scalar(select(AuthWindow).where(AuthWindow.key.like("account:%")))


async def test_limits_across_aliases(ac, monkeypatch):
    monkeypatch.setattr(settings.app, "login_per_minute", 1)
    monkeypatch.setattr(settings.app, "refresh_per_minute", 1)
    for endpoint, body in (
        ("users/login", {"username": "nobody", "password": "invalid"}),
        ("jwt/refresh", {}),
    ):
        assert (await ac.post("/api/v1/" + endpoint, data=body)).status_code == 401
        assert (await ac.post("/api/v1/" + endpoint, data=body)).status_code == 429


def test_production_settings():
    required = settings.app.model_dump()
    required.update(environment="production", cookie_secure=True, cors_origins=["https://app.example.org"])
    assert AppConfig(**required).cookie_secure
    for extra in ({"cookie_secure": False}, {"cors_origins": ["*"]}):
        with pytest.raises(ValidationError):
            AppConfig(**(required | extra))


async def test_health_trace_metrics_and_offline_cache(workflow, offline_redis):
    w = workflow
    health = await w.client.get("/health")
    assert len(health.headers["X-Trace-ID"]) == 32
    assert ok(await w.client.get("/ready"))["status"] == "degraded"
    assert "business_http_requests_total" in (await w.client.get("/metrics")).text
    ok(await w.client.get(w.base + "/stage/board", headers=w.admin))
    task = await new_task(w)
    path = f"{w.base}/tasks/{task['id']}/comments"
    ok(await w.client.post(path, json={"text": "db"}, headers=w.employee), 201)
    assert ok(await w.client.get(path, headers=w.employee))[0]["text"] == "db"


async def test_concurrent_create_search_and_audit(workflow):
    w = workflow
    url = w.base + "/tasks/create-task"
    headers = {**w.manager, "Idempotency-Key": "unique-create"}
    body = {
        "title": "Milestone %",
        "description": "private",
        "deadline": "2020-01-01T10:00:00Z",
        "executor_user_id": w.ids.employee,
    }
    responses = await asyncio.gather(*(w.client.post(url, headers=headers, json=body) for _ in range(3)))
    ids = {ok(r, 201)["id"] for r in responses}
    assert len(ids) == 1
    task_id = ids.pop()
    conflict = await w.client.post(url, headers=headers, json={**body, "title": "other"})
    assert conflict.status_code == 409
    await new_task(w)
    listing = w.base + "/tasks"
    result = ok(await w.client.get(listing, headers=w.employee, params={"view":"flat","search": "%", "limit": 1}))
    assert [row["id"] for row in result] == [task_id]
    assert ok(await w.client.get(listing, headers=w.employee, params={"offset": 2})) == []
    assert (await w.client.get(listing, headers=w.employee, params={"limit": 201})).status_code == 422
    changed = ok(
        await w.client.patch(
            f"{listing}/update-task/{task_id}", headers=w.manager, json={"description": "changed"}
        )
    )
    assert changed["change_stage_at"] == result[0]["change_stage_at"]
    history = ok(await w.client.get(f"{listing}/{task_id}/history", headers=w.employee))
    assert [x["action"] for x in history] == ["task.updated", "task.created"]
    assert history[0]["details"] == {"fields": ["description"]}
    assert history[0]["author_id"] == w.ids.manager
    assert ok(await w.client.get(w.base + "/notifications", headers=w.employee))
    assert ok(await w.client.get(w.base + "/notifications", headers=w.other)) == []
    assert (await w.client.get(w.base + "/audit", headers=w.employee)).status_code == 403
    assert (await w.client.get(w.base + "/reports/workload", headers=w.employee)).status_code == 403
    report = ok(await w.client.get(w.base + "/reports/workload", headers=w.manager))
    assert report[0]["active"] == 2 and report[0]["overdue_deadline"] >= 1
    ok(
        await w.client.patch(
            f"{w.base}/members/{w.ids.other}", headers=w.admin, json={"role": "manager"}
        )
    )
    item = ok(await w.client.get(w.base + "/audit?limit=1", headers=w.admin))[0]
    assert item["action"] == "member.role"
    assert item["details"] == {"previous": "employee", "current": "manager"}


async def test_attachment_scope_size_and_content(workflow, monkeypatch):
    w = workflow
    a, b = await new_task(w), await new_task(w)
    path = f"{w.base}/tasks/{a['id']}/attachments"
    file = {"file": ("данные.txt", b"sample")}
    assert (await w.client.post(path, files=file, headers=w.other)).status_code == 403
    item = ok(await w.client.post(path, files=file, headers=w.employee), 201)
    assert ok(await w.client.get(path, headers=w.manager)) == [item]
    url = f"{path}/{item['id']}"
    response = await w.client.get(url, headers=w.employee)
    assert response.content == b"sample"
    assert response.headers["content-disposition"].startswith("attachment")
    assert (await w.client.get(url, headers=w.outsider)).status_code == 404
    wrong = f"{w.base}/tasks/{b['id']}/attachments/{item['id']}"
    assert (await w.client.get(wrong, headers=w.admin)).status_code == 404
    monkeypatch.setattr(settings.app, "attachment_bytes", 3)
    assert (await w.client.post(path, files=file, headers=w.employee)).status_code == 413


async def test_meeting_search_offset(workflow):
    w = workflow
    url = w.base + "/meeting"
    for day, title in enumerate(("Review", "Demo", "Demo 2"), 1):
        ok(
            await w.client.post(
                url,
                headers=w.admin,
                json={
                    "title": title,
                    "description": "Agenda",
                    "participants": [],
                    "start_time": f"2027-01-0{day}T08:00:00Z",
                    "end_time": f"2027-01-0{day}T09:00:00Z",
                },
            ),
            201,
        )
    result = ok(await w.client.get(url, headers=w.admin, params={"search": "demo", "limit": 1, "offset": 1}))
    assert [row["title"] for row in result] == ["Demo 2"]


async def test_api_creation_rollback_keeps_no_key_or_event(workflow):
    w = workflow
    headers = {**w.manager, "Idempotency-Key": "retry"}
    payload = {
        "title": "Return",
        "description": "Example",
        "deadline": "2027-01-01T00:00:00Z",
        "latest_comment": "test",
    }
    url = w.base + "/tasks/create-task"
    ok(await w.client.patch(w.base + "/config", headers=w.admin, json={"comments_enabled": False}))
    assert (await w.client.post(url, headers=headers, json=payload)).status_code == 409
    assert ok(await w.client.get(w.base + "/audit", headers=w.admin)) == []
    ok(await w.client.patch(w.base + "/config", headers=w.admin, json={"comments_enabled": True}))
    ok(await w.client.post(url, headers=headers, json=payload), 201)
    assert len(ok(await w.client.get(w.base + "/audit", headers=w.admin))) == 1


async def test_bootstrap_refuses_promoting_existing_account(test_user, database, monkeypatch):
    from src.database import init_db
    from src.models.model_user import User

    sessions, engine = database
    monkeypatch.setattr(init_db, "engine", engine)
    monkeypatch.setenv("BOOTSTRAP_DEMO_USERS", "false")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", test_user["email"])
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "StrongPass!1234")
    with pytest.raises(RuntimeError, match="non-admin"):
        await init_db.initialize_database()
    async with sessions() as session:
        user = await session.get(User, test_user["id"])
        assert [role.name for role in user.roles] == ["user"]


async def test_admin_role_edits_are_audited(workflow, monkeypatch):
    from types import SimpleNamespace
    from src.admin.view_admin_panel.team_class_admin import TeamMemberAdmin
    from src.main import admin
    from src.models.model_team import TeamMember
    from src.models.model_user import User

    w = workflow
    view = next(v for v in admin.views if isinstance(v, TeamMemberAdmin))
    monkeypatch.setattr(view, "session_maker", w.sessions)
    async with w.sessions() as session:
        pk = await session.scalar(select(TeamMember.id).where(TeamMember.user_id == w.ids.other))
        actor = await session.get(User, w.ids.admin)
    request = SimpleNamespace(state=SimpleNamespace(current_user=actor))
    await view.update_model(request, str(pk), {"role": "manager"})
    result = ok(await w.client.get(w.base + "/audit", headers=w.admin))
    assert result[0]["recipient_id"] == w.ids.other
    assert result[0]["author_id"] == w.ids.admin
    assert result[0]["details"] == {"previous": "employee", "current": "manager"}


async def test_invalid_password_is_not_reflected(ac):
    response = await ac.post(
        "/api/v1/users/register", json={"email": "user@test.com", "password": "unsafe"}
    )
    assert response.status_code == 422
    assert "unsafe" not in response.text
