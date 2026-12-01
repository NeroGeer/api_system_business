from pydantic import AwareDatetime
from enum import Enum

from pydantic import BaseModel, ConfigDict

from src.scheme.schemas_task_stage import StageSchemaRead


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
    created_at: AwareDatetime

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

    stage: StageSchemaRead

    deadline: AwareDatetime | None = None

    grade: GradeTask | None = None
    close_date: AwareDatetime | None = None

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


class UpdateTaskStageSchema(BaseModel):
    stage_id: int

    grade: GradeTask | None = None


class UpdateTaskExecutorSchema(BaseModel):
    executor_user_id: int | None


class OutAVGGradeTaskSchema(BaseModel):
    grade: float
