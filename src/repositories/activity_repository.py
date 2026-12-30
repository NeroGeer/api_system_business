from sqlalchemy import func, select

from src.models.model_activity import Activity
from src.models.model_tasks import Task


class ActivityRepository:
    def __init__(self, session):
        self.session = session

    def record(self, author_id, team_id, action, *, task_id=None, recipient_id=None, **details):
        self.session.add(
            Activity(
                author_id=author_id,
                team_id=team_id,
                action=action,
                task_id=task_id,
                recipient_id=recipient_id,
                details=details,
            )
        )

    async def recent(self, team_id, limit, *, offset=0, task_id=None, recipient_id=None, search=None, author_id=None):
        stmt = select(Activity).where(Activity.team_id == team_id)
        if search:
            stmt = stmt.where(Activity.action.icontains(search, autoescape=True))
        if author_id is not None:
            stmt = stmt.where(Activity.author_id == author_id)
        if task_id is not None:
            stmt = stmt.where(Activity.task_id == task_id)
        if recipient_id is not None:
            stmt = stmt.where(Activity.recipient_id == recipient_id)
        return (await self.session.scalars(stmt.order_by(Activity.id.desc()).limit(limit).offset(offset))).all()

    async def workload(self, team_id, limit, offset, search, executor_user_id, overdue_deadline):
        stmt = (
            select(
                Task.executor_user_id,
                func.count().label("active"),
                func.count().filter(Task.deadline < func.now()).label("overdue_deadline"),
            )
            .where(Task.team_id == team_id, Task.deleted_at.is_(None), Task.close_date.is_(None))
            .group_by(Task.executor_user_id)
            .order_by(Task.executor_user_id)
        )
        if search:
            stmt = stmt.where(Task.title.icontains(search, autoescape=True))
        if executor_user_id is not None:
            stmt = stmt.where(Task.executor_user_id == executor_user_id)
        if overdue_deadline is not None:
            stmt = stmt.where(Task.deadline < func.now() if overdue_deadline else Task.deadline >= func.now())
        return (await self.session.execute(stmt.limit(limit).offset(offset))).mappings().all()
