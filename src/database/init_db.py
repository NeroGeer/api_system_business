import argparse
import asyncio
import os

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.core.security.hash_password import hash_password
from src.database.database import engine
from src.database.insert_perm import insert_rbac_data
from src.database.team_config import seed_team_config
from src.models import model_jwt, model_meeting, model_tasks, model_team  # noqa: F401
from src.models.model_base import Base
from src.models.model_user import Role, User


async def initialize_database() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await seed_team_config(connection)
        demo_users = os.getenv("BOOTSTRAP_DEMO_USERS", "false").lower() == "true"
        await insert_rbac_data(connection, include_demo_users=demo_users)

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


async def initialize_flags() -> None:
    try:
        async with engine.begin() as connection:
            await seed_team_config(connection)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--flags-only", action="store_true", help="Seed missing team flags only")
    args = parser.parse_args()
    asyncio.run(initialize_flags() if args.flags_only else initialize_database())
