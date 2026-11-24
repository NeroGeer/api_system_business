from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

import src.models.model_user as md
from src.core.security.hash_password import hash_password
from src.database.config import settings


def get_roles_data():
    return [
        {"id": 1, "name": "admin"},
        {"id": 2, "name": settings.app.base_user_role_name},
    ]


permissions_data = [
    {"id": 1, "name": "admin.panel.access"},
    {"id": 2, "name": "user.create"},
    {"id": 3, "name": "user.view"},
    {"id": 4, "name": "profile.edit"},
]

role_permissions_data = [
    # admin → 2 permissions
    {"role_id": 1, "permission_id": 1},  # admin.panel.access
    {"role_id": 1, "permission_id": 2},  # user.create
    # user → 2 permissions
    {"role_id": 2, "permission_id": 3},  # user.view
    {"role_id": 2, "permission_id": 4},  # profile.edit
]


def get_users_data():
    return [
        {
            "email": "admin@test.com",
            "hashed_password": hash_password("admin123"),
            "is_active": True,
        },
        {
            "email": "user@test.com",
            "hashed_password": hash_password("user123"),
            "is_active": True,
        },
    ]


async def insert_rbac_data(conn, *, include_demo_users: bool = False):
    """Create RBAC reference data; optionally add fixed test/demo accounts."""
    await conn.execute(
        pg_insert(md.Role).values(get_roles_data()).on_conflict_do_nothing()
    )
    await conn.execute(
        pg_insert(md.Permission).values(permissions_data).on_conflict_do_nothing()
    )
    await conn.execute(
        pg_insert(md.role_permissions).values(role_permissions_data).on_conflict_do_nothing()
    )

    if include_demo_users:
        demo_users = get_users_data()
        await conn.execute(
            pg_insert(md.User).values(demo_users).on_conflict_do_nothing()
        )
        result = await conn.execute(
            select(md.User.id, md.User.email).where(
                md.User.email.in_([item["email"] for item in demo_users])
            )
        )
        role_by_email = {
            "admin@test.com": 1,
            "user@test.com": 2,
        }
        assignments = [
            {"user_id": row.id, "role_id": role_by_email[row.email]}
            for row in result
        ]
        if assignments:
            await conn.execute(
                pg_insert(md.user_roles).values(assignments).on_conflict_do_nothing()
            )
