
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fakeredis.aioredis import FakeRedis
from redis.exceptions import ConnectionError

from src.database.database import RedisStageService


TEAM_ID = 7
TASK_ID = 10
USER_ID = 3

TRANSITIONS = [
    {
        "from_stage_id": 1,
        "to_stage_id": 2,
    },
]

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def redis():
    async with FakeRedis(decode_responses=True) as client:
        yield client


@pytest.fixture
def service(redis):
    return RedisStageService(redis)


@pytest.fixture
def stages():
    from_stage = SimpleNamespace(
        id=1,
        name="OPEN",
        stage_type="OPEN",
        position=0,
    )

    to_stage = SimpleNamespace(
        id=2,
        name="END",
        stage_type="END",
        position=1,
    )

    return from_stage, to_stage


# ============================================================
# Team transitions cache
# ============================================================


async def test_get_team_transitions_loads_once_and_uses_cache(
    service,
):
    loader = AsyncMock(return_value=TRANSITIONS)

    first = await service.get_team_transitions(
        TEAM_ID,
        loader,
    )

    second = await service.get_team_transitions(
        TEAM_ID,
        loader,
    )

    assert first == second == TRANSITIONS

    loader.assert_awaited_once()


async def test_empty_transitions_are_cached(service):
    loader = AsyncMock(return_value=[])

    first = await service.get_team_transitions(
        TEAM_ID,
        loader,
    )

    second = await service.get_team_transitions(
        TEAM_ID,
        loader,
    )

    assert first == second == []

    loader.assert_awaited_once()


async def test_invalidate_team_transitions_forces_reload(
    redis,
    service,
):
    key = service._team_transitions_key(TEAM_ID)

    updated_transitions = [
        {
            "from_stage_id": 2,
            "to_stage_id": 3,
        },
    ]

    loader = AsyncMock(
        side_effect=[
            TRANSITIONS,
            updated_transitions,
        ],
    )

    first = await service.get_team_transitions(
        TEAM_ID,
        loader,
    )

    assert first == TRANSITIONS
    assert await redis.get(key) is not None

    await service.invalidate_team_transitions(TEAM_ID)

    assert await redis.get(key) is None

    second = await service.get_team_transitions(
        TEAM_ID,
        loader,
    )

    assert second == updated_transitions
    assert loader.await_count == 2

    cached = await redis.get(key)

    assert json.loads(cached) == updated_transitions


async def test_invalidate_team_stage_cache(redis, service):
    key = service._team_transitions_key(TEAM_ID)

    await redis.set(key, json.dumps(TRANSITIONS))

    await service.invalidate_team_stage_cache(TEAM_ID)

    assert await redis.get(key) is None


async def test_corrupt_cache_is_reloaded(redis, service):
    key = service._team_transitions_key(TEAM_ID)

    await redis.set(key, "invalid json")

    loader = AsyncMock(return_value=TRANSITIONS)

    result = await service.get_team_transitions(
        TEAM_ID,
        loader,
    )

    assert result == TRANSITIONS

    loader.assert_awaited_once()

    cached = await redis.get(key)

    assert json.loads(cached) == TRANSITIONS


async def test_transitions_cache_has_ttl(redis, service):
    loader = AsyncMock(return_value=TRANSITIONS)

    await service.get_team_transitions(
        TEAM_ID,
        loader,
    )

    key = service._team_transitions_key(TEAM_ID)
    ttl = await redis.ttl(key)

    assert 0 < ttl <= service.CACHE_TTL


async def test_team_transitions_are_isolated(service):
    first_loader = AsyncMock(return_value=TRANSITIONS)

    second_transitions = [
        {
            "from_stage_id": 3,
            "to_stage_id": 4,
        },
    ]

    second_loader = AsyncMock(
        return_value=second_transitions,
    )

    first = await service.get_team_transitions(
        TEAM_ID,
        first_loader,
    )

    second = await service.get_team_transitions(
        TEAM_ID + 1,
        second_loader,
    )

    assert first == TRANSITIONS
    assert second == second_transitions

    first_loader.assert_awaited_once()
    second_loader.assert_awaited_once()


