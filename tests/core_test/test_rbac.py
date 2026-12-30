import pytest

from src.core.security.rbac import has_role, has_permission
from src.scheme.schemas_user import UserRole


class DummyRole:
    def __init__(self, name):
        self.name = name


class DummyUser:
    def __init__(self, roles):
        self.id = 1
        self.roles = roles


def test_has_role_true():
    user = DummyUser(roles=[DummyRole("admin")])

    result = has_role(user, [UserRole.admin])

    assert result is True


def test_has_role_false():
    user = DummyUser(roles=[DummyRole("user")])

    assert has_role(user, [UserRole.admin]) is False


def test_has_role_multiple_roles():
    user = DummyUser(roles=[DummyRole("user"), DummyRole("admin")])

    assert has_role(user, [UserRole.admin]) is True


class DummyPermission:
    def __init__(self, name):
        self.name = name


class DummyRoleWithPermissions:
    def __init__(self, permissions, name="admin"):
        self.name = name
        self.permissions = permissions


class DummyUserWithPermissions:
    def __init__(self, roles):
        self.id = 1
        self.roles = roles


def test_has_permission_true():
    user = DummyUserWithPermissions(
        roles=[
            DummyRoleWithPermissions(
                permissions=[DummyPermission("admin.task.position.update")]
            )
        ]
    )

    assert has_permission(user, "admin.task.position.update") is True


def test_has_permission_false():
    user = DummyUserWithPermissions(
        roles=[
            DummyRoleWithPermissions(
                permissions=[DummyPermission("admin.panel.access")]
            )
        ]
    )

    assert has_permission(user, "admin.task.position.update") is False


def test_has_permission_multiple_roles():
    user = DummyUserWithPermissions(
        roles=[
            DummyRoleWithPermissions(
                permissions=[DummyPermission("admin.panel.access")]
            ),
            DummyRoleWithPermissions(
                permissions=[DummyPermission("admin.task.position.update")]
            )
        ]
    )

    assert has_permission(user, "admin.task.position.update") is True

def test_has_role_supports_generator_iterables():
    user = DummyUser(roles=[DummyRole("admin")])
    required = (role for role in [UserRole.admin])
    assert has_role(user, required) is True


def test_global_grant_requires_admin_role_and_namespace():
    for key, role in (("admin.panel.access", "user"), ("team.task.position.update", "admin"),
                      ("task.position.update", "admin")):
        user = DummyUser([DummyRoleWithPermissions([DummyPermission(key)], role)])
        assert not has_permission(user, key)
