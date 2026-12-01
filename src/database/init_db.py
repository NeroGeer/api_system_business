import asyncio
import os

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.models.model_user import Role, User
from src.models import model_jwt, model_meeting, model_tasks, model_team  # noqa: F401
from src.models.model_base import Base
from src.database.database import engine
from src.database.insert_perm import insert_rbac_data
from src.core.security.hash_password import hash_password


async def initialize_database() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await insert_rbac_data(connection, include_demo_users=True)

    admin_email = os.getenv("BOOTSTRAP_ADMIN_EMAIL")
    admin_password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD")
    if bool(admin_email) != bool(admin_password):
        raise RuntimeError(
            "Set both BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD, or neither"
        )

    if admin_email and admin_password:
        if (
            len(admin_password) < 12
            or len(admin_password.encode("utf-8")) > 72
        ):
            raise RuntimeError("Bootstrap password must contain 12 characters minimum and 72 bytes maximum")
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with session_factory() as session:
            admin_role = await session.get(Role, 1)
            if admin_role is None:
                raise RuntimeError("RBAC admin role was not initialized")
            user = await session.scalar(
                select(User).where(User.email == admin_email)
            )
            if user is None:
                user = User(
                    email=admin_email,
                    hashed_password=hash_password(admin_password),
                    is_active=True,
                    roles=[admin_role],
                )
                session.add(user)
            elif admin_role not in user.roles:
                user.roles.append(admin_role)
            await session.commit()

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(initialize_database())
