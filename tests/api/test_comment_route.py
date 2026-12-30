import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_create_comment(admin_client: AsyncClient, task_in_team):
    response = await admin_client.post(
        f"/api/v1/teams/{task_in_team['team_id']}/tasks/{task_in_team['task_id']}/comments",
        json={"text": "My comment"}
    )

    assert response.status_code == 201
    data = response.json()
    assert data["text"] == "My comment"
    assert "id" in data


@pytest.mark.asyncio
async def test_get_comments_uses_cache_consistently(admin_client: AsyncClient, task_in_team):
    base = f"/api/v1/teams/{task_in_team['team_id']}/tasks/{task_in_team['task_id']}/comments"
    created = await admin_client.post(base, json={"text": "Cached comment"})
    assert created.status_code == 201, created.text

    first = await admin_client.get(base)
    second = await admin_client.get(base)

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()[0]["text"] == "Cached comment"


@pytest.mark.asyncio
async def test_update_comment(admin_client: AsyncClient, task_in_team):
    create = await admin_client.post(
        f"/api/v1/teams/{task_in_team['team_id']}/tasks/{task_in_team['task_id']}/comments",
        json={"text": "Old comment"}
    )
    comment_id = create.json()["id"]

    response = await admin_client.patch(
        f"/api/v1/teams/{task_in_team['team_id']}/tasks/{task_in_team['task_id']}/comments/{comment_id}",
        json={"text": "Updated comment"}
    )

    assert response.status_code == 200
    assert response.json()["text"] == "Updated comment"


@pytest.mark.asyncio
async def test_delete_comment(admin_client: AsyncClient, task_in_team):
    create = await admin_client.post(
        f"/api/v1/teams/{task_in_team['team_id']}/tasks/{task_in_team['task_id']}/comments",
        json={"text": "To delete"}
    )
    comment_id = create.json()["id"]

    response = await admin_client.delete(
        f"/api/v1/teams/{task_in_team['team_id']}/tasks/{task_in_team['task_id']}/comments/{comment_id}"
    )

    assert response.status_code == 204

