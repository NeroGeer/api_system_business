from src.database.team_config import DEFAULT_FLAGS, WORKFLOW_NOTES
from src.exceptions import exceptions as c_exp
from src.logger.logger import logger
from src.models.model_team import Team, TeamConfig, TeamMember
from src.repositories.activity_repository import ActivityRepository
from src.scheme.schemas_admin import AdminTeamCrateSchema
from src.scheme.schemas_team import (
    AddTeamMemberSchema,
    TeamConfigRead,
    TeamConfigUpdate,
    TeamRole,
    UpdateTeamMemberRoleSchema,
)
from src.core.security.idempotency_service import claim


class TeamService:
    def __init__(self, repo, context=None):
        self.repo = repo
        self.ctx = context

    async def resolve_config(self, team_id: int, *, lock=False) -> TeamConfigRead:
        server = DEFAULT_FLAGS.copy()
        local = {}
        for scope, name, enabled in await self.repo.read_flags(team_id, lock=lock):
            target = server if scope is None else local
            target[name] = enabled
        flags = sorted(name for name, enabled in server.items() if enabled and local.get(name, True))
        return TeamConfigRead(team_id=team_id, flags=flags, comments_enabled=WORKFLOW_NOTES in flags)

    async def get_team_code(self):
        invite_code = self.ctx.filters.invite_code

        team = await self.repo.get_team_by_invite_code(invite_code)

        if not team:
            raise c_exp.TeamNotFoundError()

        return team

    async def get_team(self):
        """
        Author: NeroGeer
        GitHub: https://github.com/NeroGeer
        License: MIT

        Returns:
            Team: Team info
        """

        return await self.get_members_team()

    async def get_members_team(self, role=None):
        """
        Author: NeroGeer
        GitHub: https://github.com/NeroGeer
        License: MIT

        Returns:
            Team: Team info
        """

        await self.ctx.require_admin_or_team_role_or_executor(team_role={TeamRole.manager, TeamRole.employee})
        team_id = self.ctx.scope.team_id
        team = await self.repo.team_info(team_id)
        if not team:
            raise c_exp.TeamNotFoundError()
        page = self.ctx.pagination
        members = await self.repo.member_page(
            team_id=team_id, limit=page.limit, offset=page.offset, search=page.search, role=role
        )
        return {"id": team.id, "name": team.name, "members": members}

    async def create_team(self, data: AdminTeamCrateSchema) -> Team:
        """
        Creates a new team in the system.
        Returns:
            Team: Created team instance.

        Raises:
            IntegrityError: If team name or invite code violates uniqueness constraints.
        """
        logger.info(f"Creating new team: {data.name}")
        key = self.ctx.idmp_key
        receipt = None
        if key:
            receipt = await claim(
                self.ctx.session, key, ("team", self.ctx.current_user.id), data.model_dump()
            )
            if receipt.resource_id:
                team = await self.repo.get(receipt.resource_id)
                if not team:
                    raise c_exp.TeamNotFoundError()
                return team
        result = await self.repo.create(Team(**data.model_dump()), receipt=receipt)
        if result is None:
            raise c_exp.TeamCreateError()
        return result

    async def _membership(self, member, operation):
        receipt = await claim(
            self.ctx.session,
            self.ctx.idmp_key,
            (operation, self.ctx.current_user.id, member.team_id),
            [member.user_id, member.role.value],
        )
        if receipt and receipt.resource_id:
            previous = await self.repo.member_by_id(receipt.resource_id)
            if not previous or previous.team_id != member.team_id or previous.user_id != member.user_id:
                raise c_exp.TeamMemberNotFoundError()
            return previous
        if await self.repo.get_member(user_id=member.user_id, team_id=member.team_id):
            raise c_exp.TeamMemberAlreadyExistsError()
        return await self.repo.add_member(member=member, receipt=receipt)

    async def join_team(self, team: Team):
        user = self.ctx.current_user

        member = TeamMember(user_id=user.id, team_id=team.id, role=TeamRole.employee)

        return await self._membership(member, "join",)

    async def add_members_team(self, data: AddTeamMemberSchema):
        """
        Adds a user to a team.

        Rules:
            - user must not already be in team
            - only admin can assign roles other than employee
            - default role is employee for non-admins
        """
        team_id = self.ctx.scope.team_id

        permission = await self.ctx.require_admin_or_team_role_or_executor()
        if not permission.is_admin and data.role != TeamRole.employee:
            raise c_exp.PermissionDeniedError()

        logger.debug(f"Adding member: team_id={team_id}, user_id={data.user_id}")

        member = TeamMember(user_id=data.user_id, team_id=team_id, role=data.role)

        return await self._membership(member, "member")

    async def update_member_role(self, data: UpdateTeamMemberRoleSchema):
        """
        Updates a team member role.

        Returns:
            TeamMember: Updated member entity

        Raises:
            HTTPException: If member is not found
        """

        team_id = self.ctx.scope.team_id
        user_id = self.ctx.scope.user_id

        logger.debug(
            f"Updating team member role: team_id={team_id}, user_id={user_id}, new_role={data.role}"
        )

        self.ctx.require_admin()
        await self.repo.lock_team(team_id)
        member = await self.repo.get_member(team_id=team_id, user_id=user_id, lock=True)

        if member is None:
            logger.warning(
                f"Team member not found for role update: team_id={team_id}, user_id={user_id}"
            )
            raise c_exp.TeamMemberNotFoundError()

        ActivityRepository(self.ctx.session).record(
            self.ctx.current_user.id,
            team_id,
            "member.role",
            recipient_id=user_id,
            previous=member.role.value,
            current=data.role.value,
        )
        if member.role != data.role:
            await self.repo.clear_member_permissions(team_id, user_id)
        member.role = data.role
        await self.repo.update_role(member)
        return member

    async def delete_team_member(self):
        """
        Remove a member from the team.

        Rules:
            - user cannot remove themselves
            - member must exist in team

        Returns:
            dict: operation result implicitly via HTTP response
        """
        team_id = self.ctx.scope.team_id
        user_id = self.ctx.scope.user_id
        current_user_id = self.ctx.current_user.id

        if current_user_id == user_id:
            logger.warning(f"Self-removal attempt blocked: user_id={user_id}, team_id={team_id}")
            raise c_exp.SelfRemovalError()

        await self.ctx.require_admin_or_team_role_or_executor()

        await self.repo.lock_team(team_id=team_id)

        member = await self.repo.get_member(
            team_id=team_id,
            user_id=user_id, lock=True,
        )

        if member is None:
            raise c_exp.TeamMemberNotFoundError()

        if await self.repo.has_member_tasks(
            team_id=team_id,
            user_id=user_id,
        ):
            logger.warning(
                f"Member removal blocked due to related tasks: team_id={team_id}, user_id={user_id}"
            )
            raise c_exp.TaskStatusError("Member has assigned or closed tasks")

        await self.repo.delete_member(member=member)

        logger.info(f"Team member deleted: team_id={team_id}, user_id={user_id}")

    async def get_config(self) -> TeamConfigRead:
        await self.ctx.require_admin_or_team_role_or_executor(
            team_role={TeamRole.manager, TeamRole.employee}
        )
        team_id = self.ctx.scope.team_id
        return await self.resolve_config(team_id=team_id)

    async def update_config(self, data: TeamConfigUpdate) -> TeamConfigRead:
        permission = await self.ctx.require_admin_or_team_role_or_executor()
        if not permission.is_admin:
            raise c_exp.PermissionDeniedError()
        team_id = self.ctx.scope.team_id
        await self.repo.lock_team(team_id)
        config = await self.repo.get_config(team_id)
        if config is None:
            config = TeamConfig(team_id=team_id, name=WORKFLOW_NOTES)
        config.enabled = data.comments_enabled
        await self.repo.save_config(config)
        return await self.resolve_config(team_id=team_id)
