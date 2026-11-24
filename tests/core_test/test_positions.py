import pytest
from pydantic import ValidationError

from src.scheme.schemas_task_stage import StageCreate


def test_middle_stage_position_must_be_after_open():
    assert StageCreate(name="Review", position=1).position == 1


@pytest.mark.parametrize("position", [0, -1])
def test_middle_stage_rejects_non_positive_position(position):
    with pytest.raises(ValidationError):
        StageCreate(name="Review", position=position)


def test_middle_stage_position_can_be_omitted_for_append_before_end():
    assert StageCreate(name="Review").position is None