# ============================================================
# Redis failure handling
# ============================================================


async def test_redis_outage_does_not_prevent_database_read():
    redis = AsyncMock()

    redis.get.side_effect = ConnectionError("offline")
    redis.set.side_effect = ConnectionError("offline")

    loader = AsyncMock(return_value=TRANSITIONS)

    service = RedisStageService(redis)

    result = await service.get_team_transitions(
        TEAM_ID,
        loader,
    )

    assert result == TRANSITIONS

    loader.assert_awaited_once()
    redis.get.assert_awaited_once()
    redis.set.assert_awaited_once()


async def test_redis_write_failure_returns_loaded_data():
    redis = AsyncMock()

    redis.get.return_value = None
    redis.set.side_effect = ConnectionError("offline")

    loader = AsyncMock(return_value=TRANSITIONS)

    service = RedisStageService(redis)

    result = await service.get_team_transitions(
        TEAM_ID,
        loader,
    )

    assert result == TRANSITIONS

    loader.assert_awaited_once()
    redis.set.assert_awaited_once()


async def test_redis_invalidation_failure_is_handled():
    redis = AsyncMock()

    redis.delete.side_effect = ConnectionError("offline")

    service = RedisStageService(redis)

    await service.invalidate_team_transitions(TEAM_ID)

    redis.delete.assert_awaited_once_with(
        service._team_transitions_key(TEAM_ID),
    )


async def test_loader_error_is_not_suppressed(redis, service):
    loader = AsyncMock(
        side_effect=RuntimeError("Database unavailable"),
    )

    with pytest.raises(
        RuntimeError,
        match="Database unavailable",
    ):
        await service.get_team_transitions(
            TEAM_ID,
            loader,
        )

    key = service._team_transitions_key(TEAM_ID)

    assert await redis.get(key) is None


# ============================================================
# Task and team stage-change history
# ============================================================


async def test_empty_transaction_history(service):
    assert await service.get_task_transactions(TASK_ID) == []
    assert await service.get_team_transactions(TEAM_ID) == []


async def test_add_transaction(service, stages):
    from_stage, to_stage = stages

    event = await service.add_transaction(
        task_id=TASK_ID,
        team_id=TEAM_ID,
        from_stage=from_stage,
        to_stage=to_stage,
        user_id=USER_ID,
    )

    task_history = await service.get_task_transactions(
        TASK_ID,
    )

    team_history = await service.get_team_transactions(
        TEAM_ID,
    )

    assert task_history == [event]
    assert team_history == [event]

    assert event["task_id"] == TASK_ID
    assert event["team_id"] == TEAM_ID
    assert event["user_id"] == USER_ID

    assert event["from_stage_id"] == from_stage.id
    assert event["to_stage_id"] == to_stage.id

    assert event["from_stage"] == {
        "id": 1,
        "name": "OPEN",
        "type": "OPEN",
        "position": 0,
    }

    assert event["to_stage"] == {
        "id": 2,
        "name": "END",
        "type": "END",
        "position": 1,
    }

    assert event["changed_at"]


async def test_transaction_history_has_no_ttl(
    redis,
    service,
    stages,
):
    from_stage, to_stage = stages

    await service.add_transaction(
        task_id=TASK_ID,
        team_id=TEAM_ID,
        from_stage=from_stage,
        to_stage=to_stage,
        user_id=USER_ID,
    )

    task_key = service._task_history_key(TASK_ID)
    team_key = service._team_history_key(TEAM_ID)

    assert await redis.ttl(task_key) == -1
    assert await redis.ttl(team_key) == -1


async def test_stage_snapshot_preserves_original_data(
    service,
    stages,
):
    from_stage, to_stage = stages

    await service.add_transaction(
        task_id=TASK_ID,
        team_id=TEAM_ID,
        from_stage=from_stage,
        to_stage=to_stage,
        user_id=USER_ID,
    )

    from_stage.name = "Renamed OPEN"
    to_stage.name = "Renamed END"

    history = await service.get_task_transactions(TASK_ID)

    assert history[0]["from_stage"]["name"] == "OPEN"
    assert history[0]["to_stage"]["name"] == "END"


