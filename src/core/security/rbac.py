from typing import Iterable

from src.logger.logger import logger
from src.models.model_user import User
from src.scheme.schemas_user import UserRole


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
    """
    Checks whether a user has a specific permission via assigned roles.

    Args:
        user (User): The user object.
        permission (str): Permission name to check.

    Returns:
        bool: True if permission is found, otherwise False.
    """
    return any(
        perm.name == permission
        for role in user.roles
        for perm in role.permissions
    )
