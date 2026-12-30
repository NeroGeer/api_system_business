from datetime import datetime
from enum import Enum

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from typing import Annotated, Literal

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

    stage: StageSchemaRead
    relative_position: str
    position: int
    is_favorite: bool
    is_team_favorite: bool
    change_stage_at: datetime

    deadline: datetime | None = None

    grade: GradeTask | None = None
    close_date: datetime | None = None

    model_config = ConfigDict(from_attributes=True)

    @field_validator("relative_position", mode="before")
    @classmethod
    def serialize_rank(cls, value):
        return str(value) if isinstance(value, int) else value


class TaskColumnSchema(BaseModel):
    stage_id: int
    items: list[TaskSchema]
    total_count: int
    next_cursor: str | None


class BoardPermissions(BaseModel):
    can_move_tasks: bool
    can_manage_team_favorites: bool


class TaskBoardSchema(BaseModel):
    columns: list[TaskColumnSchema]


class TaskCreateSchema(BaseModel):
    latest_comment: TaskCommentText | None = None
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


class TaskPlacement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_stage_id: Annotated[int, Field(strict=True, gt=0, le=2147483647)] | None = None
    before_task_id: Annotated[int, Field(strict=True, gt=0, le=2147483647)] | None = None
    after_task_id: Annotated[int, Field(strict=True, gt=0, le=2147483647)] | None = None
    position: Literal["start", "end"] | Annotated[int, Field(strict=True, ge=1, le=2147483647)] | None = None

    def placement_count(self) -> int:
        return sum(value is not None for value in (self.before_task_id, self.after_task_id, self.position))

    @model_validator(mode="after")
    def validate_placement(self):
        if self.placement_count() != 1:
            raise ValueError("Exactly one placement is required")
        return self


class UpdateTaskStageSchema(TaskPlacement):
    stage_id: int
    return_reason: ReturnReason | None = None
    latest_comment: TaskCommentText | None = None

    grade: GradeTask | None = None

    @model_validator(mode="after")
    def validate_placement(self):
        # Older status actions do not specify a placement; insert at start.
        explicit = self.model_fields_set & {"before_task_id", "after_task_id", "position"}
        if explicit and self.placement_count() != 1:
            raise ValueError("Exactly one placement is required when specifying a placement")
        return self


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


class ActivityRead(BaseModel):
    id: int
    team_id: int
    author_id: int
    task_id: int | None
    recipient_id: int | None
    action: str
    details: dict
    created_at: datetime


class WorkloadRead(BaseModel):
    executor_user_id: int | None
    active: int
    overdue_deadline: int


class WorkloadData(BaseModel):
    executor_user_id: int | None = None
    overdue_deadline: bool | None = None


class AttachmentRead(BaseModel):
    id: int
    task_id: int
    user_id: int
    name: str
    created_at: datetime


class FavoriteScope(str, Enum):
    personal = "personal"
    team = "team"
