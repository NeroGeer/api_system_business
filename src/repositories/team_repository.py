from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import selectinload

from src.database.database import SessionDep
from src.database.team_config import DEFAULT_FLAGS, WORKFLOW_NOTES
from src.models.model_tasks import Task, TeamTaskStage
from src.models.model_team import Team, TeamConfig, TeamMember
from src.scheme.schemas_task_stage import StageType


class TeamRepository:
    def __init__(self, session: SessionDep):
        self.session = session

    async def lock_team(self, team_id: int) -> None:
        stmt = select(Team.id).where(Team.id == team_id).with_for_update()

        await self.session.execute(stmt)

    async def has_member_tasks(
        self,
        team_id: int,
        user_id: int,
    ) -> bool:
        stmt = select(
            exists().where(
                Task.team_id == team_id,
                Task.deleted_at.is_(None),
                or_(
                    Task.executor_user_id == user_id,
                    and_(
                        Task.last_executor_user_id == user_id,
                        Task.close_date.is_not(None),
                    ),
                ),
            )
        )

        return bool(await self.session.scalar(stmt))

    async def get(self, team_id: int) -> Team | None:
        return await self.session.scalar(select(Team).where(Team.id == team_id))

    async def get_team_by_invite_code(self, code: str) -> Team | None:
        result = await self.session.execute(select(Team).where(Team.invite_code == code))
        return result.scalar()

    async def get_member(self, team_id: int, user_id: int) -> TeamMember | None:
        return await self.session.scalar(
            select(TeamMember).where(TeamMember.user_id == user_id, TeamMember.team_id == team_id)
        )

    async def get_members(self, team_id: int) -> Team | None:
        stmt = (
            select(Team)
            .where(Team.id == team_id)
            .options(selectinload(Team.members).selectinload(TeamMember.user))
        )
        return await self.session.scalar(stmt)

    async def create(self, team: Team) -> Team | None:
        if (
            (
                await self.session.execute(
                    select(Team).where(
                        or_(Team.name == team.name, Team.invite_code == team.invite_code)
                    )
                )
            )
            .scalars()
            .first()
        ):
            return None

        self.session.add(team)

        await self.session.flush()

        stages = [
            TeamTaskStage(
                team_id=team.id,
                name="Open",
                stage_type=StageType.OPEN,
                position=0,
            ),
            TeamTaskStage(
                team_id=team.id,
                name="END",
                stage_type=StageType.END,
                position=1,
            ),
        ]
        self.session.add_all(stages)
        self.session.add_all(
            TeamConfig(team_id=team.id, name=name, enabled=True) for name in DEFAULT_FLAGS
        )

        await self.session.commit()
        await self.session.refresh(team)
        return team

    async def add_member(self, member: TeamMember):
        self.session.add(member)
        await self.session.commit()
        return await self.session.scalar(
            select(TeamMember)
            .options(selectinload(TeamMember.user))
            .where(TeamMember.id == member.id)
        )

    async def update_role(self, member: TeamMember):
        await self.session.commit()
        await self.session.refresh(member)

    async def delete_member(self, member: TeamMember):
        await self.session.delete(member)
        await self.session.commit()

    async def get_config(self, team_id: int) -> TeamConfig | None:
        return await self.session.scalar(
            select(TeamConfig).where(
                TeamConfig.team_id == team_id, TeamConfig.name == WORKFLOW_NOTES
            )
        )

    async def save_config(self, config: TeamConfig) -> None:
        self.session.add(config)
        await self.session.commit()

    async def read_flags(self, team_id: int, *, lock=False):
        stmt = (
            select(TeamConfig.team_id, TeamConfig.name, TeamConfig.enabled)
            .where(or_(TeamConfig.team_id.is_(None), TeamConfig.team_id == team_id))
            .order_by(TeamConfig.id)
        )
        if lock:
            stmt = stmt.with_for_update(read=True)
        result = await self.session.execute(stmt)
        return result.all()
