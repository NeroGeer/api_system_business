from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from src.exceptions.exceptions import InvalidWorkflowStructureError
from src.scheme.schemas_task_stage import (
    StageCreate,
    StageType,
    TransitionItem,
    TransitionReplaceRequest,
)
from src.services.task_stage_services import StageManagementService


def stage(stage_id: int, stage_type: StageType, position: int):
    return SimpleNamespace(id=stage_id, stage_type=stage_type, position=position)


def test_validate_workflow_with_open_middle_end():
    stages = [
        stage(1, StageType.OPEN, 0),
        stage(2, StageType.MIDDLE, 1),
        stage(3, StageType.END, 2),
    ]
    StageManagementService.validate_structure(stages)


@pytest.mark.parametrize(
    "stages",
    [
        [],
        [stage(1, StageType.OPEN, 0)],
        [stage(1, StageType.MIDDLE, 0), stage(2, StageType.END, 1)],
        [stage(1, StageType.OPEN, 0), stage(2, StageType.OPEN, 1), stage(3, StageType.END, 2)],
        [stage(1, StageType.OPEN, 0), stage(2, StageType.END, 1), stage(3, StageType.END, 2)],
        [stage(1, StageType.OPEN, 0), stage(2, StageType.MIDDLE, 2), stage(3, StageType.END, 2)],
        [stage(1, StageType.OPEN, 1), stage(2, StageType.END, 2)],
    ],
)
def test_validate_workflow_rejects_invalid_structure(stages):
    with pytest.raises(InvalidWorkflowStructureError):
        StageManagementService.validate_structure(stages)


def test_stage_create_trims_name_and_accepts_position():
    value = StageCreate(name="  In progress  ", position=1)
    assert value.name == "In progress"
    assert value.position == 1


@pytest.mark.parametrize("name", ["", "   "])
def test_stage_create_rejects_empty_name(name):
    with pytest.raises(ValidationError):
        StageCreate(name=name)


def test_transition_item_uses_api_from_alias():
    item = TransitionItem.model_validate({"from_stage_id": 10, "to_stage_id": 20, "requires_privilege": True})
    assert item.from_stage_id == 10
    assert item.to_stage_id == 20
    assert item.model_dump(by_alias=True) == {"from_stage_id": 10, "to_stage_id": 20, "requires_privilege": True}


def test_transition_item_rejects_non_positive_ids_and_extra_fields():
    with pytest.raises(ValidationError):
        TransitionItem.model_validate({"from_stage_id": 0, "to_stage_id": 2, "requires_privilege": True})
    with pytest.raises(ValidationError):
        TransitionItem.model_validate({"from_stage_id": 1, "to_stage_id": 2, "extra": True, "requires_privilege": True})


def test_transition_replace_defaults_to_empty_list():
    assert TransitionReplaceRequest(transitions=[]).transitions == []


def test_stage_schema_maps_sqlalchemy_stage_type_attribute():
    from src.scheme.schemas_task_stage import StageSchemaRead

    value = StageSchemaRead.model_validate(
        SimpleNamespace(id=4, stage_type=StageType.MIDDLE, name="Doing", position=1)
    )
    assert value.type == StageType.MIDDLE


def test_issue_6_stage_schema_reads_orm_stage_type_alias():
    from src.scheme.schemas_task_stage import StageSchemaRead

    orm_stage = SimpleNamespace(
        id=15, stage_type=StageType.MIDDLE, name="Doing", position=1
    )
    parsed = StageSchemaRead.model_validate(orm_stage)
    assert parsed.id == 15
    assert parsed.type == StageType.MIDDLE
