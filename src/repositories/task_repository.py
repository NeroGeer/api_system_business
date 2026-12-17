from datetime import UTC, date, datetime

from sqlalchemy import and_, exists, func, select
from sqlalchemy.orm import joinedload, raiseload

from src.database.database import SessionDep
from src.models.model_tasks import (
    Task,
    TaskStageEvent,
    TaskWorkflowNote,
    TeamStageTransition,
    TeamTaskStage,
)
from src.models.model_team import Team, TeamMember


class TaskRepository:
    def __init__(self, session: SessionDep):
        self.session = session

    async def lock_team(self, team_id: int) -> None:
        await self.session.execute(select(Team.id).where(Team.id == team_id).with_for_update())

    def append_notes(self, task_id, user_id, entries):
        self.session.add_all(
            TaskWorkflowNote(task_id=task_id, user_id=user_id, kind=kind, text=value)
            for kind, value in entries
        )

    async def recent_notes(self, task_id, kind):
        stmt = (
            select(TaskWorkflowNote)
            .where(TaskWorkflowNote.task_id == task_id, TaskWorkflowNote.kind == kind)
            .order_by(TaskWorkflowNote.created_at.desc(), TaskWorkflowNote.id.desc())
            .limit(3)
        )
        return list(await self.session.scalars(stmt))

    async def active_task_exists(self, team_id, task_id):
        return await self.session.scalar(
            select(
                exists().where(
                    Task.team_id == team_id, Task.id == task_id, Task.deleted_at.is_(None)
                )
            )
        )

    async def get_stage_history(self, task_id: int) -> list[dict]:
        result = await self.session.scalars(
            select(TaskStageEvent.payload)
            .where(TaskStageEvent.task_id == task_id)
            .order_by(TaskStageEvent.id)
        )
        return list(result.all())

    async def save_stage_change(self, task: Task, event: dict) -> Task:
        self.session.add(TaskStageEvent(task_id=task.id, payload=event))
        return await self._save(task)

    async def validate_team(
            self,
            user_id: int,
            team_id: int,
    ) -> bool:

        return await self.session.scalar(
            select(exists().where(TeamMember.user_id == user_id, TeamMember.team_id == team_id))
        )

    @staticmethod
    def _task_query():
        # TaskSchema needs neither the conversation nor the executor’s other relations.
        return select(Task).options(
            raiseload("*"),
            joinedload(Task.stage),
            joinedload(Task.executor),
        )

    async def get(
            self,
            team_id: int,
            executor_user_id: int | None = None,
            start_dt: date | None = None,
            end_dt: date | None = None,
    ):
        stmt = self._task_query().where(Task.team_id == team_id, Task.deleted_at.is_(None))

        if start_dt is not None and end_dt is not None:
            stmt = stmt.where(and_(Task.deadline >= start_dt, Task.deadline < end_dt))

        if executor_user_id is not None:
            stmt = stmt.where(Task.executor_user_id == executor_user_id)

        stmt = stmt.order_by(Task.change_stage_at.desc(), Task.id.desc())
        result = await self.session.execute(stmt)

        return result.scalars().all()

    async def get_task_id(self, task_id: int, team_id: int) -> Task | None:

        return await self.session.scalar(
            self._task_query()
            .execution_options(populate_existing=True)
            .where(
                Task.id == task_id,
                Task.team_id == team_id,
                Task.deleted_at.is_(None),
            )
        )

    async def get_avg_grade(
            self,
            team_id: int,
            user_id: int,
            start_dt: date,
            end_dt: date
    ):

        avg_grade = await self.session.scalar(
            select(func.avg(Task.grade)).where(
                Task.team_id == team_id,
                func.coalesce(Task.last_executor_user_id, Task.executor_user_id) == user_id,
                Task.close_date >= start_dt,
                Task.close_date < end_dt,
                Task.deleted_at.is_(None),
            ))

        grade = avg_grade or 0.0
        return {"grade": round(grade, 1)}

    async def create(
            self, data: Task
    ):

        self.session.add(data)
        return await self._save(data)

    async def update(
            self,
            task: Task,
    ):
        return await self._save(task)

    async def _save(self, task: Task) -> Task:
        await self.session.flush()
        loaded = await self.get_task_id(task_id=task.id, team_id=task.team_id)
        if loaded is None:
            raise RuntimeError("Saved task could not be reloaded")
        await self.session.commit()
        return loaded

    async def delete(self, task: Task) -> None:
        task.deleted_at = datetime.now(UTC)
        await self.session.commit()

    async def get_stage_id_for_task(
        self, team_id: int, stage_id: int
    ):
        result = await self.session.execute(
            select(TeamTaskStage).where(
                TeamTaskStage.team_id == team_id,
                TeamTaskStage.id == stage_id,
                TeamTaskStage.deleted_at.is_(None)
            )
        )
        return result

    async def get_stages_for_task(self, team_id: int):
        result = await self.session.execute(
            select(TeamTaskStage)
            .where(
                TeamTaskStage.team_id == team_id,
                TeamTaskStage.deleted_at.is_(None))
            .order_by(TeamTaskStage.position.asc())
        )
        return result

    async def has_transition(
        self, team_id: int, from_stage_id: int, to_stage_id: int,
        *, is_privileged: bool,
    ) -> bool:
        conditions = [
            TeamStageTransition.team_id == team_id,
            TeamStageTransition.from_stage_id == from_stage_id,
            TeamStageTransition.to_stage_id == to_stage_id,
        ]
        if not is_privileged:
            conditions.append(TeamStageTransition.requires_privilege.is_(False))
        return bool(await self.session.scalar(select(exists().where(*conditions))))
