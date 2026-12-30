from starlette.concurrency import run_in_threadpool

from src.core.security import hash_password as hsp
from src.database.config import settings
from src.exceptions import exceptions as c_exp
from src.logger.logger import logger
from src.models.model_user import User
from src.scheme.schemas_user import CreateUserScheme, UpdateUserScheme
from src.core.security.idempotency_service import claim


class UserService:
    def __init__(self, repo, context=None):
        self.repo = repo
        self.ctx = context

    async def profile(self):
        user = self.ctx.current_user
        memberships = await self.repo.memberships(user.id, self.ctx.pagination)
        return dict(id=user.id, email=user.email, roles=user.roles, team_memberships=memberships)

    async def get_user_id(self, user_id: int):
        result = await self.repo.get(user_id)
        if result is None:
            raise c_exp.UserNotFoundError()
        return result

    async def get_user(self, email: str):
        result = await self.repo.get_by_email(email)
        if result is None:
            raise c_exp.UserNotFoundError()
        return result

    async def login(self, form):
        user = await self.repo.get_by_email(form.username)
        if (
            not user
            or not user.is_active
            or not await run_in_threadpool(hsp.verify_password, form.password, user.hashed_password)
        ):
            raise c_exp.InvalidCredentialsError()

        return user

    async def create_user(self, data: CreateUserScheme, key: str | None = None) -> User:
        if key:
            await claim(self.repo.session, key, ("register", data.email.casefold()))
        if await self.repo.get_by_email(data.email) is not None:
            raise c_exp.UserAlreadyExistsError()

        hashed_password = await run_in_threadpool(hsp.hash_password, data.password)

        role = await self.repo.get_default_role(settings.app.default_role_id)
        if role is None or role.name != settings.app.base_user_role_name:
            raise c_exp.ConfigurationError(
                "Default user role is missing; initialize RBAC reference data first"
            )

        user = User(
            **data.model_dump(exclude={"password", "roles"}),
            hashed_password=hashed_password,
            roles=[role],
        )

        return await self.repo.create(user)

    async def update_user(self, data: UpdateUserScheme) -> dict:

        user = self.ctx.current_user
        logger.info(f"Update User_id: {user.id}")
        update_data = data.model_dump(exclude_unset=True)

        if not update_data or any(value is None for value in update_data.values()):
            raise c_exp.EmptyDataError()

        if "email" in update_data:
            existing = await self.repo.get_by_email(update_data["email"])
            if existing is not None and existing.id != user.id:
                raise c_exp.UserAlreadyExistsError()
            user.email = update_data["email"]

        if "password" in update_data:
            user.hashed_password = await run_in_threadpool(hsp.hash_password, update_data["password"])
            await self.repo.revoke_sessions(user.id)

        await self.repo.update(user)
        return await self.profile()

    async def delete_user(self):
        logger.warning(f"Deleting user: id={self.ctx.current_user.id}")
        user = await self.repo.get(self.ctx.current_user.id)
        if not user:
            raise c_exp.UserNotFoundError()

        if await self.repo.has_user_tasks(user_id=user.id):
            logger.warning(
                "User deletion blocked due to related tasks: user_id=%s",
                user.id,
            )
            raise c_exp.TaskStatusError("User has assigned or closed tasks")

        await self.repo.delete(self.ctx.current_user)
        return {"message": "User deleted successfully"}
