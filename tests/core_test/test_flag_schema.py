import pytest
from pydantic import ValidationError
from src.scheme.schemas_task_stage import TransitionReplaceRequest

EDGE = dict(from_stage_id=1, to_stage_id=2, requires_privilege=False)


def test_valid():
    assert TransitionReplaceRequest(transitions=[EDGE]).model_dump() == {
        'transitions': [EDGE]
    }


@pytest.mark.parametrize('items', [[EDGE, EDGE], [dict(EDGE, to_stage_id=1)],
                                  [dict(EDGE, requires_privilege='false')],
                                  [dict(EDGE, from_stage_id=0)],
                                  [{'from_stage_id': 1, 'to_stage_id': 2}]])
def test_invalid(items):
    with pytest.raises(ValidationError):
        TransitionReplaceRequest(transitions=items)


def test_empty_explicit():
    assert TransitionReplaceRequest(transitions=[]).transitions == []
    with pytest.raises(ValidationError):
        TransitionReplaceRequest()
