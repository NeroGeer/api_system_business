-- Run via psql -1 -v ON_ERROR_STOP=1, with board.sql in the same directory.
CREATE TEMP TABLE former_pins ON COMMIT DROP AS
SELECT id, pinned_position FROM tasks WHERE pinned_position IS NOT NULL AND deleted_at IS NULL;
DROP VIEW board_task_ids;
DROP VIEW task_board_order;
ALTER TABLE tasks DROP COLUMN pinned_position;
\ir board.sql
INSERT INTO task_favorites (task_id) SELECT id FROM former_pins;
