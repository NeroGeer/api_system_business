from pathlib import Path

import asyncpg
import pytest
from sqlalchemy import text

from src.database.team_config import seed_team_config

MIGRATION = Path(__file__).resolve().parents[1] / "migrations/001_note_history.sql"


async def execute_migration(engine, migration=MIGRATION):
    async with engine.connect() as conn:
        raw = await conn.get_raw_connection()
        try:
            await raw.driver_connection.execute(migration.read_text())
        except Exception:
            # The SQL script has an explicit BEGIN; clear a failed transaction
            # before returning its connection to the pool.
            await raw.driver_connection.execute("ROLLBACK")
            raise
    async with engine.begin() as conn:
        await seed_team_config(conn)


async def chat_snapshot(conn):
    columns = (
        await conn.execute(
            text("""
        SELECT column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema=current_schema() AND table_name='task_comments'
        ORDER BY ordinal_position
    """)
        )
    ).all()
    constraints = (
        await conn.execute(
            text("""
        SELECT conname, pg_get_constraintdef(oid)
        FROM pg_constraint WHERE conrelid='task_comments'::regclass
        ORDER BY conname
    """)
        )
    ).all()
    indexes = (
        await conn.execute(
            text("""
        SELECT indexname, indexdef FROM pg_indexes
        WHERE schemaname=current_schema() AND tablename='task_comments'
        ORDER BY indexname
    """)
        )
    ).all()
    rows = (await conn.execute(text("SELECT * FROM task_comments ORDER BY id"))).all()
    return columns, constraints, indexes, rows


@pytest.mark.asyncio
async def test_legacy_migration_preserves_chat_schema_and_every_message(database):
    _, engine = database
    async with engine.begin() as conn:
        # Reconstruct the relevant original schema from current metadata.
        await conn.execute(text("DROP TABLE task_workflow_notes"))
        await conn.execute(text("DROP TABLE team_configs"))
        await conn.execute(text("ALTER TABLE tasks ADD COLUMN latest_comment varchar(2000)"))
        await conn.execute(text("ALTER TABLE tasks ADD COLUMN return_reason varchar(2000)"))
        await conn.execute(text("ALTER TABLE tasks ALTER COLUMN change_stage_at DROP NOT NULL"))
        user = await conn.scalar(
            text("""
            INSERT INTO users (email, hashed_password, is_active)
            VALUES ('legacy@example.test', 'unused', true) RETURNING id
        """)
        )
        team = await conn.scalar(
            text("""
            INSERT INTO teams(name, invite_code) VALUES('Legacy', 'legacy-code')
            RETURNING id
        """)
        )
        stage = await conn.scalar(
            text("""
            INSERT INTO team_task_stages(team_id, name, stage_type, position)
            VALUES (:team, 'Open', 'OPEN', 0) RETURNING id
        """),
            {"team": team},
        )
        task = await conn.scalar(
            text("""
            INSERT INTO tasks(team_id, stage_id, title, description, deadline,
                              created_at, change_stage_at, latest_comment, return_reason)
            VALUES (:team, :stage, 'Legacy', 'Legacy', '2030-01-01Z',
                    '2026-01-01Z', '2026-03-01Z', 'snapshot comment', 'snapshot reason')
            RETURNING id
        """),
            {"team": team, "stage": stage},
        )
        await conn.execute(
            text("""
            INSERT INTO task_comments(task_id, user_id, text, created_at)
            SELECT :task, :user, 'chat ' || n, '2026-01-01Z'::timestamptz + n * interval '1 day'
            FROM generate_series(1, 7) n
        """),
            {"task": task, "user": user},
        )
        await conn.execute(
            text("""
            INSERT INTO task_stage_events(task_id, payload)
            VALUES (:task, '{"changed_at": "2026-02-01T10:00:00+00:00"}'::jsonb)
        """),
            {"task": task},
        )
        before = await chat_snapshot(conn)

    for _ in range(2):
        await execute_migration(engine)

    async with engine.connect() as conn:
        assert await chat_snapshot(conn) == before
        rows = (
            await conn.execute(
                text("""
            SELECT kind, text, user_id FROM task_workflow_notes
            WHERE task_id=:task ORDER BY created_at DESC, id DESC
        """),
                {"task": task},
            )
        ).all()
        assert rows == [
            ("return_reason", "snapshot reason", None),
            ("latest_comment", "snapshot comment", None),
        ]
        assert (
            await conn.scalar(
                text("SELECT enabled FROM team_configs WHERE team_id=:team"), {"team": team}
            )
            is True
        )
        changed = await conn.scalar(
            text("SELECT change_stage_at FROM tasks WHERE id=:task"), {"task": task}
        )
        assert changed.isoformat() == "2026-02-01T10:00:00+00:00"
    async with engine.begin() as conn:
        await conn.execute(
            text("""
            INSERT INTO task_workflow_notes(task_id, user_id, kind, text, created_at)
            SELECT :task, :user, 'latest_comment', 'existing note ' || n,
                   '2026-04-01Z'::timestamptz + n * interval '1 day'
            FROM generate_series(1, 5) n
        """),
            {"task": task, "user": user},
        )
    await execute_migration(engine)
    async with engine.begin() as conn:
        assert await chat_snapshot(conn) == before
        assert await conn.scalar(text("SELECT count(*) FROM task_workflow_notes")) == 7
        await conn.execute(text("DELETE FROM users WHERE id=:user"), {"user": user})
        assert (
            await conn.scalar(
                text("SELECT count(*) FROM task_workflow_notes WHERE user_id IS NULL")
            )
            == 7
        )
        await conn.execute(text("DELETE FROM tasks WHERE id=:task"), {"task": task})
        assert await conn.scalar(text("SELECT count(*) FROM task_workflow_notes")) == 0


