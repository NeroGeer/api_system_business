from tests.api.test_task_route import create_task


async def middle(client, base, name):
    r = await client.post(f"{base}/stage/create-stage", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_reorder_middle(admin_client, team):
    base = f"/api/v1/teams/{team['id']}"
    a = await middle(admin_client, base, "A")
    b = await middle(admin_client, base, "B")
    c = await middle(admin_client, base, "C")
    for target, position, expected in [(c, 1, [c, a, b]), (c, 3, [a, b, c]), (b, 2, [a, b, c])]:
        r = await admin_client.patch(f"{base}/stage/{target}/position", json={"position": position})
        assert r.status_code == 200, r.text
        stages = r.json()["stages"]
        assert [s["id"] for s in stages[1:-1]] == expected
        assert [s["position"] for s in stages] == list(range(5))
    for target, position in [(stages[0]["id"], 1), (stages[-1]["id"], 1), (a, 4)]:
        r = await admin_client.patch(f"{base}/stage/{target}/position", json={"position": position})
        assert r.status_code == 409, r.text


async def test_task_lifecycle(admin_client, user_client, team_with_member):
    team_id = team_with_member["id"]
    user_id = team_with_member["user_id"]
    base = f"/api/v1/teams/{team_id}"
    m = await middle(admin_client, base, "Work")
    stages = (await admin_client.get(f"{base}/stage")).json()["stages"]
    o, e = stages[0]["id"], stages[-1]["id"]
    r = await admin_client.put(
        f"{base}/stage/transitions",
        json={
            "transitions": [
                dict(from_stage_id=a, to_stage_id=b, requires_privilege=False)
                for a, b in [(o, m), (o, e), (m, e), (e, m)]
            ]
        },
    )
    assert r.status_code == 200, r.text
    task = await create_task(admin_client, team_id)
    path = f"{base}/tasks/update-task/{task['id']}"

    async def move(stage, grade=None):
        return await admin_client.patch(f"{path}/status", json={"stage_id": stage, "grade": grade})

    async def assign(user):
        return await admin_client.patch(f"{path}/executor", json={"executor_user_id": user})

    assert (await move(m)).status_code == 422
    assert (await move(e, 5)).status_code == 422
    assert (await assign(user_id)).status_code == 200
    assert (await admin_client.delete(f"{base}/tasks/delete-task/{task['id']}")).status_code == 422
    assert (await move(m)).status_code == 200
    assert (await assign(None)).status_code == 422
    r = await move(e, 5)
    assert r.status_code == 200, r.text
    assert r.json()["executor_user_id"] is None
    assert r.json()["grade"] == 5
    assert (await assign(user_id)).status_code == 422
    r = await move(m)
    assert r.status_code == 200, r.text
    assert r.json()["executor_user_id"] == user_id
    assert r.json()["grade"] is None
    assert r.json()["close_date"] is None


async def test_employee_cannot_reorder_or_replace_executor(admin_client, user_client, team, test_user):
    base = f"/api/v1/teams/{team['id']}"
    r = await admin_client.post(f"{base}/members", json={"user_id": test_user["id"], "role": "employee"})
    assert r.status_code == 201, r.text
    m = await middle(admin_client, base, "Work")
    assert (
        await user_client.patch(f"{base}/stage/{m}/position", json={"position": 1})
    ).status_code == 403
    stages = (await admin_client.get(f"{base}/stage")).json()["stages"]
    r = await admin_client.put(
        f"{base}/stage/transitions",
        json={
            "transitions": [dict(from_stage_id=stages[0]["id"], to_stage_id=m, requires_privilege=False)]
        },
    )
    assert r.status_code == 200, r.text
    task = await create_task(admin_client, team["id"], executor_user_id=test_user["id"])
    path = f"{base}/tasks/update-task/{task['id']}"
    assert (await user_client.patch(f"{path}/status", json={"stage_id": m})).status_code == 200
    assert (
        await user_client.patch(f"{path}/executor", json={"executor_user_id": None})
    ).status_code == 403


async def test_manager_can_replace_executor_in_middle(
    admin_client, user_client, team_with_member, test_user
):
    from uuid import uuid4

    promoted = await admin_client.patch(
        f"/api/v1/teams/{team_with_member['id']}/members/{test_user['id']}", json={"role": "manager"}
    )
    assert promoted.status_code == 200
    base = f"/api/v1/teams/{team_with_member['id']}"
    m = await middle(admin_client, base, "Work")
    stages = (await admin_client.get(f"{base}/stage")).json()["stages"]
    r = await admin_client.put(
        f"{base}/stage/transitions",
        json={
            "transitions": [dict(from_stage_id=stages[0]["id"], to_stage_id=m, requires_privilege=False)]
        },
    )
    assert r.status_code == 200, r.text
    task = await create_task(admin_client, team_with_member["id"], executor_user_id=test_user["id"])
    path = f"{base}/tasks/update-task/{task['id']}"
    assert (await user_client.patch(f"{path}/status", json={"stage_id": m})).status_code == 200
    assert (
        await user_client.patch(f"{path}/executor", json={"executor_user_id": test_user["id"]})
    ).status_code == 422
    r = await admin_client.post(
        "/api/v1/users/register", json={"email": f"{uuid4()}@test.com", "password": "User!@#12345"}
    )
    assert r.status_code == 201, r.text
    second = r.json()["id"]
    r = await admin_client.post(f"{base}/members", json={"user_id": second, "role": "employee"})
    assert r.status_code == 201, r.text
    r = await user_client.patch(f"{path}/executor", json={"executor_user_id": second})
    assert r.status_code == 200, r.text
    assert r.json()["executor_user_id"] == second


async def test_employee_return_reason_history(admin_client, user_client, team_with_member, require_return_reason):
    team_id = team_with_member["id"]
    user_id = team_with_member["user_id"]
    base = f"/api/v1/teams/{team_id}"
    m = await middle(admin_client, base, "Work")
    stages = (await admin_client.get(f"{base}/stage")).json()["stages"]
    o, e = stages[0]["id"], stages[-1]["id"]
    r = await admin_client.put(
        f"{base}/stage/transitions",
        json={
            "transitions": [
                dict(from_stage_id=a, to_stage_id=b, requires_privilege=False)
                for a, b in [(o, m), (m, o), (m, e)]
            ]
        },
    )
    assert r.status_code == 200, r.text
    task = await create_task(admin_client, team_id)
    path = f"{base}/tasks/update-task/{task['id']}"
    r = await user_client.patch(f"{path}/executor", json={"executor_user_id": user_id})
    assert r.status_code == 200, r.text
    for reason in ("First return", "Latest return"):
        r = await user_client.patch(f"{path}/status", json={"stage_id": m})
        assert r.status_code == 200, r.text
        r = await user_client.patch(f"{path}/status", json={"stage_id": e, "grade": 5})
        assert r.status_code in (403, 422), r.text
        r = await user_client.patch(f"{path}/status", json={"stage_id": o})
        assert r.status_code == 422, r.text
        r = await user_client.patch(f"{path}/status", json={"stage_id": o, "return_reason": reason})
        assert r.status_code == 200, r.text
        assert (await user_client.get(f"{base}/tasks/{task['id']}/return-reasons")).json()[0][
            "text"
        ] == reason
        assert r.json()["executor_user_id"] == user_id
    r = await user_client.patch(f"{path}/executor", json={"executor_user_id": None})
    assert r.status_code == 422, r.text
    r = await user_client.patch(
        f"{path}/executor", json={"executor_user_id": None, "return_reason": "Released"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["executor_user_id"] is None
    assert (await user_client.get(f"{base}/tasks/{task['id']}/return-reasons")).json()[0][
        "text"
    ] == "Released"
    r = await admin_client.get(f"{base}/tasks/{task['id']}")
    assert r.status_code == 200, r.text
    assert (await user_client.get(f"{base}/tasks/{task['id']}/return-reasons")).json()[0][
        "text"
    ] == "Released"
    r = await user_client.patch(f"{path}/executor", json={"executor_user_id": user_id})
    assert r.status_code == 200, r.text


async def test_latest_comment_history(admin_client, user_client, team, test_user):
    team_id = team["id"]
    base = f"/api/v1/teams/{team_id}"
    user_id = test_user["id"]
    r = await admin_client.post(f"{base}/members", json={"user_id": user_id, "role": "employee"})
    assert r.status_code == 201, r.text
    m = await middle(admin_client, base, "Work")
    stages = (await admin_client.get(f"{base}/stage")).json()["stages"]
    o = stages[0]["id"]
    r = await admin_client.put(
        f"{base}/stage/transitions",
        json={
            "transitions": [
                dict(from_stage_id=a, to_stage_id=b, requires_privilege=False)
                for a, b in [(o, m), (m, o)]
            ]
        },
    )
    assert r.status_code == 200, r.text
    task = await create_task(admin_client, team_id)
    assert "latest_comment" not in task
    path = f"{base}/tasks/update-task/{task['id']}"
    url = f"{path}/latest-comment"
    r = await user_client.patch(url, json={"latest_comment": "Not assigned"})
    assert r.status_code == 403, r.text
    r = await user_client.patch(f"{path}/executor", json={"executor_user_id": user_id})
    assert r.status_code == 200, r.text
    for invalid in (None, "", "   ", "x" * 2001):
        r = await user_client.patch(url, json={"latest_comment": invalid})
        assert r.status_code == 422, r.text
    r = await user_client.patch(url, json={"latest_comment": "Waiting for data"})
    assert r.status_code == 200, r.text
    assert (await user_client.get(f"{base}/tasks/{task['id']}/latest-comments")).json()[0][
        "text"
    ] == "Waiting for data"
    r = await user_client.patch(f"{path}/status", json={"stage_id": m, "latest_comment": "Working"})
    assert r.status_code == 200, r.text
    assert (await user_client.get(f"{base}/tasks/{task['id']}/latest-comments")).json()[0][
        "text"
    ] == "Working"
    r = await user_client.patch(f"{path}/status", json={"stage_id": o, "return_reason": "Blocked"})
    assert r.status_code == 200, r.text
    assert (await user_client.get(f"{base}/tasks/{task['id']}/latest-comments")).json()[0][
        "text"
    ] == "Working"
    assert (await user_client.get(f"{base}/tasks/{task['id']}/return-reasons")).json()[0][
        "text"
    ] == "Blocked"
    r = await user_client.patch(url, json={"latest_comment": "Latest update"})
    assert r.status_code == 200, r.text
    r = await admin_client.get(f"{base}/tasks/{task['id']}")
    assert r.status_code == 200, r.text
    assert (await user_client.get(f"{base}/tasks/{task['id']}/latest-comments")).json()[0][
        "text"
    ] == "Latest update"
    assert (await user_client.get(f"{base}/tasks/{task['id']}/return-reasons")).json()[0][
        "text"
    ] == "Blocked"
