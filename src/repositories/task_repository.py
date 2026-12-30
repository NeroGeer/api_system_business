from datetime import UTC, date, datetime

from sqlalchemy import case, column, table, delete, exists, func, select, or_, tuple_, update
from sqlalchemy.orm import with_expression, joinedload, raiseload

from src.database.database import SessionDep
from src.models.model_tasks import (
    Task, TaskFavorite,
    TaskCreation,
    TaskStageEvent,
    TaskWorkflowNote,
    TeamStageTransition,
    TeamTaskStage,
)
from src.models.model_team import TeamMember, TeamConfig
from src.utils.task_position import RANK_STEP


board = table("task_board_order", column("task_id"), column("team_id"), column("stage_id"), column("position"))


class TaskRepository:
    viewer_id: int | None = None

    def favorite(self, scope):
        owner = TaskFavorite.user_id == self.viewer_id if scope == "personal" else TaskFavorite.user_id.is_(None)
        return select(TaskFavorite.id).where(TaskFavorite.task_id == Task.id, owner).correlate(Task).exists()

    async def set_favorite(self, task_id, owner, enabled):
        # The service holds the task row and checks the current flag.
        match = (TaskFavorite.task_id == task_id, TaskFavorite.user_id == owner)
        if not enabled:
            await self.session.execute(delete(TaskFavorite).where(*match))
        else:
            self.session.add(TaskFavorite(task_id=task_id, user_id=owner))
        await self.session.commit()

    def sort_keys(self, favorites_first):
        keys = (Task.relative_position, Task.id)
        if favorites_first:
            return (case((self.favorite(favorites_first), 0), else_=1), *keys)
        return keys

    async def personal_page(self, page, admin, stage_id):
        stmt = (self._task_query().join(TaskFavorite, TaskFavorite.task_id == Task.id)
                .where(TaskFavorite.user_id == self.viewer_id, Task.deleted_at.is_(None))
                .order_by(TaskFavorite.created_at.desc(), TaskFavorite.id.desc())
                .limit(page.limit).offset(page.offset))
        if not admin:
            teams = select(TeamMember.team_id).where(TeamMember.user_id == self.viewer_id)
            stmt = stmt.where(Task.team_id.in_(teams))
        if stage_id is not None:
            stmt = stmt.where(Task.stage_id == stage_id)
        if page.search:
            stmt = stmt.where(Task.title.icontains(page.search, autoescape=True))
        return list(await self.session.scalars(stmt))

    async def flat_page(self, team_id, stage_id, executor_id, start, end, page, favorites_first, only):
        stmt = (self._task_query().join(TeamTaskStage, TeamTaskStage.id == Task.stage_id)
                .where(Task.team_id == team_id, Task.deleted_at.is_(None), TeamTaskStage.deleted_at.is_(None),
                       *self._filter_conditions(executor_id, start, end, page.search))
                .order_by(TeamTaskStage.position, *self.sort_keys(favorites_first))
                .limit(page.limit).offset(page.offset))
        if stage_id is not None:
            stmt = stmt.where(Task.stage_id == stage_id)
        if only:
            stmt = stmt.where(self.favorite(only))
        return list(await self.session.scalars(stmt))

    def __init__(self, session: SessionDep):
        self.session = session

    async def task_stage_id(self, team_id, task_id, *, lock=False):
        stmt = select(Task.stage_id).where(
            Task.team_id == team_id, Task.id == task_id, Task.deleted_at.is_(None)
        )
        if lock:
            stmt = stmt.with_for_update(key_share=True)
        return await self.session.scalar(stmt)

    async def rank_version(self, team_id, stage_id):
        return await self.session.scalar(select(TeamTaskStage.rank_version).where(
            TeamTaskStage.team_id == team_id, TeamTaskStage.id == stage_id, TeamTaskStage.deleted_at.is_(None)
        ))

    async def lock_columns(self, team_id, stage_ids):
        # Always acquire source and destination in the same order, including reverse moves.
        stmt = (select(TeamTaskStage.id)
                .where(TeamTaskStage.team_id == team_id, TeamTaskStage.id.in_(stage_ids),
                       TeamTaskStage.deleted_at.is_(None))
                .order_by(TeamTaskStage.id).with_for_update(key_share=True))
        return set(await self.session.scalars(stmt))

    @staticmethod
    def _column_conditions(team_id, stage_id):
        return (Task.team_id == team_id, Task.stage_id == stage_id, Task.deleted_at.is_(None))

    @staticmethod
    def _filter_conditions(executor_user_id, start_dt, end_dt, search):
        conditions = []
        if executor_user_id is not None:
            conditions.append(Task.executor_user_id == executor_user_id)
        if start_dt is not None:
            conditions.extend((Task.deadline >= start_dt, Task.deadline < end_dt))
        if search:
            conditions.append(Task.title.icontains(search, autoescape=True))
        return conditions

    async def column_page(self, team_id, stage_id, *, executor_user_id=None,
                          start_dt=None, end_dt=None, search=None, limit=10, boundary=None, favorites_first=None):
        conditions = [*self._column_conditions(team_id, stage_id),
                      *self._filter_conditions(executor_user_id, start_dt, end_dt, search)]
        total = await self.session.scalar(select(func.count()).select_from(Task).where(*conditions))
        if boundary is not None:
            conditions.append(tuple_(*self.sort_keys(favorites_first)) > tuple_(*boundary))
        stmt = (self._task_query().where(*conditions)
                .order_by(*self.sort_keys(favorites_first)).limit(limit + 1))
        rows = list(await self.session.scalars(stmt))
        return rows[:limit], total, len(rows) > limit

    async def first_pages(self, team_id, stage_ids, *, executor_user_id=None,
                          start_dt=None, end_dt=None, search=None, limit=10, favorites_first=None):
        """Count filtered rows and fetch only each column's first page in one query."""
        ranked = (select(
            Task.id,
            func.count().over(partition_by=Task.stage_id).label("total"),
            func.row_number().over(partition_by=Task.stage_id,
                order_by=self.sort_keys(favorites_first)).label("row_number"),
        ).where(Task.team_id == team_id, Task.deleted_at.is_(None), Task.stage_id.in_(stage_ids),
                *self._filter_conditions(executor_user_id, start_dt, end_dt, search)).subquery())
        stmt = (self._task_query().join(ranked, ranked.c.id == Task.id)
                .add_columns(ranked.c.total).where(ranked.c.row_number <= limit)
                .order_by(Task.stage_id, ranked.c.row_number))
        pages = {stage_id: ([], 0) for stage_id in stage_ids}
        for task, total in (await self.session.execute(stmt)).all():
            items, _ = pages[task.stage_id]
            items.append(task)
            pages[task.stage_id] = items, total
        return pages

    async def placement_bounds(self, team_id, stage_id, placement, task_id):
        conditions = list(self._column_conditions(team_id, stage_id))
        if task_id is not None:
            conditions.append(Task.id != task_id)
        key = tuple_(Task.relative_position, Task.id)

        async def neighbor(*extra, descending=False):
            order = (Task.relative_position.desc(), Task.id.desc()) if descending else (Task.relative_position, Task.id)
            return await self.session.scalar(select(Task.relative_position)
                .where(*conditions, *extra).order_by(*order).limit(1))

        before, after = placement.before_task_id, placement.after_task_id
        if before is None and after is None:
            if isinstance(placement.position, int) and placement.position > 1:
                rows = (await self.session.scalars(select(Task.relative_position).where(*conditions)
                        .order_by(Task.relative_position, Task.id).offset(placement.position - 2).limit(2))).all()
                if not rows:
                    return None
                return rows[0], rows[1] if len(rows) == 2 else None
            if placement.position == "end":
                return await neighbor(descending=True), None
            return None, await neighbor()

        anchor_id = before if before is not None else after
        anchor = (await self.session.execute(select(Task.relative_position, Task.id)
            .where(*conditions, Task.id == anchor_id))).one_or_none()
        if anchor is None:
            return None
        rank, anchor_id = anchor
        if before is not None:
            return await neighbor(key < tuple_(rank, anchor_id), descending=True), rank
        return rank, await neighbor(key > tuple_(rank, anchor_id))

    async def rebalance(self, team_id, stage_id, task_id):
        conditions = list(self._column_conditions(team_id, stage_id))
        if task_id is not None:
            conditions.append(Task.id != task_id)
        ranked = (select(Task.id, (func.row_number().over(order_by=(Task.relative_position, Task.id))
                  * RANK_STEP).label("rank")).where(*conditions).cte("ranked"))
        # Explicit timestamp assignments suppress the models' onupdate hooks.
        await self.session.execute(update(Task).where(Task.id == ranked.c.id)
            .values(relative_position=ranked.c.rank, change_stage_at=Task.change_stage_at)
            .execution_options(synchronize_session=False))
        await self.session.execute(update(TeamTaskStage).where(
            TeamTaskStage.team_id == team_id, TeamTaskStage.id == stage_id)
            .values(rank_version=TeamTaskStage.rank_version + 1, updated_at=TeamTaskStage.updated_at)
            .execution_options(synchronize_session=False))

    async def apply_position(self, task, rank):
        task.relative_position = rank
        await self.session.flush()
        return await self.get_task_id(task.id, task.team_id)

    def append_notes(self, task_id, user_id, entries):
        self.session.add_all(
            TaskWorkflowNote(task_id=task_id, user_id=user_id, kind=kind, text=value)
            for kind, value in entries
        )

    async def recent_notes(self, task_id, kind, limit=3, offset=0, search=None):
        stmt = (
            select(TaskWorkflowNote)
            .where(TaskWorkflowNote.task_id == task_id, TaskWorkflowNote.kind == kind)
            .order_by(TaskWorkflowNote.created_at.desc(), TaskWorkflowNote.id.desc())
            .limit(limit).offset(offset)
        )
        if search:
            stmt = stmt.where(TaskWorkflowNote.text.icontains(search, autoescape=True))
        return list(await self.session.scalars(stmt))

    async def active_task_exists(self, team_id, task_id):
        return await self.session.scalar(
            select(
                exists().where(
                    Task.team_id == team_id, Task.id == task_id, Task.deleted_at.is_(None)
                )
            )
        )

    async def get_stage_history(self, task_id: int, limit=None, offset=0, search=None) -> list[dict]:
        stmt = (
            select(TaskStageEvent.payload)
            .where(TaskStageEvent.task_id == task_id)
            .order_by(TaskStageEvent.id).limit(limit).offset(offset)
        )
        if search:
            payload = TaskStageEvent.payload
            stmt = stmt.where(
                payload["from_stage"]["name"].astext.icontains(search, autoescape=True)
                | payload["to_stage"]["name"].astext.icontains(search, autoescape=True)
            )
        result = await self.session.scalars(stmt)
        return list(result)

    async def save_stage_change(self, task: Task, event: dict) -> Task:
        self.session.add(TaskStageEvent(task_id=task.id, payload=event))
        await self.session.commit()
        return task

    async def validate_team(
            self,
            user_id: int,
            team_id: int,
    ) -> bool:

        return bool(await self.session.scalar(
            select(TeamMember.id).where(TeamMember.user_id == user_id, TeamMember.team_id == team_id)
            .with_for_update(read=True, key_share=True)
        ))

    def _task_query(self):
        # TaskSchema needs neither the conversation nor the executor’s other relations.
        return select(Task).join(board, (board.c.task_id == Task.id) & (board.c.team_id == Task.team_id)
                                 & (board.c.stage_id == Task.stage_id)).options(
            with_expression(Task.position, board.c.position),
            with_expression(Task.is_favorite, self.favorite("personal")),
            with_expression(Task.is_team_favorite, self.favorite("team")),
            raiseload("*"),
            joinedload(Task.stage),
            joinedload(Task.executor),
        )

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

    async def get_avg_grade(self, team_id: int, user_id: int, start_dt: date, end_dt: date):

        avg_grade = await self.session.scalar(
            select(func.avg(Task.grade)).where(
                Task.team_id == team_id,
                func.coalesce(Task.last_executor_user_id, Task.executor_user_id) == user_id,
                Task.close_date >= start_dt,
                Task.close_date < end_dt,
                Task.deleted_at.is_(None),
            )
        )

        grade = avg_grade or 0.0
        return {"grade": round(grade, 1)}

    async def create(self, task: Task) -> None:
        self.session.add(task)
        await self.session.flush()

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

    async def get_stage_id_for_task(self, team_id: int, stage_id: int):
        result = await self.session.execute(
            select(TeamTaskStage).where(
                TeamTaskStage.team_id == team_id,
                TeamTaskStage.id == stage_id,
                TeamTaskStage.deleted_at.is_(None),
            )
        )
        return result

    async def get_stages_for_task(self, team_id: int):
        result = await self.session.execute(
            select(TeamTaskStage)
            .where(TeamTaskStage.team_id == team_id, TeamTaskStage.deleted_at.is_(None))
            .order_by(TeamTaskStage.position.asc())
        )
        return result

    async def has_transition(
        self, team_id: int, from_stage_id: int, to_stage_id: int,
        *, is_privileged: bool,
    ) -> bool:
        conditions = [
            TeamStageTransition.team_id == team_id,
            TeamStageTransition.deleted_at.is_(None),
            TeamStageTransition.from_stage_id == from_stage_id,
            TeamStageTransition.to_stage_id == to_stage_id,
        ]
        if not is_privileged:
            conditions.append(TeamStageTransition.requires_privilege.is_(False))
        return bool(await self.session.scalar(select(exists().where(*conditions))))

    async def check_creation_task(self, team_id, author_id, key):
        return await self.session.get(TaskCreation, (team_id, author_id, key))

    def remember_creation(self, task, author_id, key, fingerprint):
        self.session.add(TaskCreation(team_id=task.team_id, author_id=author_id, key=key,
                                      fingerprint=fingerprint, task_id=task.id))

    async def read_flags_task(self, team_id: int, *, lock=False):
        stmt = (
            select(TeamConfig.team_id, TeamConfig.name, TeamConfig.enabled)
            .where(or_(TeamConfig.team_id.is_(None), TeamConfig.team_id == team_id))
            .order_by(TeamConfig.id)
        )
        if lock:
            stmt = stmt.with_for_update(read=True)
        result = await self.session.execute(stmt)
        return result.all()
