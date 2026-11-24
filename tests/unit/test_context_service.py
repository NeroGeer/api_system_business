from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.exceptions.exceptions import TeamNotFoundError, TeamRoleNotFoundError
from src.scheme.schemas_team import TeamRole
from src.core.context.context_service import ContextService


@pytest.mark.asyncio
async def test_get_team_returns_existing_team():
    team = SimpleNamespace(id=3)
    repo = SimpleNamespace(get_team=AsyncMock(return_value=team))
    service = ContextService(repo)
    assert await service.get_team(3) is team
    repo.get_team.assert_awaited_once_with(team_id=3)


@pytest.mark.asyncio
async def test_get_team_raises_when_missing():
    repo = SimpleNamespace(get_team=AsyncMock(return_value=None))
    service = ContextService(repo)
    with pytest.raises(TeamNotFoundError):
        await service.get_team(404)


@pytest.mark.asyncio
async def test_has_team_role_matches_requested_role():
    repo = SimpleNamespace(get_team_role=AsyncMock(return_value="manager"))
    service = ContextService(repo)
    assert await service.has_team_role(5, 3, {TeamRole.manager}) is True


@pytest.mark.asyncio
async def test_has_team_role_returns_false_for_other_role():
    repo = SimpleNamespace(get_team_role=AsyncMock(return_value="employee"))
    service = ContextService(repo)
    assert await service.has_team_role(5, 3, {TeamRole.manager}) is False


@pytest.mark.asyncio
async def test_has_team_role_raises_when_user_is_not_member():
    repo = SimpleNamespace(get_team_role=AsyncMock(return_value=None))
    service = ContextService(repo)
    with pytest.raises(TeamRoleNotFoundError):
        await service.has_team_role(5, 3, {TeamRole.manager})


@pytest.mark.asyncio
async def test_check_executor_normalizes_result_to_bool():
    repo = SimpleNamespace(check_executor=AsyncMock(return_value=1))
    service = ContextService(repo)
    assert await service.check_executor(task_id=8, team_id=3, user_id=5) is True


@pytest.mark.asyncio
async def test_has_team_role_supports_generator_iterables():
    repo = SimpleNamespace(get_team_role=AsyncMock(return_value="manager"))
    service = ContextService(repo)
    roles = (role for role in [TeamRole.manager])
    assert await service.has_team_role(5, 3, roles) is True
