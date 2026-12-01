from httpx import AsyncClient


async def test_stage_crud_and_config_contract(admin_client: AsyncClient, team):
    base = f"/api/teams/{team['id']}/stage"

    response = await admin_client.get(base)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["team_id"] == team["id"]
    assert [item["type"] for item in payload["stages"]] == ["OPEN", "END"]

    created = await admin_client.post(
        f"{base}/create-stage", json={"name": "In progress"}
    )
    assert created.status_code == 201, created.text
    middle = created.json()
    assert middle["type"] == "MIDDLE"
    assert middle["position"] == 1

    by_id = await admin_client.get(f"{base}/{middle['id']}")
    assert by_id.status_code == 200, by_id.text
    assert by_id.json()["id"] == middle["id"]

    config = await admin_client.get(f"{base}/board")
    assert config.status_code == 200, config.text
    assert config.json()["team_id"] == team["id"]
    assert len(config.json()["stages"]) == 3

    transitions = [
        {"from_stage_id": payload["stages"][0]["id"], "to_stage_id": middle["id"], "requires_privilege": True},
        {"from_stage_id": middle["id"], "to_stage_id": payload["stages"][1]["id"], "requires_privilege": True},
    ]
    replaced = await admin_client.put(
        f"{base}/transitions", json={"transitions": transitions}
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["transitions"] == transitions

    listed = await admin_client.get(f"{base}/transitions")
    assert listed.status_code == 200, listed.text
    assert listed.json()["transitions"] == transitions

    renamed = await admin_client.patch(
        f"{base}/update-stage/{middle['id']}", json={"name": "Doing"}
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Doing"

    deleted = await admin_client.delete(f"{base}/delete-stage/{middle['id']}")
    assert deleted.status_code == 200, deleted.text

    final_config = await admin_client.get(f"{base}/board")
    assert final_config.status_code == 200, final_config.text
    assert len(final_config.json()["stages"]) == 2
    assert final_config.json()["transitions"] == []


async def test_stage_rejects_position_after_end(admin_client: AsyncClient, team):
    base = f"/api/teams/{team['id']}/stage"
    response = await admin_client.post(
        f"{base}/create-stage", json={"name": "Invalid", "position": 99}
    )
    assert response.status_code == 409, response.text


async def test_transition_rejects_self_transition(admin_client: AsyncClient, team):
    base = f"/api/teams/{team['id']}/stage"
    stages = (await admin_client.get(base)).json()["stages"]
    response = await admin_client.put(
        f"{base}/transitions",
        json={"transitions": [{"from_stage_id": stages[0]["id"], "to_stage_id": stages[0]["id"], "requires_privilege": True}]},
    )
    assert response.status_code == 422, response.text


async def test_delete_middle_then_insert_preserves_positions(admin_client, team):
    base = f"/api/teams/{team['id']}/stage"
    for name in ('First', 'Second'):
        response = await admin_client.post(f'{base}/create-stage', json={'name': name})
        assert response.status_code == 201, response.text
        if name == 'First':
            first_id = response.json()['id']
    response = await admin_client.delete(f'{base}/delete-stage/{first_id}')
    assert response.status_code == 200, response.text
    response = await admin_client.post(f'{base}/create-stage', json={'name': 'Third'})
    assert response.status_code == 201, response.text
    response = await admin_client.get(base)
    assert response.status_code == 200, response.text
    stages = response.json()['stages']
    assert [s['position'] for s in stages] == [0, 1, 2, 3]
    assert [s['type'] for s in stages] == ['OPEN', 'MIDDLE', 'MIDDLE', 'END']


async def test_separate_reads_reject_nonmember(user_client, team):
    base = f"/api/teams/{team['id']}/stage"
    for path in (base, f"{base}/transitions"):
        response = await user_client.get(path)
        assert response.status_code == 404, response.text
