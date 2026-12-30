from sqlalchemy import and_, delete, exists, or_, select
from sqlalchemy.orm import contains_eager, raiseload, selectinload

from src.database.database import SessionDep
from src.database.team_config import DEFAULT_FLAGS, WORKFLOW_NOTES
from src.models.model_tasks import Task, TeamTaskStage
from src.models.model_team import Team, TeamConfig, TeamMember, TeamPermission
from src.models.model_user import User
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

    async def member_by_id(self, member_id: int):
        return await self.session.scalar(
            select(TeamMember).options(selectinload(TeamMember.user)).where(TeamMember.id == member_id)
        )

    async def get_member(self, team_id: int, user_id: int, *, lock: bool = False) -> TeamMember | None:
        stmt = (select(TeamMember).execution_options(populate_existing=True)
                .where(TeamMember.user_id == user_id, TeamMember.team_id == team_id))
        if lock:
            stmt = stmt.with_for_update()
        return await self.session.scalar(stmt)

    async def team_info(self, team_id):
        return (await self.session.execute(select(Team.id, Team.name).where(Team.id == team_id))).first()

    async def member_page(self, team_id, limit, offset, search, role):
        stmt = (
            select(TeamMember)
            .join(TeamMember.user)
            .options(raiseload("*"), contains_eager(TeamMember.user).load_only(User.id, User.email))
            .where(TeamMember.team_id == team_id)
        )
        if role:
            stmt = stmt.where(TeamMember.role == role)
        if search:
            stmt = stmt.where(User.email.icontains(search, autoescape=True))
        return (await self.session.scalars(stmt.order_by(TeamMember.id).limit(limit).offset(offset))).all()

    async def create(self, team: Team, receipt=None) -> Team | None:
        if ((await self.session.execute(
                    select(Team).where(or_(Team.name == team.name,
                                           Team.invite_code == team.invite_code))
                )).scalars().first()):
            return None

        self.session.add(team)

        await self.session.flush()
        if receipt is not None:
            receipt.resource_id = team.id

        stages = [TeamTaskStage(team_id=team.id, name="Open",
                                stage_type=StageType.OPEN,position=0,),
                  TeamTaskStage(team_id=team.id,name="END",
                                stage_type=StageType.END,position=1,),]
        self.session.add_all(stages)
        self.session.add_all(
            TeamConfig(team_id=team.id, name=name, enabled=True) for name in DEFAULT_FLAGS
        )

        await self.session.commit()
        await self.session.refresh(team)
        return team

    async def add_member(self, member: TeamMember, receipt=None):
        self.session.add(member)
        if receipt is not None:
            await self.session.flush()
            receipt.resource_id = member.id
        await self.session.commit()
        return await self.session.scalar(
            select(TeamMember)
            .options(selectinload(TeamMember.user))
            .where(TeamMember.id == member.id)
        )

    async def clear_member_permissions(self, team_id, user_id):
        await self.session.execute(delete(TeamPermission).where(
            TeamPermission.team_id == team_id, TeamPermission.user_id == user_id
        ))

    async def update_role(self, member: TeamMember):
        await self.session.commit()
        await self.session.refresh(member)

    async def delete_member(self, member: TeamMember):
        await self.session.delete(member)
        await self.session.commit()

    async def get_config(self, team_id: int) -> TeamConfig | None:
        return await self.session.scalar(
            select(TeamConfig).where(TeamConfig.team_id == team_id, TeamConfig.name == WORKFLOW_NOTES)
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
