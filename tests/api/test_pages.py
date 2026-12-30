from src.main import app
from tests.api.workflow_helpers import new_task, ok, stage


def test_collection_contracts():
    paths = app.openapi()["paths"]
    for path, methods in paths.items():
        if "get" not in methods:
            continue
        endpoint = methods["get"]
        content = endpoint["responses"]["200"].get("content", {})
        schema = content.get("application/json", {}).get("schema", {})
        if schema.get("type") != "array":
            continue
        names = {param["name"] for param in endpoint["parameters"]}
        assert {"limit", "search"} <= names and names & {"before", "offset"}, path


async def test_member_filter_and_empty_page(team_with_member, admin_client, test_user):
    url = f"/api/v1/teams/{team_with_member['id']}/"
    for path in (url, url + "members"):
        body = ok(await admin_client.get(path + "?limit=1&role=employee&search=TEST.COM"))
        assert body["members"][0]["user"]["email"] == test_user["email"]
        assert ok(await admin_client.get(path + "?offset=1"))["members"] == []
        assert ok(await admin_client.get(path + "?role=manager"))["members"] == []
        assert (await admin_client.get(path + "?limit=201")).status_code == 422


async def test_transition_visibility_without_pagination(workflow):
    w = workflow
    path = w.base + "/stage"
    rows = ok(await w.client.get(path + "?stage_type=MIDDLE&search=WoRk", headers=w.employee))
    assert [s["name"] for s in rows["stages"]] == ["Work"]
    assert ok(await w.client.get(path + "?offset=300", headers=w.employee))["stages"] == w.stages
    for user in [w.employee, w.admin]:
        board = ok(await w.client.get(path + "/board", headers=user))
        url = path + "/transitions"
        page = ok(await w.client.get(url + "?limit=6&offset=2", headers=user))
        assert page["transitions"] == board["transitions"]
        end = w.stages[-1]["id"]
        links = ok(await w.client.get(url + f"?to_stage_id={end}&search=work", headers=user))
        if user == w.employee:
            assert links["transitions"] == []
        else:
            assert len(links["transitions"]) == 1
            assert links["transitions"][0]["requires_privilege"] is True


async def test_calendar_combined_page(workflow):
    w = workflow
    task = await new_task(w)
    data = {
        "title": "Task planning",
        "description": "Review",
        "start_time": "2030-01-01T08:00:00Z",
        "end_time": "2030-01-01T09:00:00Z",
    }
    ok(await w.client.post(w.base + "/meeting", json=data, headers=w.admin), 201)
    path = "/api/v1/calendar?start_date=2030-01-01&search=task&limit=1"
    first = ok(await w.client.get(path, headers=w.employee))
    assert first[0]["events"][0]["type"] == "meeting"
    second = ok(await w.client.get(path + "&offset=1", headers=w.employee))
    assert second[0]["events"][0]["id"] == task["id"]
    assert second == ok(await w.client.get(path + "&event_type=task", headers=w.employee))
    assert ok(await w.client.get(path, headers=w.outsider)) == []


async def test_notes_history_and_report_queries(workflow):
    w = workflow
    task = await new_task(w, comment="Waiting")
    path = f"{w.base}/tasks/{task['id']}"
    ok(await stage(w, task["id"], w.stages[1]["id"]))
    events = ok(await w.client.get(path + "/transactions?search=work&limit=1", headers=w.manager))
    assert len(events) == 1
    assert ok(await w.client.get(path + "/transactions?search=missing", headers=w.manager)) == []
    assert ok(await w.client.get(path + "/latest-comments?search=wait", headers=w.manager))[0]["text"] == "Waiting"
    assert (await w.client.get(path + "/return-reasons?limit=4", headers=w.manager)).status_code == 422
    for url in (path + "/history", w.base + "/audit", w.base + "/notifications"):
        items = ok(
            await w.client.get(
                url + f"?search=created&author_id={w.ids.admin}&limit=1",
                headers=w.employee if url.endswith("notifications") else w.admin,
            )
        )
        assert len(items) == 1
    report = w.base + "/reports/workload?search=task&limit=1"
    assert ok(await w.client.get(report, headers=w.admin))[0]["active"] == 1
    assert ok(await w.client.get(report + "&offset=1", headers=w.admin)) == []


async def test_profile_and_admin_membership_paging(admin_client, team):
    ok(await admin_client.post("/api/v1/users/join-team", params={"invite_code": team["invite_code"]}), 201)
    for endpoint, field in [("/api/v1/admin", "team_memberships"), ("/api/v1/users/me", "teams")]:
        assert len(ok(await admin_client.get(endpoint + "?search=TEST&limit=1"))[field]) == 1
        assert ok(await admin_client.get(endpoint + "?offset=1"))[field] == []
        assert ok(await admin_client.get(endpoint + "?search=absent"))[field] == []
