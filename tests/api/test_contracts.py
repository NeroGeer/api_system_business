import pytest
from pydantic import ValidationError

from src.main import app
from src.scheme.schemas_task import (
    CommentCreateSchema,
    CommentSchema,
    UpdateTaskCommentSchema,
    UpdateTaskExecutorSchema,
    UpdateTaskStageSchema,
    WorkflowNoteRead,
)
from src.scheme.schemas_task_stage import StageOrderRequest
from src.scheme.schemas_team import TeamConfigUpdate


@pytest.mark.parametrize("text", ["", "  ", "x" * 2001])
def test_bad_comment_text(text):
    with pytest.raises(ValidationError):
        UpdateTaskCommentSchema(latest_comment=text)
    with pytest.raises(ValidationError):
        UpdateTaskStageSchema(stage_id=2, return_reason=text)
    with pytest.raises(ValidationError):
        UpdateTaskExecutorSchema(executor_user_id=None, return_reason=text)


@pytest.mark.parametrize("ids", [[1, 1], [True, 2], [0, 3], [1]])
def test_bad_stage_ids(ids):
    with pytest.raises(ValidationError):
        StageOrderRequest(expected_stage_ids=[1, 2], stage_ids=ids)


def test_chat_contract_is_unchanged():
    assert set(CommentSchema.model_fields) == {"id", "task_id", "user_id", "text", "created_at"}
    # Original chat schema has no new note length/extra constraints.
    assert CommentCreateSchema(text="x" * 2001).text == "x" * 2001
    assert "kind" in WorkflowNoteRead.model_fields


def test_openapi_contract():
    paths = app.openapi()["paths"]
    assert "put" in paths["/api/teams/{team_id}/stage/order"]
    assert "get" in paths["/api/teams/{team_id}/config"]
    assert "patch" in paths["/api/teams/{team_id}/config"]
    assert "post" in paths["/api/teams/{team_id}/tasks/{task_id}/comments"]
    assert "get" in paths["/api/teams/{team_id}/tasks/{task_id}/latest-comments"]
    assert "get" in paths["/api/teams/{team_id}/tasks/{task_id}/return-reasons"]
    task_params = paths["/api/teams/{team_id}/tasks"]["get"]["parameters"]
    assert "stage_order" not in {param["name"] for param in task_params}
    assert "slot" not in WorkflowNoteRead.model_fields
    task_properties = app.openapi()["components"]["schemas"]["TaskSchema"]["properties"]
    assert "change_stage_at" in task_properties
    assert {"comments_enabled", "return_reason", "latest_comment"}.isdisjoint(task_properties)


def test_strict_config_flag():
    with pytest.raises(ValidationError):
        TeamConfigUpdate(comments_enabled="false")


@pytest.mark.asyncio
async def test_admin_switch_widget_and_access():
    from types import SimpleNamespace

    from src.admin.view_admin_panel.team_class_admin import TeamConfigAdmin
    from src.main import admin

    view = next(view for view in admin.views if isinstance(view, TeamConfigAdmin))
    form_type = await view.scaffold_form()
    html = str(form_type().enabled())
    assert 'role="switch"' in html
    assert "form-switch" in html
    assert 'type="checkbox"' in html
    assert not view.can_create and not view.can_delete
    assert view.is_accessible(SimpleNamespace(state=SimpleNamespace(is_global_admin=True)))
    assert not view.is_accessible(SimpleNamespace(state=SimpleNamespace(is_global_admin=False)))
