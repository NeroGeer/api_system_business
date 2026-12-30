"""Integration suite uses a disposable schema in an explicitly selected test DB."""

import os
from uuid import uuid4

import pytest
import pytest_asyncio

from dotenv import dotenv_values

for key, value in dotenv_values("src/.env.example").items():
    if value is not None and key not in {"APP_CONFIG__DB__URL", "APP_CONFIG__JWT__SECRET_KEY", "APP_CONFIG__APP__ENVIRONMENT", "APP_CONFIG__APP__LOG_LEVEL"}:
        os.environ.setdefault(key, value)

# Importing the application must not require the user's private .env or DB.
# Tests override the actual session dependency before sending requests.
for key, value in {
    "APP_CONFIG__DB__URL": "postgresql+asyncpg://test:test@localhost/test",
    "APP_CONFIG__JWT__SECRET_KEY": "test-only-secret-not-for-production",
    "APP_CONFIG__JWT__ALGORITHM": "HS256",
    "APP_CONFIG__JWT__ACCESS_EXPIRE_MIN": "30",
    "APP_CONFIG__JWT__REFRESH_EXPIRE_DAYS": "7",
    "APP_CONFIG__APP__BASE_USER_ROLE_NAME": "user",
    "APP_CONFIG__APP__DEFAULT_ROLE_ID": "2",
    "APP_CONFIG__APP__ENVIRONMENT": "test",
    "APP_CONFIG__APP__COOKIE_SECURE": "false",
    "APP_CONFIG__APP__LOG_LEVEL": "WARNING",
}.items():
    os.environ.setdefault(key, value)

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from alembic import command
from alembic.config import Config
from src.database.team_config import seed_team_config
from src.main import app
from src.database.database import get_session, get_redis_client
from redis.exceptions import ConnectionError as RedisConnectionError


class MemoryRedis:
    async def ping(self):
        return True

    def __init__(self):
        self.data = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, **kwargs):
        self.data[key] = value

    async def delete(self, *keys):
        for key in keys:
            self.data.pop(key, None)


class OfflineRedis:
    async def ping(self):
        raise RedisConnectionError("offline")

    async def get(self, *args, **kwargs):
        raise RedisConnectionError("offline during test")

    async def set(self, *args, **kwargs):
        raise RedisConnectionError("offline during test")

    async def delete(self, *args, **kwargs):
        raise RedisConnectionError("offline during test")


@pytest.fixture
def offline_redis(database, monkeypatch):
    async def test_redis():
        yield OfflineRedis()

    monkeypatch.setitem(app.dependency_overrides, get_redis_client, test_redis)


def upgrade(conn):
    config = Config("alembic.ini")
    config.attributes["connection"] = conn
    command.upgrade(config, "head")


@pytest_asyncio.fixture
async def database(fake_redis):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to a disposable PostgreSQL test database")
    schema = f"test_workflow_{uuid4().hex}"
    root = create_async_engine(url)
    async with root.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(upgrade)
            await seed_team_config(conn)

        async def test_session():
            async with sessions() as session:
                try:
                    yield session
                finally:
                    if session.in_transaction():
                        await session.rollback()

        cache = fake_redis

        async def test_redis():
            yield cache

        app.dependency_overrides[get_session] = test_session
        app.dependency_overrides[get_redis_client] = test_redis
        yield sessions, engine
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_redis_client, None)
        await engine.dispose()
        async with root.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await root.dispose()


pytest_plugins = ["tests.api.workflow_helpers", "tests.clients"]

@pytest.fixture
def fake_redis():
    return MemoryRedis()


@pytest.fixture(autouse=True)
def fast_test_hashes(monkeypatch):
    import bcrypt
    original = bcrypt.gensalt
    monkeypatch.setattr(bcrypt, "gensalt", lambda: original(rounds=4))


@pytest_asyncio.fixture
async def require_return_reason(database):
    """Enable the optional business rule only in scenarios which require it."""
    _, engine = database
    async with engine.begin() as conn:
        await conn.execute(text(
            "UPDATE team_configs SET enabled = true WHERE team_id IS NULL "
            "AND name = 'task.return_reason_required'"
        ))
