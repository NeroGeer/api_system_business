from pydantic import BaseModel, ConfigDict, Field, field_validator
from enum import Enum
from typing import Annotated


class StageType(str, Enum):
    """Structural role of a stage. Names are user-editable; types are not."""
    OPEN = "OPEN"
    MIDDLE = "MIDDLE"
    END = "END"


class StageSchemaRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    type: StageType = Field(validation_alias="stage_type")
    name: str
    position: int

    @classmethod
    def from_orm_stage(cls, stage):
        return cls(
            id=stage.id,
            type=stage.stage_type,
            name=stage.name,
            position=stage.position,
        )


class StageSchema(BaseModel):
    team_id: int
    stages: list[StageSchemaRead]


class StageCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    position: int | None = Field(default=None, ge=1)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Stage name cannot be empty")
        return value


class StageMove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    position: int = Field(ge=1, strict=True)


class StageOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_stage_ids: list[Annotated[int, Field(gt=0, strict=True)]] = Field(min_length=2)
    stage_ids: list[Annotated[int, Field(gt=0, strict=True)]] = Field(min_length=2)

    @field_validator("expected_stage_ids", "stage_ids")
    @classmethod
    def validate_unique_ids(cls, values: list[int]) -> list[int]:
        if len(set(values)) != len(values):
            raise ValueError("Stage IDs must be unique")
        return values


class UpdateStageRename(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Stage name cannot be empty")
        return value


class TransitionItem(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    from_stage_id: int = Field(gt=0)
    to_stage_id: int = Field(gt=0)
    requires_privilege: bool = Field(strict=True)


class TransitionReplaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transitions: list[TransitionItem]

    @field_validator("transitions")
    @classmethod
    def validate_edges(cls, items: list[TransitionItem]) -> list[TransitionItem]:
        seen: set[tuple[int, int]] = set()
        for item in items:
            pair = (item.from_stage_id, item.to_stage_id)
            if pair[0] == pair[1] or pair in seen:
                raise ValueError("Self transitions and duplicate edges are forbidden")
            seen.add(pair)
        return items


class TransitionsConfigRead(BaseModel):
    team_id: int
    transitions: list[TransitionItem]


class BoardRead(StageSchema):
    is_privileged: bool
    transitions: list[TransitionItem]
