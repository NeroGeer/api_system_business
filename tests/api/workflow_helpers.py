from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from jose import jwt
from sqlalchemy import func, select

from src.database.config import settings
from src.database.insert_perm import insert_rbac_data
from src.main import app
from src.models.model_jwt import RefreshToken
from src.models.model_tasks import TaskComment, TaskWorkflowNote
from src.models.model_team import Team, TeamMember
from src.models.model_user import Role, User
from src.repositories.team_repository import TeamRepository
from src.scheme.schemas_team import TeamRole

pytestmark = pytest.mark.asyncio


def headers(user_id):
    token = jwt.encode(
        {"sid": user_id, "sub": str(user_id), "type": "access", "exp": datetime.now(UTC) + timedelta(hours=1)},
        settings.jwt.secret_key,
        algorithm=settings.jwt.algorithm,
    )
    return {"Authorization": f"Bearer {token}"}


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


@pytest_asyncio.fixture
async def workflow(database):
    sessions, engine = database
    async with engine.begin() as conn:
        await insert_rbac_data(conn)
    async with sessions() as session:
        admin_role = await session.get(Role, 1)
        user_role = await session.get(Role, settings.app.default_role_id)
        admin, manager, employee, other, outsider = [
            User(
                email=f"{name}@example.test",
                hashed_password="unused",
                is_active=True,
                roles=[admin_role if name == "admin" else user_role],
            )
            for name in ("admin", "manager", "employee", "other", "outsider")
        ]
        session.add_all([admin, manager, employee, other, outsider])
        await session.commit()
        for user in (admin, manager, employee, other, outsider):
            session.add(RefreshToken(id=user.id, user_id=user.id, token=uuid4().hex,
                                     expires_at=datetime.now(UTC) + timedelta(hours=1)))
        await session.commit()
        team = await TeamRepository(session).create(
            Team(name="Test team", invite_code=str(uuid4()))
        )
        other_team = await TeamRepository(session).create(
            Team(name="Other team", invite_code=str(uuid4()))
        )
        session.add_all(
            [
                TeamMember(team_id=team.id, user_id=manager.id, role=TeamRole.manager),
                TeamMember(team_id=team.id, user_id=employee.id, role=TeamRole.employee),
                TeamMember(team_id=team.id, user_id=other.id, role=TeamRole.employee),
            ]
        )
        await session.commit()
        ids = SimpleNamespace(
            team=team.id,
            other_team=other_team.id,
            admin=admin.id,
            manager=manager.id,
            employee=employee.id,
            other=other.id,
            outsider=outsider.id,
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        base = f"/api/v1/teams/{ids.team}"
        admin_headers = headers(ids.admin)
        for name in ("Work", "Review", "Testing"):
            ok(
                await client.post(
                    f"{base}/stage/create-stage", headers=admin_headers, json={"name": name}
                ),
                201,
            )
        stages = ok(await client.get(f"{base}/stage", headers=admin_headers))["stages"]
        edges = [
            {"from_stage_id": a["id"], "to_stage_id": b["id"], "requires_privilege": False}
            for a in stages
            for b in stages
            if a["id"] != b["id"]
        ]
        ok(
            await client.put(
                f"{base}/stage/transitions", headers=admin_headers, json={"transitions": edges}
            )
        )
        yield SimpleNamespace(
            client=client,
            ids=ids,
            base=base,
            stages=stages,
            sessions=sessions,
            admin=admin_headers,
            manager=headers(ids.manager),
            employee=headers(ids.employee),
            other=headers(ids.other),
            outsider=headers(ids.outsider),
        )


async def new_task(w, *, assigned=True, comment=None):
    data = {"title": "Task", "description": "Description", "deadline": "2030-01-01T10:00:00Z"}
    if assigned:
        data["executor_user_id"] = w.ids.employee
    if comment is not None:
        data["latest_comment"] = comment
    return ok(await w.client.post(f"{w.base}/tasks/create-task", headers=w.admin, json=data), 201)


async def stage(w, task_id, stage_id, *, headers_=None, **data):
    return await w.client.patch(
        f"{w.base}/tasks/update-task/{task_id}/status",
        headers=headers_ or w.employee,
        json={"stage_id": stage_id, **data},
    )


async def count_rows(w, model, task_id):
    async with w.sessions() as session:
        return await session.scalar(
            select(func.count()).select_from(model).where(model.task_id == task_id)
        )


async def count_notes(w, task_id):
    return await count_rows(w, TaskWorkflowNote, task_id)


async def count_comments(w, task_id):
    return await count_rows(w, TaskComment, task_id)


def task_path(w, task_id):
    return f"{w.base}/tasks/{task_id}"


async def note(w, task_id, value, headers_=None):
    return await w.client.patch(
        f"{w.base}/tasks/update-task/{task_id}/latest-comment",
        headers=headers_ or w.employee,
        json={"latest_comment": value},
    )


async def latest_history(w, task_id, headers_=None):
    return await w.client.get(
        f"{task_path(w, task_id)}/latest-comments", headers=headers_ or w.employee
    )


async def return_history(w, task_id, headers_=None):
    return await w.client.get(
        f"{task_path(w, task_id)}/return-reasons", headers=headers_ or w.employee
    )