async def test_team_history_contains_multiple_tasks(
    service,
    stages,
):
    from_stage, to_stage = stages

    task_ids = [10, 11, 12]

    for task_id in task_ids:
        await service.add_transaction(
            task_id=task_id,
            team_id=TEAM_ID,
            from_stage=from_stage,
            to_stage=to_stage,
            user_id=USER_ID,
        )

    team_history = await service.get_team_transactions(
        TEAM_ID,
    )

    assert len(team_history) == len(task_ids)

    assert [
        event["task_id"]
        for event in team_history
    ] == task_ids

    for task_id in task_ids:
        task_history = await service.get_task_transactions(
            task_id,
        )

        assert len(task_history) == 1
        assert task_history[0]["task_id"] == task_id


async def test_team_histories_are_isolated(service, stages):
    from_stage, to_stage = stages

    for team_id, task_id in [(7, 10), (8, 11)]:
        await service.add_transaction(
            task_id=task_id,
            team_id=team_id,
            from_stage=from_stage,
            to_stage=to_stage,
            user_id=USER_ID,
        )

    first = await service.get_team_transactions(7)
    second = await service.get_team_transactions(8)

    assert len(first) == len(second) == 1

    assert first[0]["team_id"] == 7
    assert second[0]["team_id"] == 8

    assert first[0]["task_id"] == 10
    assert second[0]["task_id"] == 11


async def test_concurrent_transactions(service, stages):
    from_stage, to_stage = stages

    events_count = 100

    await asyncio.gather(
        *(
            service.add_transaction(
                task_id=TASK_ID,
                team_id=TEAM_ID,
                from_stage=from_stage,
                to_stage=to_stage,
                user_id=user_id,
            )
            for user_id in range(1, events_count + 1)
        )
    )

    task_history = await service.get_task_transactions(
        TASK_ID,
        limit=events_count,
    )

    team_history = await service.get_team_transactions(
        TEAM_ID,
        limit=events_count,
    )

    assert len(task_history) == events_count
    assert len(team_history) == events_count

    assert task_history == team_history

    assert {
        event["user_id"]
        for event in task_history
    } == set(range(1, events_count + 1))


async def test_history_pagination(service, stages):
    from_stage, to_stage = stages

    for user_id in range(1, 11):
        await service.add_transaction(
            task_id=TASK_ID,
            team_id=TEAM_ID,
            from_stage=from_stage,
            to_stage=to_stage,
            user_id=user_id,
        )

    first_page = await service.get_task_transactions(
        TASK_ID,
        offset=0,
        limit=5,
    )

    second_page = await service.get_task_transactions(
        TASK_ID,
        offset=5,
        limit=5,
    )

    assert len(first_page) == 5
    assert len(second_page) == 5

    assert [
        event["user_id"]
        for event in first_page
    ] == [1, 2, 3, 4, 5]

    assert [
        event["user_id"]
        for event in second_page
    ] == [6, 7, 8, 9, 10]


@pytest.mark.parametrize(
    ("offset", "limit"),
    [
        (-1, 10),
        (0, 0),
        (0, -1),
    ],
)
async def test_invalid_history_pagination(
    service,
    offset,
    limit,
):
    with pytest.raises(ValueError):
        await service.get_task_transactions(
            TASK_ID,
            offset=offset,
            limit=limit,
        )


async def test_history_survives_cache_invalidation(
    service,
    stages,
):
    from_stage, to_stage = stages

    event = await service.add_transaction(
        task_id=TASK_ID,
        team_id=TEAM_ID,
        from_stage=from_stage,
        to_stage=to_stage,
        user_id=USER_ID,
    )

    await service.invalidate_team_stage_cache(TEAM_ID)

    assert await service.get_task_transactions(
        TASK_ID,
    ) == [event]

    assert await service.get_team_transactions(
        TEAM_ID,
    ) == [event]


async def test_history_read_failure_is_not_suppressed():
    redis = AsyncMock()

    redis.lrange.side_effect = ConnectionError("offline")

    service = RedisStageService(redis)

    with pytest.raises(ConnectionError):
        await service.get_task_transactions(TASK_ID)
