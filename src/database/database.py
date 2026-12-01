import json
from enum import Enum
from collections.abc import Awaitable, Callable
from typing import Annotated, Type, Any
from datetime import date, datetime, UTC

from fastapi import Depends
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.database.config import settings
from src.exceptions import exceptions as c_exp
from src.logger.logger import logger

DATABASE_URL: str = str(settings.db.url)

engine = create_async_engine(
    DATABASE_URL,
    echo=settings.db.echo,
    pool_size=settings.db.pool_size,
    max_overflow=settings.db.max_overflow,
)
logger.info("Async database engine initialized")

async_session = async_sessionmaker(engine, expire_on_commit=False)
logger.debug("Async session maker initialized")


async def get_session() -> AsyncSession:
    """
    FastAPI dependency that provides an asynchronous SQLAlchemy session.

    Yields:
        AsyncSession: Active database session.

    Notes:
        - Session is automatically closed after request ends.
        - Safe for use in FastAPI dependency injection system.
    """
    async with async_session() as session:
        logger.debug("New database session opened")
        try:
            yield session
        finally:
            if session.in_transaction():
                await session.rollback()
            logger.debug("Database session closed")


SessionDep: Type[AsyncSession] = Annotated[AsyncSession, Depends(get_session)]

redis_client = Redis(
    host=settings.redis.url,
    port=settings.redis.port,
    decode_responses=True,
    socket_connect_timeout=2,
    socket_timeout=2,
)


async def get_redis_client() -> Redis:
    """
    FastAPI dependency that provides a Redis client instance.

    Returns:
        Redis: Shared async Redis client.

    Notes:
        - Uses a single global Redis connection.
        - Suitable for high-performance caching and pub/sub usage.
    """
    yield redis_client


RedisDep: Type[Redis] = Annotated[Redis, Depends(get_redis_client)]


class RedisKeys(str, Enum):
    """
    Redis key templates used across the application.

    Attributes:
        TASK_COMMENTS:
            Key pattern for storing comments of a specific task.
            Requires `task_id` parameter.

    Example:
        RedisKeys.TASK_COMMENTS.format(task_id=123)
        -> "task:123:comments"
    """

    TASK_COMMENTS = "task:{task_id}:comments"
    TASK_STAGE = "task:{task_id}:stage"
    STAGE_TRANSACTION = "task:{task_id}:stage:transactions"
    TEAM_STAGE_HISTORY = "team:{team_id}:stage:history"
    TEAM_STAGE_TRANSITIONS = "team:{team_id}:stage:transitions"

    def format(self, **kwargs):
        """
        Formats Redis key with dynamic parameters.

        Args:
            **kwargs: Values to replace placeholders in key template.

        Returns:
            str: Fully formatted Redis key.
        """
        return self.value.format(**kwargs)


