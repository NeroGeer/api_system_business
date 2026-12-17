from sqlalchemy import func, select, update, delete, case, or_
from datetime import datetime, UTC

from src.models.model_tasks import Task, TeamTaskStage, TeamStageTransition
from src.models.model_team import Team, TeamConfig
from src.database.database import SessionDep


class StageRepository:
    """
    Database access only. Business rules live in the service.

    The repository assumes PostgreSQL for deferred uniqueness and partial
    unique indexes. All position changes are set-based SQL, not Python loops.
    """

    def __init__(self, session: SessionDep):
        self.session = session

    async def check_team(self, team_id: int):
        result = await self.session.execute(
            select(Team.id).where(Team.id == team_id).with_for_update()
        )
        return result.scalar_one_or_none()

    async def move_middle(self, team_id: int, stage_id: int, old: int, new: int):
        if old != new:
            await self.session.execute(
                update(TeamTaskStage).where(
                    TeamTaskStage.team_id == team_id,
                    TeamTaskStage.deleted_at.is_(None),
                    TeamTaskStage.position.between(min(old, new), max(old, new)),
                ).values(position=case(
                    (TeamTaskStage.id == stage_id, new),
                    else_=TeamTaskStage.position + (1 if new < old else -1),
                )).execution_options(synchronize_session="fetch")
            )
        await self.session.commit()

    async def replace_order(self, team_id: int, positions: dict[int, int]):
        await self.session.execute(
            update(TeamTaskStage)
            .where(
                TeamTaskStage.team_id == team_id,
                TeamTaskStage.deleted_at.is_(None),
                TeamTaskStage.id.in_(positions),
            )
            .values(position=case(positions, value=TeamTaskStage.id))
            .execution_options(synchronize_session="fetch")
        )
        stages = (await self.get(team_id)).scalars().all()
        await self.session.commit()
        return stages

    async def get(self, team_id: int):
        result = await self.session.execute(
            select(TeamTaskStage)
            .where(
                TeamTaskStage.team_id == team_id,
                TeamTaskStage.deleted_at.is_(None))
            .order_by(TeamTaskStage.position.asc())
        )
        return result.scalars().all()

    async def get_stage_id(
        self, team_id: int, stage_id: int
    ):
        result = await self.session.execute(
            select(TeamTaskStage).where(
                TeamTaskStage.team_id == team_id,
                TeamTaskStage.id == stage_id,
                TeamTaskStage.deleted_at.is_(None)
            )
        )
        return result.scalar_one_or_none()

    async def update_positions_up(
        self, team_id: int, from_position: int
    ) -> None:
        """
        Insert a gap at from_position:
        every stage at/after it moves one position right.
        One UPDATE statement; DB work is proportional to affected rows.
        """
        await self.session.execute(
            update(TeamTaskStage)
            .where(
                TeamTaskStage.team_id == team_id,
                TeamTaskStage.position >= from_position,
            )
            .values(position=TeamTaskStage.position + 1)
            .execution_options(synchronize_session="fetch")
        )

    async def update_positions_down(
        self, team_id: int, after_position: int
    ) -> None:
        """
        Close the gap left by deleting after_position:
        every later stage moves one position left.
        One UPDATE statement.
        """
        await self.session.execute(
            update(TeamTaskStage)
            .where(
                TeamTaskStage.team_id == team_id,
                TeamTaskStage.position > after_position,
                TeamTaskStage.deleted_at.is_(None),
            )
            .values(position=TeamTaskStage.position - 1)
            .execution_options(synchronize_session="fetch")
        )
        await self.session.commit()

    async def create(self, stage: TeamTaskStage):
        self.session.add(stage)
        await self.session.commit()
        await self.session.refresh(stage)
        return stage

    async def update(
            self,
            data: TeamTaskStage,
    ):
        await self.session.commit()
        await self.session.refresh(data)
        return data

    async def get_count_tasks_by_stage(self, team_id: int, stage_id: int) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(Task)
            .where(
                Task.team_id == team_id,
                Task.stage_id == stage_id,
                Task.deleted_at.is_(None)
            )
        )
        return int(result.scalar_one())

    async def delete(self, stage: TeamTaskStage):
        max_position = await self.session.scalar(
            select(func.max(TeamTaskStage.position)).where(
                TeamTaskStage.team_id == stage.team_id
            )
        )
        stage.position = max_position + 1
        stage.deleted_at = datetime.now(UTC)
        await self.session.flush()

    async def delete_stage_transitions(self, team_id: int, stage_id: int) -> None:
        await self.session.execute(
            delete(TeamStageTransition).where(
                TeamStageTransition.team_id == team_id,
                (TeamStageTransition.from_stage_id == stage_id)
                | (TeamStageTransition.to_stage_id == stage_id),
            )
        )

    async def get_list_transitions(self, team_id: int):
        result = await self.session.execute(
            select(TeamStageTransition)
            .where(TeamStageTransition.team_id == team_id)
            .order_by(
                TeamStageTransition.from_stage_id,
                TeamStageTransition.to_stage_id,
            )
        )

        return result

    async def get_transitions(
        self,  team_id: int, normalized: list[tuple[int, int, bool]]
    ):
        async with self.session.begin_nested():
            await self.session.execute(
                delete(TeamStageTransition).where(
                    TeamStageTransition.team_id == team_id
                )
            )
            self.session.add_all([
                TeamStageTransition(
                    team_id=team_id,
                    from_stage_id=from_id,
                    to_stage_id=to_id,
                    requires_privilege=requires_privilege,
                )
                for from_id, to_id, requires_privilege in normalized
            ])

        await self.session.commit()

        return await self.get_list_transitions(team_id)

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
