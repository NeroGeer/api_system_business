from hashlib import sha256
from urllib.parse import quote

from fastapi import Response, UploadFile

from src.database.config import settings
from src.exceptions import exceptions as c_exp
from src.models.model_tasks import TaskAttachment
from src.repositories.activity_repository import ActivityRepository
from src.repositories.task_repository import TaskRepository
from src.scheme.schemas_team import TeamRole
from src.core.security.idempotency_service import claim


class AttachmentService:
    def __init__(self, repo, context=None):
        self.ctx = context
        self.repo = repo

    async def _authorize(self, *, check_executor: bool = False) -> None:
        team_id = self.ctx.scope.team_id
        task_id = self.ctx.scope.task_id
        tasks_repo = TaskRepository(self.ctx.session)
        if check_executor:
            await tasks_repo.task_stage_id(team_id, task_id, lock=True)
        permission = await self.ctx.require_admin_or_team_role_or_executor(
            team_role={TeamRole.employee, TeamRole.manager}, check_executor=check_executor
        )
        if check_executor and not (permission.is_admin or permission.is_manager or permission.is_executor):
            raise c_exp.PermissionDeniedError()
        if not await tasks_repo.active_task_exists(team_id=team_id, task_id=task_id):
            raise c_exp.TaskNotFoundError()

    async def recent(self):
        await self._authorize()
        page = self.ctx.pagination
        return await self.repo.recent(
            task_id=self.ctx.scope.task_id, limit=page.limit, offset=page.offset, search=page.search
        )

    async def get(self, attachment_id):
        await self._authorize()
        item = await self.repo.get(self.ctx.scope.task_id, attachment_id)
        if item is None:
            raise c_exp.AttachmentNotFoundError()

        return Response(
            item.content,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(item.name, safe='')}",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    async def add(self, file: UploadFile, key=None):
        name = (file.filename or "").strip()
        if not name or len(name) > 160 or not name.isprintable() or "/" in name or "\\" in name:
            raise c_exp.AttachmentError()
        maximum = settings.app.attachment_bytes
        content = await file.read(maximum + 1)
        if len(content) > maximum:
            raise c_exp.AttachmentTooLargeError()
        if not content:
            raise c_exp.AttachmentError()
        await self._authorize(check_executor=True)
        key = self.ctx.idmp_key if key is None else key
        task_id = self.ctx.scope.task_id
        user_id = self.ctx.current_user.id
        receipt = await claim(
            self.ctx.session,
            key,
            ("attachment", user_id, task_id),
            [name, sha256(content).hexdigest()] if key else None,
        )
        if receipt and receipt.resource_id:
            item = await self.repo.get(task_id, receipt.resource_id, include_content=False)
            if item is None:
                raise c_exp.AttachmentNotFoundError()
            return item
        ActivityRepository(self.ctx.session).record(
            user_id, self.ctx.scope.team_id, "task.attachment", task_id=task_id, size=len(content)
        )
        return await self.repo.save(
            TaskAttachment(task_id=task_id, user_id=user_id, name=name, content=content), receipt
        )
