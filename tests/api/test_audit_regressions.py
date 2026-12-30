async def test_missing_team_returns_domain_status(admin_client):
    response = await admin_client.get("/api/v1/teams/2147483000/")
    assert response.status_code == 404, response.text
    assert response.json()["detail"]


async def test_admin_assigns_manager_role(admin_client, team, test_user):
    response = await admin_client.post(
        f"/api/v1/teams/{team['id']}/members",
        json={"user_id": test_user["id"], "role": "manager"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["role"] == "manager"


async def test_missing_deadline_returns_422(admin_client, team):
    response = await admin_client.post(
        f"/api/v1/teams/{team['id']}/tasks/create-task",
        json={"title": "Task", "description": "Test"},
    )
    assert response.status_code == 422, response.text


async def test_employee_can_claim_unassigned_task(
    admin_client, user_client, team, test_user
):
    team_id = team["id"]
    member = await admin_client.post(
        f"/api/v1/teams/{team_id}/members",
        json={"user_id": test_user["id"], "role": "employee"},
    )
    assert member.status_code == 201, member.text
    task = await admin_client.post(
        f"/api/v1/teams/{team_id}/tasks/create-task",
        json={
            "title": "Claim me", "description": "Test",
            "deadline": "2026-12-01T12:00:00Z",
        },
    )
    assert task.status_code == 201, task.text
    task_id = task.json()["id"]
    response = await user_client.patch(
        f"/api/v1/teams/{team_id}/tasks/update-task/{task_id}/executor",
        json={"executor_user_id": test_user["id"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["executor_user_id"] == test_user["id"]
