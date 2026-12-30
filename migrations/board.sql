ALTER TABLE tasks ADD COLUMN relative_position bigint NOT NULL DEFAULT 0;
ALTER TABLE team_task_stages ADD COLUMN rank_version bigint NOT NULL DEFAULT 0;
WITH ranked AS (
 SELECT id, row_number() OVER (PARTITION BY team_id, stage_id ORDER BY change_stage_at DESC, id DESC) * 1048576 AS rank
 FROM tasks
)
UPDATE tasks SET relative_position = ranked.rank FROM ranked WHERE tasks.id = ranked.id;
CREATE INDEX ix_tasks_stage_rank ON tasks(team_id, stage_id, relative_position, id) WHERE deleted_at IS NULL;
CREATE INDEX ix_tasks_stage_executor_rank ON tasks(team_id, stage_id, executor_user_id, relative_position, id) WHERE deleted_at IS NULL;
CREATE TABLE task_favorites (
 id serial PRIMARY KEY,
 task_id integer NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
 user_id integer REFERENCES users(id) ON DELETE CASCADE,
 created_at timestamptz NOT NULL DEFAULT now(),
 CONSTRAINT uq_personal_favorite UNIQUE(task_id, user_id)
);
CREATE INDEX ix_favorite_inbox ON task_favorites(user_id, created_at, id);
CREATE UNIQUE INDEX uq_team_favorite ON task_favorites(task_id) WHERE user_id IS NULL;
CREATE VIEW task_board_order AS
 SELECT team_id, stage_id, id AS task_id,
 row_number() OVER (PARTITION BY team_id, stage_id ORDER BY relative_position, id) AS position
 FROM tasks WHERE deleted_at IS NULL;
CREATE OR REPLACE VIEW board_task_ids AS
 SELECT s.team_id, s.position, b.task_id
 FROM team_task_stages s JOIN task_board_order b ON b.stage_id=s.id AND b.team_id=s.team_id
 WHERE s.deleted_at IS NULL AND b.position <= 10;
