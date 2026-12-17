"""Initial server switches. Existing administrator choices survive reinitialization."""

from sqlalchemy import literal, select, true
from sqlalchemy.dialects.postgresql import insert

from src.models.model_team import Team, TeamConfig

WORKFLOW_NOTES = "task.workflow_notes"
DEFAULT_FLAGS = {WORKFLOW_NOTES: True}


async def seed_team_config(connection):
    for name, enabled in DEFAULT_FLAGS.items():
        await connection.execute(
            insert(TeamConfig).values(name=name, enabled=enabled).on_conflict_do_nothing()
        )
        await connection.execute(
            insert(TeamConfig)
            .from_select(
                ["team_id", "name", "enabled"],
                select(Team.id, literal(name), true()),
            )
            .on_conflict_do_nothing()
        )
