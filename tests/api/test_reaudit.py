import asyncio

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from src.admin.view_admin_panel.user_class_admin import UserAdmin
from src.database.config import settings
from src.database.database import get_session
from src.main import admin, app
from src.models.model_user import User
from tests.api.workflow_helpers import new_task, ok


async def test_meeting_manager_concurrent_retries_and_times(workflow):
    w = workflow
    url = w.base + "/meeting"
    body = {
        "title": "Weekly",
        "description": "Review",
        "start_time": "2027-01-03T08:00:00Z",
        "end_time": "2027-01-03T09:00:00Z",
        "participants": [w.ids.employee],
    }
    headers = {**w.manager, "Idempotency-Key": "weekly-3"}
    results = await asyncio.gather(*(w.client.post(url, headers=headers, json=body) for _ in range(3)))
    ids = {ok(r, 201)["id"] for r in results}
    assert len(ids) == 1
    assert len(ok(await w.client.get(url, headers=w.admin))) == 1
    changed = await w.client.post(url, headers=headers, json={**body, "title": "changed"})
    assert changed.status_code == 409
    item = f"{url}/{ids.pop()}"
    assert (
        await w.client.put(item, headers=w.manager, json={"end_time": "2027-01-03T10:00:00"})
    ).status_code == 422
    assert (
        await w.client.put(item, headers=w.manager, json={"end_time": "2027-01-05T10:00:00Z"})
    ).status_code == 400
    assert (await w.client.post(url, headers=w.employee, json=body)).status_code == 403


async def test_chat_pages_preserve_complete_cache(workflow):
    w = workflow
    task = await new_task(w)
    path = f"{w.base}/tasks/{task['id']}/comments"
    for text in ("one", "two", "three"):
        ok(await w.client.post(path, headers=w.employee, json={"text": text}), 201)
    full = ok(await w.client.get(path, headers=w.manager))
    assert len(full) == 3
    assert ok(await w.client.get(path + "?limit=1&offset=1", headers=w.manager)) == full[1:2]
    assert ok(await w.client.get(path, headers=w.manager)) == full
    assert (await w.client.get(path + "?limit=0", headers=w.manager)).status_code == 422


async def test_removed_member_loses_access_to_own_chat(workflow):
    w = workflow
    task = await new_task(w)
    path = f"{w.base}/tasks/{task['id']}/comments"
    msg = ok(await w.client.post(path, headers=w.manager, json={"text": "first"}), 201)
    assert (
        await w.client.delete(f"{w.base}/members/{w.ids.manager}", headers=w.admin)
    ).status_code == 204
    url = f"{path}/{msg['id']}"
    assert (await w.client.patch(url, headers=w.manager, json={"text": "changed"})).status_code == 404
    assert (await w.client.delete(url, headers=w.manager)).status_code == 404
    assert ok(await w.client.get(path, headers=w.admin)) == [msg]


async def test_bearer_logout_only_ends_one_session(ac, admin_auth):
    first = admin_auth["headers"]
    second = ok(
        await ac.post("/api/v1/users/login", data={"username": "admin@test.com", "password": "admin123"})
    )
    ac.cookies.clear()
    ok(await ac.post("/api/v1/users/logout", headers=first))
    assert (await ac.get("/api/v1/users/me", headers=first)).status_code == 401
    ok(await ac.get("/api/v1/users/me", headers={"Authorization": "Bearer " + second["access_token"]}))


async def test_admin_password_update_revokes_api(ac, admin_auth, test_db_session):
    user = await test_db_session.scalar(select(User).where(User.email == "admin@test.com"))
    view = next(v for v in admin.views if isinstance(v, UserAdmin))
    await view.on_model_change({"hashed_password": "UpdatedSecret!88"}, user, False, None)
    await test_db_session.commit()
    assert (await ac.get("/api/v1/users/me", headers=admin_auth["headers"])).status_code == 401
    assert (await ac.post("/api/v1/jwt/refresh")).status_code == 401


async def test_secure_login_cookies(ac, monkeypatch):
    monkeypatch.setattr(settings.app, "cookie_secure", True)
    response = await ac.post(
        "/api/v1/users/login", data={"username": "admin@test.com", "password": "admin123"}
    )
    ok(response)
    cookies = response.headers.get_list("set-cookie")
    assert len(cookies) == 2
    for cookie in cookies:
        assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie


async def test_database_down_readiness(monkeypatch):
    class Down:
        async def execute(self, query):
            raise ConnectionError("simulated offline")

    monkeypatch.setitem(app.dependency_overrides, get_session, lambda: Down())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/health")).status_code == 200
        assert (await client.get("/ready")).status_code == 503


async def test_cors_denies_unknown_origin_and_never_uses_star(ac):
    response = await ac.options(
        "/api/v1/users/login",
        headers={"Origin": "https://unknown.example", "Access-Control-Request-Method": "POST"},
    )
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers
