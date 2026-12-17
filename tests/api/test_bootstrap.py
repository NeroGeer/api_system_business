import pytest
from sqlalchemy import select

from src.database import init_db
from src.models.model_user import User


@pytest.mark.asyncio
async def test_bootstrap_does_not_create_demo_accounts_by_default(database, monkeypatch):
    sessions, engine = database
    monkeypatch.setattr(init_db, "engine", engine)
    monkeypatch.delenv("BOOTSTRAP_DEMO_USERS", raising=False)
    monkeypatch.delenv("BOOTSTRAP_ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("BOOTSTRAP_ADMIN_PASSWORD", raising=False)
    await init_db.initialize_database()
    async with sessions() as session:
        assert (await session.scalars(select(User))).all() == []
