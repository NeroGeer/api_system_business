from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import raiseload
from sqlalchemy import select, exists, delete

from src.database.database import SessionDep
from src.models.model_team import TeamMember, Team, TeamPermission
from src.models.model_tasks import Task


class ContextRepository:
    def __init__(self, session: SessionDep):
        self.session = session

    async def get_team(self, team_id: int) -> Team | None:
        return await self.session.scalar(
            select(Team).options(raiseload("*")).where(Team.id == team_id)
        )

    async def get_team_role(
            self,
            user_id: int,
            team_id: int) -> bool:

        return await self.session.scalar(
            select(TeamMember.role).where(
                TeamMember.user_id == user_id, TeamMember.team_id == team_id
            )
        )

    async def check_executor(self, task_id: int, team_id: int, user_id: int):
        return await self.session.scalar(
            select(
                exists().where(
                    Task.id == task_id,
                    Task.team_id == team_id,
                    Task.executor_user_id == user_id,
                    Task.deleted_at.is_(None),
                )
            )
        )

    async def member_role(self, team_id, user_id, *, lock=False):
        stmt = select(TeamMember.role).where(TeamMember.team_id == team_id, TeamMember.user_id == user_id)
        if lock:
            stmt = stmt.with_for_update()
        return await self.session.scalar(stmt)

    async def rules(self, team_id, role, user_id=None):
        target = TeamPermission.role == role.value
        if user_id is not None:
            target |= TeamPermission.user_id == user_id
        stmt = select(TeamPermission).where(TeamPermission.team_id == team_id, target)
        return (await self.session.scalars(stmt.execution_options(populate_existing=True))).all()

    async def save(self, team_id, role, user_id, changes):
        target = {"role": role.value} if user_id is None else {"user_id": user_id}
        for name, enabled in sorted(changes.items()):
            fields = dict(team_id=team_id, name=name, **target)
            if enabled is None:
                stmt = delete(TeamPermission).filter_by(**fields)
            else:
                stmt = insert(TeamPermission).values(**fields, enabled=enabled).on_conflict_do_update(
                    index_elements=["team_id", *target, "name"], set_={"enabled": enabled}
                )
            await self.session.execute(stmt)
