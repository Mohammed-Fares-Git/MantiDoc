"""Admin User, Role, Group, and Quota Management API."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from maintidoc.api.deps import APIServices, get_services, require_admin
from maintidoc.api.schemas import UserCreateRequest, UserUpdateRequest
from maintidoc.core.models import UserPrincipal
from maintidoc.db.models import GroupRow, UserGroupRow, UserRow
from maintidoc.security.audit import AuditLogger
from maintidoc.security.auth import hash_password

router = APIRouter(prefix="/api/v1/admin/users", tags=["admin-users"])


@router.get("")
def list_users(
    _admin: UserPrincipal = Depends(require_admin),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    with services.container.db.SessionLocal() as session:
        users = session.query(UserRow).order_by(UserRow.username.asc()).all()
        items = []
        for u in users:
            groups = [
                ug.group_id
                for ug in session.query(UserGroupRow).filter(UserGroupRow.user_id == u.user_id).all()
            ]
            items.append(
                {
                    "user_id": u.user_id,
                    "username": u.username,
                    "role": u.role,
                    "groups": groups,
                    "daily_quota": u.daily_quota,
                    "is_active": u.is_active,
                }
            )
        all_groups = [
            {"group_id": g.group_id, "description": g.description}
            for g in session.query(GroupRow).all()
        ]
    return {"users": items, "groups": all_groups}


@router.post("")
def create_user(
    body: UserCreateRequest,
    admin: UserPrincipal = Depends(require_admin),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    uid = f"u_{uuid.uuid4().hex[:10]}"
    with services.container.db.SessionLocal() as session:
        if session.query(UserRow).filter(UserRow.username == body.username).first() is not None:
            raise HTTPException(status_code=409, detail="Nom d'utilisateur déjà utilisé.")
        session.add(
            UserRow(
                user_id=uid,
                username=body.username,
                password_hash=hash_password(body.password),
                role=body.role,
                daily_quota=body.daily_quota,
                is_active=True,
            )
        )
        session.flush()
        for gid in body.groups:
            if session.get(GroupRow, gid) is None:
                session.add(GroupRow(group_id=gid, description="Custom group"))
                session.flush()
            session.add(UserGroupRow(user_id=uid, group_id=gid))
        session.commit()
    AuditLogger(services.container.db).log_event(
        event_type="user_management",
        action="create_user",
        outcome="allowed",
        user_id=admin.user_id,
        resource=body.username,
        metadata={"role": body.role, "groups": body.groups},
    )
    return {"user_id": uid, "username": body.username, "role": body.role, "groups": body.groups}


@router.patch("/{user_id}")
def update_user(
    user_id: str,
    body: UserUpdateRequest,
    admin: UserPrincipal = Depends(require_admin),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    with services.container.db.SessionLocal() as session:
        u = session.get(UserRow, user_id)
        if u is None:
            raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
        if body.role is not None:
            u.role = body.role
        if body.daily_quota is not None:
            u.daily_quota = body.daily_quota
        if body.is_active is not None:
            u.is_active = body.is_active
        if body.groups is not None:
            session.query(UserGroupRow).filter(UserGroupRow.user_id == user_id).delete()
            for gid in body.groups:
                if session.get(GroupRow, gid) is None:
                    session.add(GroupRow(group_id=gid, description="Custom group"))
                    session.flush()
                session.add(UserGroupRow(user_id=user_id, group_id=gid))
        session.commit()
    AuditLogger(services.container.db).log_event(
        event_type="user_management",
        action="update_user",
        outcome="allowed",
        user_id=admin.user_id,
        resource=user_id,
    )
    return {"updated": True, "user_id": user_id}
