import pytest


@pytest.mark.parametrize("requires_privilege", [True, False])
async def test_employee_transition_policy(
    admin_client, user_client, team, test_user, requires_privilege
):
    team_id = team['id']
    base = f'/api/teams/{team_id}'
    member = await admin_client.post(
        f'{base}/members', json={'user_id': test_user['id'], 'role': 'employee'}
    )
    assert member.status_code == 201, member.text
    stages = (await admin_client.get(f'{base}/stage')).json()['stages']
    edge = dict(from_stage_id=stages[0]['id'], to_stage_id=stages[-1]['id'],
                requires_privilege=requires_privilege)
    configured = await admin_client.put(
        f'{base}/stage/transitions', json={'transitions': [edge]}
    )
    assert configured.status_code == 200, configured.text
    board = await user_client.get(f'{base}/stage/board')
    assert board.status_code == 200, board.text
    assert board.json()['is_privileged'] is False
    assert board.json()['transitions'] == ([] if requires_privilege else [edge])
    stage_response = await user_client.get(f'{base}/stage')
    assert stage_response.status_code == 200, stage_response.text
    assert set(stage_response.json()) == {'team_id', 'stages'}
    assert stage_response.json()['stages'] == stages
    transition_response = await user_client.get(f'{base}/stage/transitions')
    assert transition_response.status_code == 200, transition_response.text
    assert set(transition_response.json()) == {'team_id', 'transitions'}
    assert transition_response.json()['transitions'] == (
        [] if requires_privilege else [edge]
    )
    assert (await user_client.put(f'{base}/stage/transitions',
                                  json={'transitions': []})).status_code == 403
    task = await admin_client.post(f'{base}/tasks/create-task', json={
        'title': 'Task', 'description': 'Test',
        'deadline': '2027-01-01T12:00:00Z',
        'executor_user_id': test_user['id'],
    })
    assert task.status_code == 201, task.text
    response = await user_client.patch(
        f"{base}/tasks/update-task/{task.json()['id']}/status",
        json={'stage_id': stages[-1]['id'], 'grade': 5},
    )
    assert response.status_code == (422 if requires_privilege else 200), response.text
