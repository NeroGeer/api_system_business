from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from src.repositories.task_repository import TaskRepository


async def test_save_commits_after_reload():
    session = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    task = SimpleNamespace(id=1, team_id=2)
    repo = TaskRepository(session)
    repo.get_task_id = AsyncMock(return_value=task)
    assert await repo.update(task) is task
    session.flush.assert_awaited_once()
    session.commit.assert_awaited_once()


async def test_stage_event_and_task_share_commit():
    session = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    task = SimpleNamespace(id=1, team_id=2)
    repo = TaskRepository(session)
    repo.get_task_id = AsyncMock(return_value=task)
    event = {'from_stage_id': 1, 'to_stage_id': 2}
    await repo.save_stage_change(task, event)
    assert session.add.call_args.args[0].payload == event
    session.commit.assert_awaited_once()
