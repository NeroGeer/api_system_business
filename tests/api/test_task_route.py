import pytest
from httpx import AsyncClient


async def create_task(client: AsyncClient, team_id: int, **overrides):
    payload = {
        "title": "Test task",
        "deadline": "2026-01-01T12:00:00Z",
        "description": "Task description",
        "executor_user_id": None,
    }
    payload.update(overrides)
    response = await client.post(
        f"/api/v1/teams/{team_id}/tasks/create-task", json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_create_task(admin_client: AsyncClient, team_with_member):
    task = await create_task(admin_client, team_with_member["id"])
    assert task["title"] == "Test task"
    assert task["description"] == "Task description"
    assert task["stage"]["type"] == "OPEN"


@pytest.mark.asyncio
async def test_get_all_tasks(admin_client: AsyncClient, team_with_member):
    await create_task(admin_client, team_with_member["id"])
    response = await admin_client.get(
        f"/api/v1/teams/{team_with_member['id']}/tasks?view=flat"
    )
    assert response.status_code == 200, response.text
    assert isinstance(response.json(), list)
    assert response.json()[0]["stage"]["type"] == "OPEN"


@pytest.mark.asyncio
async def test_get_task_by_id(admin_client: AsyncClient, team_with_member):
    task = await create_task(admin_client, team_with_member["id"])
    response = await admin_client.get(
        f"/api/v1/teams/{team_with_member['id']}/tasks/{task['id']}"
    )
    assert response.status_code == 200, response.text
    assert response.json()["id"] == task["id"]


@pytest.mark.asyncio
async def test_update_task(admin_client: AsyncClient, team_with_member):
    task = await create_task(admin_client, team_with_member["id"])
    response = await admin_client.patch(
        f"/api/v1/teams/{team_with_member['id']}/tasks/update-task/{task['id']}",
        json={"title": "Updated title", "description": "Updated description"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["title"] == "Updated title"
    assert response.json()["description"] == "Updated description"


@pytest.mark.asyncio
async def test_update_task_status_and_write_transaction(
    admin_client: AsyncClient, team_with_member, fake_redis
):
    team_id = team_with_member["id"]
    task = await create_task(admin_client, team_id, executor_user_id=team_with_member["user_id"])
    base_stage = f"/api/v1/teams/{team_id}/stage"
    stages = (await admin_client.get(base_stage)).json()["stages"]
    open_stage = next(item for item in stages if item["type"] == "OPEN")
    end_stage = next(item for item in stages if item["type"] == "END")

    configured = await admin_client.put(
        f"{base_stage}/transitions",
        json={"transitions": [{"from_stage_id": open_stage["id"], "to_stage_id": end_stage["id"], "requires_privilege": True}]},
    )
    assert configured.status_code == 200, configured.text

    response = await admin_client.patch(
        f"/api/v1/teams/{team_id}/tasks/update-task/{task['id']}/status",
        json={"stage_id": end_stage["id"], "grade": 4},
    )
    assert response.status_code == 200, response.text
    assert response.json()["stage"]["type"] == "END"
    assert response.json()["grade"] == 4

    fake_redis.data.clear()
    history = await admin_client.get(
        f"/api/v1/teams/{team_id}/tasks/{task['id']}/transactions"
    )
    assert history.status_code == 200, history.text
    assert len(history.json()) == 1
    assert history.json()[0]["from_stage"]["id"] == open_stage["id"]
    assert history.json()[0]["to_stage"]["id"] == end_stage["id"]


@pytest.mark.asyncio
async def test_update_task_status_rejects_unconfigured_transition(
    admin_client: AsyncClient, team_with_member
):
    team_id = team_with_member["id"]
    task = await create_task(admin_client, team_id)
    stages = (await admin_client.get(f"/api/v1/teams/{team_id}/stage")).json()["stages"]
    end_stage = next(item for item in stages if item["type"] == "END")

    response = await admin_client.patch(
        f"/api/v1/teams/{team_id}/tasks/update-task/{task['id']}/status",
        json={"stage_id": end_stage["id"], "grade": 4},
    )
    assert response.status_code == 422, response.text


@pytest.mark.asyncio
async def test_delete_task(admin_client: AsyncClient, team_with_member):
    task = await create_task(admin_client, team_with_member["id"])
    response = await admin_client.delete(
        f"/api/v1/teams/{team_with_member['id']}/tasks/delete-task/{task['id']}"
    )
    assert response.status_code == 204


@pytest.mark.asyncio
async def test_avg_grade(admin_client: AsyncClient, team_with_member):
    response = await admin_client.get(
        f"/api/v1/teams/{team_with_member['id']}/tasks/avg_grade",
        params={"start_date": "2026-01-01", "end_date": "2026-12-31"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["grade"] == 0.0


@pytest.mark.asyncio
async def test_task_date_filter_uses_exclusive_end_boundary(
    admin_client: AsyncClient, team_with_member
):
    team_id = team_with_member["id"]
    await create_task(
        admin_client, team_id, title="Inside range", deadline="2026-01-01T23:59:59Z"
    )
    await create_task(
        admin_client, team_id, title="Next day", deadline="2026-01-02T00:00:00Z"
    )
    response = await admin_client.get(
        f"/api/v1/teams/{team_id}/tasks",
        params={"view":"flat", "start_date": "2026-01-01", "end_date": "2026-01-01"},
    )
    assert response.status_code == 200, response.text
    assert [task["title"] for task in response.json()] == ["Inside range"]
