import pytest
from pydantic import ValidationError

from src.scheme.schemas_task_stage import TransitionItem, TransitionReplaceRequest


def test_transition_payload_accepts_api_alias():
    payload = TransitionReplaceRequest.model_validate(
        {"transitions": [{"from_stage_id": 1, "to_stage_id": 2, "requires_privilege": True}]}
    )
    assert payload.transitions[0].from_stage_id == 1
    assert payload.transitions[0].to_stage_id == 2


def test_transition_payload_defaults_to_empty():
    assert TransitionReplaceRequest.model_validate({"transitions": []}).transitions == []


def test_transition_payload_rejects_extra_root_fields():
    with pytest.raises(ValidationError):
        TransitionReplaceRequest.model_validate({"transitions": [], "unexpected": 1})


def test_transition_item_rejects_zero_or_negative_ids():
    with pytest.raises(ValidationError):
        TransitionItem.model_validate({"from_stage_id": -1, "to_stage_id": 2, "requires_privilege": True})
