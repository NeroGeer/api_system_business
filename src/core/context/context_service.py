from typing import Iterable

from src.exceptions import exceptions as c_exp
from src.logger.logger import logger
from src.scheme.schemas_team import TeamRole, TeamPermissionRead
from src.core.security.rbac import BOARD_PERMISSIONS, admin_key, has_permission, has_role
from src.repositories.activity_repository import ActivityRepository
from src.scheme.schemas_user import UserRole


class ContextService:
    def __init__(self, repo, context=None):
        self.repo = repo
        self.ctx = context

    async def get_team(self, team_id: int):
        """
        Author: NeroGeer
        GitHub: https://github.com/NeroGeer
        License: MIT

        Returns:
            Team: Team info
        """
        result = await self.repo.get_team(team_id=team_id)
        if not result:
            logger.warning(f"Team no found with ID: {team_id}")
            raise c_exp.TeamNotFoundError()
        return result

    async def has_team_role(
            self, user_id: int, team_id: int, roles: Iterable[TeamRole]
    ):
        """
        Checks whether a user has one of the required roles in a specific team.

        Returns:
            The matching role or None if the role is not permitted.
        """

        required_roles = set(roles)
        logger.debug(
            f"Checking team role: user_id={user_id}, team_id={team_id}, "
            f"required_roles={[r.name for r in required_roles]}"
        )
        role = await self.repo.get_team_role(user_id=user_id, team_id=team_id)
        if role is None:
            logger.warning(f"No team role found: user_id={user_id}, team_id={team_id}")
            raise c_exp.TeamRoleNotFoundError()

        team_role = TeamRole(role)

        return team_role if team_role in required_roles else None

    async def check_executor(self, task_id: int, team_id: int, user_id: int) -> bool:
        return bool(
            await self.repo.check_executor(user_id=user_id, team_id=team_id, task_id=task_id)
        )

    async def _policy(self, role, user_id, team_id):
        rows = await self.repo.rules(team_id, role, user_id)
        defaults = dict.fromkeys(BOARD_PERMISSIONS, True)
        role_rules = {r.name: r.enabled for r in rows if r.user_id is None}
        personal = {r.name: r.enabled for r in rows if r.user_id is not None}
        return TeamPermissionRead(
            team_id=team_id, role=role, user_id=user_id,
            overrides=role_rules if user_id is None else personal,
            effective=defaults | role_rules | personal,
        )

    async def current(self):
        user = self.ctx.current_user
        team_id = self.ctx.scope.team_id
        if has_role(user, {UserRole.admin}):
            return {key: has_permission(user, admin_key(key)) for key in BOARD_PERMISSIONS}
        role = await self.repo.member_role(team_id, user.id)
        if role is None:
            raise c_exp.PermissionDeniedError()
        return (await self._policy(role=role, team_id=team_id, user_id=user.id)).effective

    async def require(self, key):
        if not (await self.current()).get(key, False):
            raise c_exp.PermissionDeniedError()

    async def manage(self, *, role=None, user_id=None, data=None):

        team_id = self.ctx.scope.team_id
        access = await self.ctx.require_admin_or_team_role_or_executor()
        if user_id is not None:
            role = await self.repo.member_role(team_id, user_id, lock=data is not None)
            if role is None:
                raise c_exp.TeamMemberNotFoundError()
        if role == TeamRole.manager and not access.is_admin:
            raise c_exp.PermissionDeniedError()
        if data is None:
            return await self._policy(role=role, team_id=team_id, user_id=user_id)

        changes = data.model_dump(by_alias=True, exclude_unset=True)
        await self.repo.save(team_id, role, user_id, changes)
        result = await self._policy(role=role, team_id=team_id, user_id=user_id)
        ActivityRepository(self.ctx.session).record(
            self.ctx.current_user.id, team_id, "team.permissions_changed",
            target_role=role.value, target_user_id=user_id, changes=changes,
        )
        await self.ctx.session.commit()
        return result
