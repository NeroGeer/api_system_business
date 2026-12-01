from collections.abc import AsyncGenerator
import os
import uuid

import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    create_async_engine, async_sessionmaker, AsyncSession,
)
from sqlalchemy.pool import NullPool

TEST_SETTINGS = {
    "DB__URL": "postgresql+asyncpg://user:password@localhost:5432/test_db",
    "JWT__SECRET_KEY": "test-only-secret-not-for-production",
    "JWT__ALGORITHM": "HS256",
    "JWT__ACCESS_EXPIRE_MIN": "30",
    "JWT__REFRESH_EXPIRE_DAYS": "7",
    "APP__BASE_USER_ROLE_NAME": "user",
    "APP__DEFAULT_ROLE_ID": "2",
    "APP__DEBUG_MODE_DROP_BASE": "false",
    "APP__COOKIE_SECURE": "false",
}
for key, value in TEST_SETTINGS.items():
    os.environ[f"APP_CONFIG__{key}"] = value


TEST_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://user:password@localhost:5432/test_db",
)


@pytest_asyncio.fixture(scope="session")
async def app():
    from src.main import app as application

    return application


@pytest_asyncio.fixture(scope="session")
async def test_engine(ensure_test_database):
    engine = create_async_engine(ensure_test_database, poolclass=NullPool)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def test_async_session(test_engine):
    return async_sessionmaker(bind=test_engine, expire_on_commit=False)


class FakeRedis:
    """Per-test in-memory Redis substitute implementing the used API."""

    def __init__(self):
        self.data: dict[str, str] = {}

    async def get(self, key, *args, **kwargs):
        return self.data.get(key)

    async def set(self, key, value, *args, **kwargs):
        self.data[key] = value
        return True

    async def delete(self, *keys):
        deleted = 0
        for key in keys:
            deleted += int(key in self.data)
            self.data.pop(key, None)
        return deleted

    async def ping(self):
        return True


@pytest_asyncio.fixture(scope="session")
async def ensure_test_database():
    """Create the dedicated test database when it does not exist."""
    parsed = make_url(TEST_DB_URL)
    database_name = parsed.database
    if not database_name or not database_name.startswith("test_"):
        raise RuntimeError("TEST_DATABASE_URL must use a test_ database")

    isolated_name = f"test_{uuid.uuid4().hex}"
    admin_url = parsed.set(database="postgres")
    engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            await conn.exec_driver_sql(f'CREATE DATABASE "{isolated_name}"')
        try:
            yield parsed.set(database=isolated_name)
        finally:
            async with engine.connect() as conn:
                await conn.exec_driver_sql(f'DROP DATABASE "{isolated_name}"')
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def test_prepare_database(test_engine, app):
    """Give every test a clean schema and deterministic RBAC seed data."""
    from src.database.insert_perm import insert_rbac_data
    from src.models.model_base import Base
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
        await insert_rbac_data(conn, include_demo_users=True)
    try:
        yield
    finally:
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture
async def fake_redis():
    return FakeRedis()


@pytest_asyncio.fixture
async def override_app_dependencies(
    fake_redis, test_prepare_database, app, test_async_session
):
    from src.database.database import get_session, get_redis_client

    async def _override_session():
        async with test_async_session() as session:
            yield session

    async def _override_redis():
        return fake_redis

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_redis_client] = _override_redis
    yield
    app.dependency_overrides.pop(get_session, None)
    app.dependency_overrides.pop(get_redis_client, None)


@pytest_asyncio.fixture
async def test_db_session(test_prepare_database, test_async_session) -> AsyncGenerator[AsyncSession, None]:
    async with test_async_session() as session:
        yield session


@pytest_asyncio.fixture
async def ac(override_app_dependencies, app) -> AsyncGenerator[AsyncClient, None]:
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield client


@pytest_asyncio.fixture
async def admin_auth(ac: AsyncClient):
    payload = {"email": "admin@test.com", "password": "admin123"}
    # The seeded admin is used in tests; register only if the endpoint allows it.
    login = await ac.post(
        "/api/users/login",
        data={"username": payload["email"], "password": payload["password"]},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    return {
        "access_token": token,
        "headers": {"Authorization": f"Bearer {token}"},
        "cookies": login.cookies,
    }


@pytest_asyncio.fixture
async def test_user(ac: AsyncClient):
    payload = {
        "email": f"user_{uuid.uuid4()}@test.com",
        "password": "User!@#12345",
    }
    response = await ac.post("/api/users/register", json=payload)
    assert response.status_code == 201, response.text
    return {"email": payload["email"], "password": payload["password"], "id": response.json()["id"]}


@pytest_asyncio.fixture
async def anon_client(ac: AsyncClient):
    return ac


@pytest_asyncio.fixture
async def admin_client(ac: AsyncClient, admin_auth):
    ac.headers.update(admin_auth["headers"])
    return ac


@pytest_asyncio.fixture
async def user_client(test_user, app):
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        login = await client.post(
            "/api/users/login",
            data={"username": test_user["email"], "password": test_user["password"]},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert login.status_code == 200, login.text
        client.headers.update({"Authorization": f"Bearer {login.json()['access_token']}"})
        yield client


@pytest_asyncio.fixture
async def team(admin_auth, ac: AsyncClient):
    payload = {"name": f"Test Team {uuid.uuid4()}", "invite_code": str(uuid.uuid4())}
    response = await ac.post("/api/admin/create-team", json=payload, headers=admin_auth["headers"])
    assert response.status_code == 201, response.text
    return response.json()


@pytest_asyncio.fixture
async def team_with_member(admin_client: AsyncClient, test_user):
    response = await admin_client.post(
        "/api/admin/create-team",
        json={"name": f"Test Team {uuid.uuid4()}", "invite_code": str(uuid.uuid4())},
    )
    assert response.status_code == 201, response.text
    team_data = response.json()
    add = await admin_client.post(
        f"/api/teams/{team_data['id']}/members",
        json={"user_id": test_user["id"], "role": "manager"},
    )
    assert add.status_code == 201, add.text
    return {
        "id": team_data["id"], "invite_code": team_data["invite_code"],
        "name": team_data["name"], "user_id": test_user["id"],
    }


@pytest_asyncio.fixture
async def task_in_team(admin_client: AsyncClient, team_with_member):
    response = await admin_client.post(
        f"/api/teams/{team_with_member['id']}/tasks/create-task",
        json={
            "deadline": "2026-01-01T12:00:00Z",
            "title": "Test task",
            "description": "Task description",
            "executor_user_id": team_with_member["user_id"],
        },
    )
    assert response.status_code == 201, response.text
    return {"team_id": team_with_member["id"], "task_id": response.json()["id"]}
