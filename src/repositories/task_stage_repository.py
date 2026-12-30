from datetime import UTC, datetime

from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.orm import aliased

from src.database.database import SessionDep
from src.models.model_tasks import Task, TeamStageTransition, TeamTaskStage
from src.models.model_team import Team, TeamConfig
from src.scheme.schemas_task_stage import StageType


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
            select(Team.id).where(Team.id == team_id)
        )
        # A workflow edit affects all active columns. Coordinate with card moves.
        await self.session.execute(select(TeamTaskStage.id).where(
            TeamTaskStage.team_id == team_id, TeamTaskStage.deleted_at.is_(None)
        ).order_by(TeamTaskStage.id).with_for_update(key_share=True))
        return result.scalar_one_or_none()

    async def replace_order(self, team_id: int, current: list[int], desired: list[int]):
        # A rule belongs to a pair of positions. Move both endpoints atomically.
        remap = {old: new for old, new in zip(current, desired, strict=True) if old != new}
        positions = {key: i for i, key in enumerate(desired) if key in remap}
        edge = TeamStageTransition
        await self.session.execute(
            update(edge)
            .where(edge.team_id == team_id,
                   or_(edge.from_stage_id.in_(remap), edge.to_stage_id.in_(remap)))
            .values(
                from_stage_id=case(remap, value=edge.from_stage_id, else_=edge.from_stage_id),
                to_stage_id=case(remap, value=edge.to_stage_id, else_=edge.to_stage_id),
            )
            .execution_options(synchronize_session=False)
        )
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
        stages = await self.get(team_id, refresh=True)
        await self.session.commit()
        return stages

    async def get(self, team_id: int, limit=None, offset=0, search=None, stage_type=None, *, refresh=False):
        stmt = select(TeamTaskStage).where(
            TeamTaskStage.team_id == team_id, TeamTaskStage.deleted_at.is_(None)
        )
        if refresh:
            stmt = stmt.execution_options(populate_existing=True)
        if search:
            stmt = stmt.where(TeamTaskStage.name.icontains(search, autoescape=True))
        if stage_type:
            stmt = stmt.where(TeamTaskStage.stage_type == stage_type)
        stmt = stmt.order_by(TeamTaskStage.position, TeamTaskStage.id).limit(limit).offset(offset)
        result = await self.session.scalars(stmt)
        return result.all()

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

    async def create(self, stage: TeamTaskStage, receipt, previous_id: int, next_id: int):
        self.session.add(stage)
        await self.session.flush()
        # Split an existing forward rule without relaxing its permission.
        edge = await self.session.scalar(select(TeamStageTransition).where(
            TeamStageTransition.team_id == stage.team_id,
            TeamStageTransition.from_stage_id == previous_id,
            TeamStageTransition.to_stage_id == next_id,
            TeamStageTransition.deleted_at.is_(None),
        ))
        if edge is not None:
            edge.to_stage_id = stage.id
            self.session.add(TeamStageTransition(
                team_id=stage.team_id, from_stage_id=stage.id, to_stage_id=next_id,
                requires_privilege=edge.requires_privilege,
            ))
        if receipt is not None:
            receipt.resource_id = stage.id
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

    async def transition_page(self, team_id, privileged, search=None, source=None, target=None):
        edge = TeamStageTransition
        start, end = aliased(TeamTaskStage), aliased(TeamTaskStage)
        restricted = or_(
            edge.requires_privilege, start.stage_type == StageType.END, end.stage_type == StageType.END
        )
        stmt = (
            select(edge.from_stage_id, edge.to_stage_id, restricted.label("requires_privilege"))
            .join_from(edge, start, edge.from_stage.of_type(start))
            .join_from(edge, end, edge.to_stage.of_type(end))
            .where(edge.team_id == team_id, edge.deleted_at.is_(None),
                   start.deleted_at.is_(None), end.deleted_at.is_(None))
        )
        if not privileged:
            stmt = stmt.where(~restricted)
        if source is not None:
            stmt = stmt.where(edge.from_stage_id == source)
        if target is not None:
            stmt = stmt.where(edge.to_stage_id == target)
        if search:
            stmt = stmt.where(start.name.icontains(search, autoescape=True) | end.name.icontains(search, autoescape=True))
        stmt = stmt.order_by(start.position, end.position)
        return (await self.session.execute(stmt)).mappings().all()

    async def get_list_transitions(self, team_id: int):
        return await self.transition_page(team_id, privileged=True)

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