class RedisStageService:
    """Manage stage transition cache and stage-change history."""

    CACHE_TTL = 3600

    def __init__(self, redis: Redis):
        self.redis = redis

    @staticmethod
    def _json_default(value: Any) -> Any:
        if isinstance(value, (datetime, date)):
            return value.isoformat()

        if isinstance(value, Enum):
            return value.value

        raise TypeError(
            f"Object of type {type(value).__name__} "
            "is not JSON serializable"
        )

    @classmethod
    def _serialize(cls, data: Any) -> str:
        return json.dumps(
            data,
            ensure_ascii=False,
            default=cls._json_default,
        )

    @staticmethod
    def _task_history_key(task_id: int) -> str:
        return RedisKeys.STAGE_TRANSACTION.format(
            task_id=task_id,
        )

    @staticmethod
    def _team_history_key(team_id: int) -> str:
        return RedisKeys.TEAM_STAGE_HISTORY.format(
            team_id=team_id,
        )

    @staticmethod
    def _team_transitions_key(team_id: int) -> str:
        return RedisKeys.TEAM_STAGE_TRANSITIONS.format(
            team_id=team_id,
        )

    async def _get_or_set(
        self,
        key: str,
        loader: Callable[[], Awaitable[Any]],
    ) -> Any:
        try:
            cached = await self.redis.get(key)
        except c_exp.InvalidReedRedisKeyError as exc:
            logger.warning(f"Redis read failed for key {key}: {exc}")
            cached = None

        if cached is not None:
            try:
                decoded = json.loads(cached)
                if isinstance(decoded, list):
                    return decoded
            except (ValueError, TypeError) as exc:
                logger.warning(f"Invalid Redis JSON for key {key}: {exc}")

        data = await loader()

        try:
            await self.redis.set(
                key,
                json.dumps(
                    data,
                    ensure_ascii=False,
                    default=self._json_default,
                ),
                ex=self.CACHE_TTL,
            )
        except c_exp.InvalidWriteRedisKeyError as exc:
            logger.warning(f"Redis write failed for key {key}")

        return data

    async def _invalidate(self, key: str) -> None:
        """Remove a cached value."""

        try:
            await self.redis.delete(key)

        except RedisError:
            logger.warning(
                "Redis cache invalidation failed: key=%s",
                key,
                exc_info=True,
            )

    @staticmethod
    def _stage_snapshot(stage: Any) -> dict[str, Any]:
        """Create a JSON-safe snapshot of a stage."""

        stage_type = stage.stage_type

        if isinstance(stage_type, Enum):
            stage_type = stage_type.value

        return {
            "id": stage.id,
            "name": stage.name,
            "type": stage_type,
            "position": stage.position,
        }

    async def get_team_transitions(
        self,
        team_id: int,
        loader: Callable[[], Awaitable[list]],
    ) -> list:

        return await self._get_or_set(
            key=self._team_transitions_key(team_id),
            loader=loader,
        )

    async def invalidate_team_transitions(
        self,
        team_id: int,
    ) -> None:
        """Invalidate allowed stage transitions."""

        await self._invalidate(
            self._team_transitions_key(team_id)
        )

    async def invalidate_team_stage_cache(
        self,
        team_id: int,
    ) -> None:
        """Invalidate the team's stage configuration cache."""

        await self.invalidate_team_transitions(team_id)

    async def _get_history(
        self,
        key: str,
        offset: int = 0,
        limit: int = 100,
    ) -> list[dict]:
        """Return a page of stage-change events."""

        if offset < 0 or limit < 1:
            raise ValueError("Invalid history pagination")

        records = await self.redis.lrange(
            key,
            offset,
            offset + limit - 1,
        )

        return [
            json.loads(record)
            for record in records
        ]

    async def get_task_transactions(
        self,
        task_id: int,
        offset: int = 0,
        limit: int = 100,
    ) -> list[dict]:
        """Return the task's stage-change history."""

        return await self._get_history(
            key=self._task_history_key(task_id),
            offset=offset,
            limit=limit,
        )

    async def get_team_transactions(
        self,
        team_id: int,
        offset: int = 0,
        limit: int = 100,
    ) -> list[dict]:
        """Return stage-change history for the entire team."""

        return await self._get_history(
            key=self._team_history_key(team_id),
            offset=offset,
            limit=limit,
        )

    async def add_transaction(
        self,
        task_id: int,
        team_id: int,
        from_stage: Any,
        to_stage: Any,
        user_id: int,
    ) -> dict[str, Any]:
        """Append an event to task and team history."""

        event = {
            "task_id": task_id,
            "team_id": team_id,
            "from_stage_id": from_stage.id,
            "to_stage_id": to_stage.id,
            "from_stage": self._stage_snapshot(from_stage),
            "to_stage": self._stage_snapshot(to_stage),
            "user_id": user_id,
            "changed_at": datetime.now(UTC).isoformat(),
        }

        payload = self._serialize(event)

        async with self.redis.pipeline(
            transaction=True,
        ) as pipeline:
            await pipeline.rpush(
                self._task_history_key(task_id),
                payload,
            )

            await pipeline.rpush(
                self._team_history_key(team_id),
                payload,
            )

            await pipeline.execute()

        return event
