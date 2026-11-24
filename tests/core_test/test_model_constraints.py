from src.models.model_tasks import Task, TeamStageTransition, TeamTaskStage
from src.models.model_user import role_permissions, user_roles


def test_task_has_composite_same_team_stage_foreign_key():
    foreign_keys = [
        constraint for constraint in Task.__table__.constraints
        if constraint.__class__.__name__ == "ForeignKeyConstraint"
    ]
    assert any(
        [column.name for column in constraint.columns] == ["team_id", "stage_id"]
        and [element.target_fullname for element in constraint.elements]
        == ["team_task_stages.team_id", "team_task_stages.id"]
        for constraint in foreign_keys
    )


def test_stage_transition_rejects_self_transition_at_database_level():
    checks = [str(item.sqltext) for item in TeamStageTransition.__table__.constraints
              if item.__class__.__name__ == "CheckConstraint"]
    assert any("from_stage_id" in value and "to_stage_id" in value for value in checks)


def test_user_role_association_tables_have_composite_primary_keys():
    assert {column.name for column in user_roles.primary_key.columns} == {"user_id", "role_id"}
    assert {column.name for column in role_permissions.primary_key.columns} == {"role_id", "permission_id"}


def test_stage_position_has_non_negative_check():
    checks = [str(item.sqltext) for item in TeamTaskStage.__table__.constraints
              if item.__class__.__name__ == "CheckConstraint"]
    assert any("position >= 0" in value for value in checks)
