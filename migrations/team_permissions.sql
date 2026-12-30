CREATE TABLE IF NOT EXISTS team_permissions (
    id serial PRIMARY KEY,
    team_id integer NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    user_id integer,
    role varchar(16),
    name varchar(64) NOT NULL,
    enabled boolean NOT NULL,
    FOREIGN KEY (user_id, team_id) REFERENCES team_members(user_id, team_id) ON DELETE CASCADE,
    CHECK ((user_id IS NULL) <> (role IS NULL)),
    CHECK (role IN ('manager','employee')),
    CHECK (name IN ('team.task.position.update','team.task.favorite.team.manage')),
    CONSTRAINT uq_team_role_permission UNIQUE (team_id, role, name),
    CONSTRAINT uq_team_user_permission UNIQUE (team_id, user_id, name)
);

-- Preserve former denials for current memberships. A positive default needs no override.
INSERT INTO team_permissions(team_id,user_id,name,enabled)
SELECT m.team_id, m.user_id, 'team.' || p.name, false
FROM team_members m CROSS JOIN permissions p
WHERE p.name IN ('task.position.update','task.favorite.team.manage')
AND NOT EXISTS (
    SELECT 1 FROM user_roles u JOIN role_permissions r ON u.role_id = r.role_id
    WHERE u.user_id = m.user_id AND r.permission_id = p.id
)
ON CONFLICT DO NOTHING;

-- Existing admin grants and revocations keep their IDs.
DELETE FROM role_permissions WHERE role_id IN (SELECT id FROM roles WHERE name <> 'admin')
AND permission_id IN (SELECT id FROM permissions WHERE name LIKE 'admin.%' OR name IN ('task.position.update','task.favorite.team.manage'));
DELETE FROM permissions WHERE name IN ('user.create','user.view','profile.edit','task.pin');
UPDATE permissions SET name = 'admin.' || name
WHERE name IN ('task.position.update','task.favorite.team.manage');
