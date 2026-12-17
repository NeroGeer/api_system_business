from datetime import datetime
from enum import Enum

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints
from typing import Annotated

from src.scheme.schemas_task_stage import StageSchemaRead

ReturnReason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
TaskCommentText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]


class GradeTask(int, Enum):
    one = 1
    two = 2
    three = 3
    four = 4
    five = 5


class CommentSchema(BaseModel):
    id: int
    task_id: int
    user_id: int
    text: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CommentCreateSchema(BaseModel):
    text: str


class ExecutorSchema(BaseModel):
    id: int
    email: str

    model_config = ConfigDict(from_attributes=True)


class TaskSchema(BaseModel):
    id: int
    team_id: int

    executor_user_id: int | None = None
    executor: ExecutorSchema | None = None

    description: str
    title: str

    latest_comment: str | None = None
    return_reason: str | None = None

    stage: StageSchemaRead
    change_stage_at: datetime

    deadline: datetime | None = None

    grade: GradeTask | None = None
    close_date: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class TaskCreateSchema(BaseModel):
    executor_user_id: int | None = None

    description: str
    title: str

    deadline: AwareDatetime


class UpdateTaskSchema(BaseModel):
    title: str | None = None
    description: str | None = None
    deadline: AwareDatetime | None = None


class UpdateTaskCommentSchema(BaseModel):
    latest_comment: TaskCommentText


class UpdateTaskStageSchema(BaseModel):
    stage_id: int
    return_reason: ReturnReason | None = None
    latest_comment: TaskCommentText | None = None

    grade: GradeTask | None = None


class UpdateTaskExecutorSchema(BaseModel):
    executor_user_id: int | None
    return_reason: ReturnReason | None = None


class OutAVGGradeTaskSchema(BaseModel):
    grade: float


class WorkflowNoteKind(str, Enum):
    LATEST_COMMENT = "latest_comment"
    RETURN_REASON = "return_reason"


class WorkflowNoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: int
    kind: WorkflowNoteKind
    text: str
    created_at: datetime
    user_id: int | None