@pytest.mark.asyncio
async def test_migration_refuses_old_mixed_archive_without_modifying_chat(database):
    _, engine = database
    async with engine.begin() as conn:
        await conn.execute(text("ALTER TABLE task_comments ADD COLUMN kind varchar(13)"))
        before = await chat_snapshot(conn)

    with pytest.raises(asyncpg.RaiseError, match="Mixed task_comments schema"):
        await execute_migration(engine)

    async with engine.connect() as conn:
        assert await chat_snapshot(conn) == before


@pytest.mark.asyncio
async def test_upgrade_preserves_slots_history_and_team_switch(database):
    _, engine = database
    async with engine.begin() as conn:
        await conn.execute(text("DROP TABLE team_configs"))
        await conn.execute(
            text("""CREATE TABLE team_configs (
            team_id integer PRIMARY KEY REFERENCES teams(id) ON DELETE CASCADE,
            comments_enabled boolean NOT NULL DEFAULT true)""")
        )
        await conn.execute(
            text("""ALTER TABLE task_workflow_notes
            ADD COLUMN slot smallint NOT NULL CHECK (slot BETWEEN 1 AND 3),
            ADD UNIQUE(task_id, slot)""")
        )
        team = await conn.scalar(
            text("INSERT INTO teams(name,invite_code) VALUES ('old','old') RETURNING id")
        )
        await conn.execute(text("INSERT INTO team_configs VALUES (:t,false)"), {"t": team})
        stage = await conn.scalar(
            text("""INSERT INTO team_task_stages(team_id,name,stage_type,position)
            VALUES (:t,'Open','OPEN',0) RETURNING id"""),
            {"t": team},
        )
        task = await conn.scalar(
            text("""INSERT INTO tasks(team_id,stage_id,title,description,deadline)
            VALUES (:t,:s,'old','old',now()) RETURNING id"""),
            {"t": team, "s": stage},
        )
        await conn.execute(
            text("""INSERT INTO task_workflow_notes(task_id,slot,kind,text,created_at)
            SELECT :t,n,'return_reason','old '||n,now() FROM generate_series(1,3) n"""),
            {"t": task},
        )
        query = text("SELECT id,task_id,kind,text,created_at FROM task_workflow_notes ORDER BY id")
        before = (await conn.execute(query)).all()
    for _ in range(2):
        await execute_migration(engine)
    async with engine.begin() as conn:
        assert (await conn.execute(query)).all() == before
        assert (
            await conn.scalar(
                text("SELECT enabled FROM team_configs WHERE team_id=:t"), {"t": team}
            )
            is False
        )
        await conn.execute(
            text("""INSERT INTO task_workflow_notes(task_id,kind,text,created_at)
            VALUES (:t,'latest_comment','fourth',now())"""),
            {"t": task},
        )
        assert await conn.scalar(text("SELECT count(*) FROM task_workflow_notes")) == 4


@pytest.mark.asyncio
async def test_pre_slot_table_preserves_full_history(database):
    _, engine = database
    async with engine.begin() as conn:
        await conn.execute(text("DROP TABLE task_workflow_notes"))
        await conn.execute(text("DROP TABLE team_configs"))
        await conn.execute(text("ALTER TABLE tasks ALTER COLUMN change_stage_at DROP NOT NULL"))
    await execute_migration(engine)
    async with engine.begin() as conn:
        await conn.execute(text("DROP TABLE team_configs"))
        await conn.execute(text("""CREATE TABLE team_configs (
            team_id integer PRIMARY KEY REFERENCES teams(id) ON DELETE CASCADE,
            comments_enabled boolean NOT NULL DEFAULT true)"""))
        await conn.execute(text("DROP INDEX ix_workflow_notes_task_kind_created"))
        await conn.execute(text("CREATE INDEX ix_workflow_notes_task_created ON task_workflow_notes(task_id,created_at,id)"))
        team = await conn.scalar(
            text("INSERT INTO teams(name,invite_code) VALUES ('before','before') RETURNING id")
        )
        stage = await conn.scalar(
            text("""INSERT INTO team_task_stages(team_id,name,stage_type,position)
            VALUES (:t,'Open','OPEN',0) RETURNING id"""),
            {"t": team},
        )
        task = await conn.scalar(
            text("""INSERT INTO tasks(team_id,stage_id,title,description,deadline)
            VALUES (:t,:s,'old','old',now()) RETURNING id"""),
            {"t": team, "s": stage},
        )
        await conn.execute(
            text("""INSERT INTO task_workflow_notes(task_id,kind,text,created_at)
            SELECT :t,'latest_comment','old '||n,now() FROM generate_series(1,100) n"""),
            {"t": task},
        )
    await execute_migration(engine)
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM task_workflow_notes")) == 100
