from typing import Iterable

from src.logger.logger import logger
from src.models.model_user import User
from src.scheme.schemas_user import UserRole
from src.exceptions import exceptions as c_exc


TASK_POSITION_UPDATE = "team.task.position.update"
TASK_TEAM_FAVORITE_MANAGE = "team.task.favorite.team.manage"


BOARD_PERMISSIONS = (TASK_POSITION_UPDATE, TASK_TEAM_FAVORITE_MANAGE)


def admin_key(team_key: str) -> str:
    if team_key not in BOARD_PERMISSIONS:
        raise c_exc.PermissionDeniedError()
    return "admin." + team_key.removeprefix("team.")


def has_role(user: User, roles: Iterable[UserRole]) -> bool:
    """
    Checks whether a user has at least one of the required roles.

    Args:
        user (User): The user object with assigned roles.
        roles (Iterable[UserRole]): Collection of roles to check against.

    Returns:
        bool: True if user has at least one matching role, otherwise False.
    """
    user_roles = {role.name for role in user.roles}
    required_roles = {role.value for role in roles}
    logger.debug(
        f"Role check for user_id={user.id}: "
        f"user_roles={sorted(user_roles)}, "
        f"required_roles={sorted(required_roles)}, "
    )
    return bool(user_roles.intersection(required_roles))


def has_permission(user: User, permission: str) -> bool:
    """Only the admin role can supply a global permission."""
    return permission.startswith("admin.") and any(
        perm.name == permission
        for role in user.roles if role.name == UserRole.admin.value
        for perm in role.permissions
    )
