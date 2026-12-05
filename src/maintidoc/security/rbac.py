"""Role-based access control (RBAC) and document/group ACL helpers."""

from __future__ import annotations

from maintidoc.core.exceptions import AccessDeniedError
from maintidoc.core.models import UserPrincipal, UserRole


def require_roles(user: UserPrincipal, *allowed_roles: UserRole) -> None:
    if not user.is_active:
        raise AccessDeniedError("Compte utilisateur inactif.")
    if user.role not in allowed_roles:
        raise AccessDeniedError(
            f"Rôle '{user.role.value}' insuffisant. Rôles requis : {[r.value for r in allowed_roles]}"
        )


def can_access_groups(user: UserPrincipal, resource_groups: list[str]) -> bool:
    if user.role == UserRole.ADMIN and "admin" in user.groups:
        return True
    if not resource_groups:
        return False
    return bool(set(user.groups) & set(resource_groups))


def assert_document_access(user: UserPrincipal, resource_groups: list[str], doc_id: str) -> None:
    if not can_access_groups(user, resource_groups):
        raise AccessDeniedError(f"Accès refusé au document '{doc_id}'.")
