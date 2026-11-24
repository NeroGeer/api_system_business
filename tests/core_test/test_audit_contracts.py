from datetime import date

import pytest
from pydantic import ValidationError

from src.exceptions.exceptions import InvalidTimeRangeError
from src.scheme.schemas_meeting import MeetingCreateSchema
from src.scheme.schemas_task import TaskCreateSchema, UpdateTaskExecutorSchema
from src.scheme.schemas_user import CreateUserScheme, UpdateUserScheme
from src.utils.utils import make_date_range


@pytest.mark.parametrize("deadline", [None, "2026-12-01T12:00:00"])
def test_task_deadline_requires_timezone(deadline):
    with pytest.raises(ValidationError):
        TaskCreateSchema(title="Task", description="Test", deadline=deadline)


def test_missing_deadline_rejected():
    with pytest.raises(ValidationError):
        TaskCreateSchema(title="Task", description="Test")


def test_executor_patch_requires_explicit_value():
    with pytest.raises(ValidationError):
        UpdateTaskExecutorSchema()
    assert UpdateTaskExecutorSchema(executor_user_id=None).executor_user_id is None


def test_meeting_rejects_naive_datetime():
    with pytest.raises(ValidationError):
        MeetingCreateSchema(
            title="Meeting", description="Test",
            start_time="2026-12-01T12:00:00",
            end_time="2026-12-01T13:00:00Z",
        )


def test_bcrypt_byte_limit():
    with pytest.raises(ValidationError):
        CreateUserScheme(email="user@example.com", password="Aa1!" + "я" * 35)


def test_null_password_rejected():
    with pytest.raises(ValidationError):
        UpdateUserScheme(password=None)


@pytest.mark.asyncio
async def test_reversed_date_range_rejected():
    with pytest.raises(InvalidTimeRangeError):
        await make_date_range(date(2026, 12, 2), date(2026, 12, 1))


def test_history_has_task_foreign_key():
    from src.models.model_tasks import TaskStageEvent

    column = TaskStageEvent.__table__.c.task_id
    foreign_key = next(iter(column.foreign_keys))
    assert foreign_key.target_fullname == "tasks.id"
    assert foreign_key.ondelete == "CASCADE"
    assert not TaskStageEvent.__table__.c.payload.nullable
