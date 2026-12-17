import asyncio

import pytest

from tests.api.workflow_helpers import (
    workflow, ok, )

pytestmark = pytest.mark.asyncio

async def test_atomic_order_conflict_retry_and_validation(workflow):
    w = workflow
    path = f"{w.base}/stage/order"
    start = [stage["id"] for stage in w.stages]
    wanted = [start[0], start[3], start[1], start[2], start[4]]
    body = {"expected_stage_ids": start, "stage_ids": wanted}
    result = ok(await w.client.put(path, headers=w.manager, json=body))
    assert [stage["id"] for stage in result["stages"]] == wanted
    assert [stage["position"] for stage in result["stages"]] == list(range(5))
    assert ok(await w.client.put(path, headers=w.manager, json=body)) == result
    stale = {"expected_stage_ids": start, "stage_ids": start}
    assert (await w.client.put(path, headers=w.manager, json=stale)).status_code == 409
    foreign_id = ok(await w.client.get(f"/api/teams/{w.ids.other_team}/stage",
                                       headers=w.admin))["stages"][0]["id"]
    for invalid in (
        [start[0], start[1], start[1], start[3], start[4]],
        start[:-1],
        [start[0], start[1], foreign_id, start[3], start[4]],
        [start[1], start[0], start[2], start[3], start[4]],
        [start[0], start[1], start[2], start[4], start[3]],
    ):
        response = await w.client.put(path, headers=w.admin,
                                      json={"expected_stage_ids": wanted, "stage_ids": invalid})
        assert response.status_code in (409, 422)
        assert ok(await w.client.get(f"{w.base}/stage", headers=w.admin)) == result
    assert (await w.client.put(path, headers=w.employee, json=body)).status_code == 403


async def test_concurrent_reorder_and_delete(workflow):
    w = workflow
    start = [stage["id"] for stage in w.stages]
    a = [start[0], start[2], start[1], start[3], start[4]]
    b = [start[0], start[3], start[2], start[1], start[4]]
    responses = await asyncio.gather(*[
        w.client.put(f"{w.base}/stage/order", headers=w.manager,
                     json={"expected_stage_ids": start, "stage_ids": desired})
        for desired in (a, b)
    ])
    assert sorted(response.status_code for response in responses) == [200, 409]
    # A delete leaves continuous active positions, then a stale reorder fails.
    deleted = await w.client.delete(f"{w.base}/stage/delete-stage/{start[2]}", headers=w.manager)
    assert deleted.status_code == 200, deleted.text
    current = ok(await w.client.get(f"{w.base}/stage", headers=w.admin))
    assert [stage["position"] for stage in current["stages"]] == list(range(4))


async def test_db_failure_rolls_back_order_and_delete(workflow, database):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    w = workflow
    _, engine = database
    current = ok(await w.client.get(f"{w.base}/stage", headers=w.admin))
    ids = [stage["id"] for stage in current["stages"]]
    async with engine.begin() as conn:
        await conn.execute(text("""
            CREATE FUNCTION reject_position_change() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                IF NEW.position < OLD.position THEN
                    RAISE EXCEPTION 'injected position update failure';
                END IF;
                RETURN NEW;
            END $$;
        """))
        await conn.execute(text("""
            CREATE TRIGGER reject_position_change BEFORE UPDATE ON team_task_stages
            FOR EACH ROW EXECUTE FUNCTION reject_position_change();
        """))
    # SQL error comes from the DB, not a business exception. No partial state.
    with pytest.raises(DBAPIError):
        await w.client.put(f"{w.base}/stage/order", headers=w.admin,
                           json={"expected_stage_ids": ids,
                                 "stage_ids": [ids[0], ids[2], ids[1], ids[3], ids[4]]})
    assert ok(await w.client.get(f"{w.base}/stage", headers=w.admin)) == current
    with pytest.raises(DBAPIError):
        await w.client.delete(f"{w.base}/stage/delete-stage/{ids[1]}", headers=w.admin)
    assert ok(await w.client.get(f"{w.base}/stage", headers=w.admin)) == current
    transitions = ok(await w.client.get(f"{w.base}/stage/transitions", headers=w.admin))
    assert any(edge["from_stage_id"] == ids[1] for edge in transitions["transitions"])

