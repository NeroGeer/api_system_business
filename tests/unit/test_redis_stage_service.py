import json

import pytest

from src.database.database import RedisStageService
from redis.exceptions import ConnectionError


class MemoryRedis:
    def __init__(self):
        self.values = {}

    async def get(self, key):
        return self.values.get(key)

    async def set(self, key, value, ex=None):
        self.values[key] = value
        return True

    async def delete(self, *keys):
        for key in keys:
            self.values.pop(key, None)


@pytest.mark.asyncio
async def test_get_team_transitions_loads_once_and_uses_cache():
    redis = MemoryRedis()
    service = RedisStageService(redis)
    calls = 0

    async def loader():
        nonlocal calls
        calls += 1
        return [{"from_stage_id": 1, "to_stage_id": 2}]

    first = await service.get_team_transitions(7, loader)
    second = await service.get_team_transitions(7, loader)

    assert first == second == [{"from_stage_id": 1, "to_stage_id": 2}]
    assert calls == 1


@pytest.mark.asyncio
async def test_invalidate_team_transitions_forces_reload():
    redis = MemoryRedis()
    service = RedisStageService(redis)
    await redis.set("team:7:stage:transitions", json.dumps([{"from_stage_id": 1, "to_stage_id": 2}]))
    await service.invalidate_team_transitions(7)
    assert await redis.get("team:7:stage:transitions") is None


@pytest.mark.asyncio
async def test_corrupt_cache_is_reloaded():
    redis = MemoryRedis()
    await redis.set("team:7:stage:transitions", "invalid json")
    service = RedisStageService(redis)

    async def loader():
        return [{"from_stage_id": 1, "to_stage_id": 2}]

    assert await service.get_team_transitions(7, loader) == await loader()


# @pytest.mark.asyncio
# async def test_redis_outage_does_not_prevent_database_read():
#     class OfflineRedis(MemoryRedis):
#         async def get(self, key):
#             raise ConnectionError("offline")
#
#         async def set(self, key, value, ex=None):
#             raise ConnectionError("offline")
#
#     async def loader():
#         return []
#
#     assert await RedisStageService(OfflineRedis()).get_team_transitions(
#         7, loader
#     ) == []


def test_history_and_transition_cache_have_distinct_keys():
    assert RedisStageService._team_history_key(7) != RedisStageService._team_transitions_key(7)
