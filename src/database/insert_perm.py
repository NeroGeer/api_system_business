from sqlalchemy import text, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

import src.models.model_user as md
from src.core.security.rbac import BOARD_PERMISSIONS, admin_key
from src.database.config import settings


def get_roles_data():
    return [
        {"id": 1, "name": "admin"},
        {"id": settings.app.default_role_id, "name": settings.app.base_user_role_name},
    ]


permissions_data = [{"id": 1, "name": "admin.panel.access"}]
role_permissions_data = [{"role_id": 1, "permission_id": 1}]


async def seed_board_permissions(conn):
    # Only new permission records receive defaults. Preserve explicit revocations.
    created = await conn.scalars(
        pg_insert(md.Permission)
        .values([{"name": admin_key(key)} for key in BOARD_PERMISSIONS])
        .on_conflict_do_nothing(index_elements=[md.Permission.name])
        .returning(md.Permission.id)
    )
    grants = [
        {"role_id": 1, "permission_id": permission_id}
        for permission_id in created
    ]
    if grants:
        await conn.execute(pg_insert(md.role_permissions).values(grants).on_conflict_do_nothing())


async def insert_rbac_data(conn):
    await conn.execute(
        pg_insert(md.Role).values(get_roles_data()).on_conflict_do_nothing()
    )
    await conn.execute(
        pg_insert(md.Permission).values(permissions_data).on_conflict_do_nothing()
    )
    for model, records in ((md.Role, get_roles_data()), (md.Permission, permissions_data)):
        expected = {item["id"]: item["name"] for item in records}
        rows = await conn.execute(select(model.id, model.name).where(model.id.in_(expected)))
        if dict(rows.all()) != expected:
            raise RuntimeError(f"Existing {model.__tablename__} conflict with RBAC seed ids")

    await conn.execute(
        pg_insert(md.role_permissions).values(role_permissions_data).on_conflict_do_nothing()
    )

    # Fixed RBAC ids bypass PostgreSQL sequence defaults on the first install.
    for table in ("roles", "permissions"):
        await conn.execute(text(
            f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
            f"GREATEST((SELECT max(id) FROM {table}), (SELECT last_value FROM {table}_id_seq)))"
        ))
    await seed_board_permissions(conn)
