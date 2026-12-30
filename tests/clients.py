from uuid import uuid4

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from src.core.security.hash_password import hash_password
from src.database.insert_perm import insert_rbac_data
from src.main import app
from src.models.model_user import User, Role


@pytest_asyncio.fixture
async def test_db_session(database):
    sessions, engine = database
    async with engine.begin() as conn:
        await insert_rbac_data(conn)
    async with sessions() as session:
        session.add(
            User(
                email="admin@test.com",
                hashed_password=hash_password("admin123"),
                is_active=True,
                roles=[await session.get(Role, 1)],
            )
        )
        await session.commit()
        yield session


@pytest_asyncio.fixture
async def ac(test_db_session):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest_asyncio.fixture
async def anon_client(ac):
    return ac


@pytest_asyncio.fixture
async def admin_auth(ac):
    r = await ac.post("/api/v1/users/login", data={"username": "admin@test.com", "password": "admin123"})
    assert r.status_code == 200, r.text
    return {
        **r.json(),
        "headers": {"Authorization": "Bearer " + r.json()["access_token"]},
        "cookies": r.cookies,
    }


@pytest_asyncio.fixture
async def admin_client(ac, admin_auth):
    ac.headers.update(admin_auth["headers"])
    return ac


@pytest_asyncio.fixture
async def test_user(ac):
    data = {"email": f"{uuid4()}@test.com", "password": "User!@#12345"}
    response = await ac.post("/api/v1/users/register", json=data)
    assert response.status_code == 201, response.text
    return {**data, "id": response.json()["id"]}


@pytest_asyncio.fixture
async def user_client(test_user):
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        login = await client.post(
            "/api/v1/users/login", data={"username": test_user["email"], "password": test_user["password"]}
        )
        client.headers.update({"Authorization": "Bearer " + login.json()["access_token"]})
        yield client


@pytest_asyncio.fixture
async def team(admin_client):
    response = await admin_client.post(
        "/api/v1/admin/create-team", json={"name": "Test", "invite_code": str(uuid4())}
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest_asyncio.fixture
async def team_with_member(admin_client, team, test_user):
    member = await admin_client.post(
        f"/api/v1/teams/{team['id']}/members", json={"user_id": test_user["id"], "role": "employee"}
    )
    assert member.status_code == 201, member.text
    return {**team, "user_id": test_user["id"]}


@pytest_asyncio.fixture
async def task_in_team(admin_client, team):
    response = await admin_client.post(
        f"/api/v1/teams/{team['id']}/tasks/create-task",
        json={"title": "Task", "description": "Example", "deadline": "2027-01-01T12:00:00Z"},
    )
    assert response.status_code == 201, response.text
    return {"task_id": response.json()["id"], "team_id": team["id"]}
