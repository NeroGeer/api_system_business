import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_calendar_returns_empty_list_for_user_without_teams(
    ac: AsyncClient, admin_auth
):
    response = await ac.get("/api/v1/calendar", headers=admin_auth["headers"])
    assert response.status_code == 200, response.text
    assert response.json() == []


@pytest.mark.asyncio
async def test_calendar_includes_task_from_member_team(
    admin_client: AsyncClient, team_with_member, test_user, ac: AsyncClient
):
    # The user who belongs to the team requests their personal calendar.
    login = await ac.post(
        "/api/v1/users/login",
        data={"username": test_user["email"], "password": test_user["password"]},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert login.status_code == 200, login.text
    task = await admin_client.post(
        f"/api/v1/teams/{team_with_member['id']}/tasks/create-task",
        json={
            "title": "Calendar task",
            "description": "Due today",
            "deadline": "2026-11-24T12:00:00Z",
            "executor_user_id": test_user["id"],
        },
    )
    assert task.status_code == 201, task.text
    calendar = await ac.get(
        "/api/v1/calendar",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        params={"start_date": "2026-11-24", "end_date": "2026-11-24"},
    )
    assert calendar.status_code == 200, calendar.text
    assert any(
        event["title"] == "Due today"
        for day in calendar.json()
        for event in day["events"]
    )
