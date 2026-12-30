from src.exceptions import exceptions as c_exp
from src.repositories.task_repository import TaskRepository
from src.scheme.schemas_task import WorkloadData
from src.scheme.schemas_team import TeamRole


class ActivityService:
    def __init__(self, repo, context=None):
        self.ctx = context
        self.repo = repo

    async def history(self, author_id=None):
        team_id = self.ctx.scope.team_id
        task_id = self.ctx.scope.task_id
        page = self.ctx.pagination

        await self.ctx.require_admin_or_team_role_or_executor(
            team_role={TeamRole.employee, TeamRole.manager}
        )

        if not await TaskRepository(self.ctx.session).active_task_exists(team_id=team_id, task_id=task_id):
            raise c_exp.TaskNotFoundError()
        return await self.repo.recent(
            team_id=team_id,
            limit=page.limit, offset=page.offset,
            search=page.search,
            author_id=author_id,
            task_id=task_id,
        )

    async def notifications(self, author_id=None):
        team_id = self.ctx.scope.team_id
        page = self.ctx.pagination
        await self.ctx.require_admin_or_team_role_or_executor(
            team_role={TeamRole.employee, TeamRole.manager}
        )

        return await self.repo.recent(
            team_id=team_id,
            limit=page.limit, offset=page.offset,
            search=page.search,
            author_id=author_id,
            recipient_id=self.ctx.current_user.id,
        )

    async def audit(self, author_id=None):
        team_id = self.ctx.scope.team_id
        page = self.ctx.pagination
        await self.ctx.require_admin_or_team_role_or_executor()

        return await self.repo.recent(
            team_id=team_id, limit=page.limit, offset=page.offset, search=page.search, author_id=author_id
        )

    async def workload(self, data: WorkloadData):
        team_id = self.ctx.scope.team_id
        page = self.ctx.pagination

        await self.ctx.require_admin_or_team_role_or_executor()
        return await self.repo.workload(
            team_id=team_id,
            limit=page.limit,
            offset=page.offset,
            search=page.search,
            executor_user_id=data.executor_user_id,
            overdue_deadline=data.overdue_deadline,
        )
