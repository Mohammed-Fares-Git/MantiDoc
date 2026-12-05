"""JWT authentication, Argon2 password hashing, and demo user seeding."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from maintidoc.config import Settings
from maintidoc.core.exceptions import AccessDeniedError
from maintidoc.core.models import UserPrincipal, UserRole
from maintidoc.db.models import GroupRow, UserGroupRow, UserRow
from maintidoc.db.session import DatabaseManager

_PH = PasswordHasher()


def hash_password(password: str) -> str:
    return _PH.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bool(_PH.verify(password_hash, password))
    except VerifyMismatchError:
        return False


def create_access_token(user: UserPrincipal, settings: Settings) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": user.user_id,
        "username": user.username,
        "role": user.role.value,
        "groups": user.groups,
        "daily_quota": user.daily_quota,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings) -> UserPrincipal:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
        return UserPrincipal(
            user_id=str(payload["sub"]),
            username=str(payload["username"]),
            role=UserRole(payload["role"]),
            groups=[str(g) for g in payload.get("groups", [])],
            daily_quota=int(payload.get("daily_quota", 200)),
            is_active=True,
        )
    except Exception as exc:
        raise AccessDeniedError(f"Jeton d'authentification invalide ou expiré : {exc}") from exc


def get_user_principal(db: DatabaseManager, username: str) -> tuple[UserPrincipal, str] | None:
    with db.SessionLocal() as session:
        user_row = session.query(UserRow).filter(UserRow.username == username).first()
        if user_row is None:
            return None
        groups = [
            ug.group_id
            for ug in session.query(UserGroupRow).filter(UserGroupRow.user_id == user_row.user_id).all()
        ]
        principal = UserPrincipal(
            user_id=user_row.user_id,
            username=user_row.username,
            role=UserRole(user_row.role),
            groups=groups,
            daily_quota=user_row.daily_quota,
            is_active=user_row.is_active,
        )
        return principal, user_row.password_hash


def authenticate_user(db: DatabaseManager, username: str, password: str) -> UserPrincipal:
    found = get_user_principal(db, username)
    if found is None:
        raise AccessDeniedError("Identifiants invalides.")
    principal, pw_hash = found
    if not principal.is_active:
        raise AccessDeniedError("Compte utilisateur désactivé.")
    if not verify_password(password, pw_hash):
        raise AccessDeniedError("Identifiants invalides.")
    return principal


def seed_default_users_and_groups(db: DatabaseManager) -> None:
    """Seed standard commercial demo roles (technician, moderator, admin) if empty."""
    db.init_db()
    groups = [
        ("all", "Accès documentation générale"),
        ("tech_san", "Techniciens famille SAN"),
        ("tech_energy", "Techniciens famille UPS/Énergie"),
        ("lead_maintenance", "Modérateurs et responsables maintenance"),
        ("admin", "Administrateurs plateforme"),
    ]
    users = [
        ("u_tech_san", "tech_san", "TechSan!2026", "technician", ["all", "tech_san"], 200),
        ("u_tech_energy", "tech_energy", "TechEnergy!2026", "technician", ["all", "tech_energy"], 200),
        (
            "u_moderator",
            "moderator",
            "Moderator!2026",
            "moderator",
            ["all", "tech_san", "tech_energy", "lead_maintenance"],
            500,
        ),
        (
            "u_admin",
            "admin",
            "AdminMaintiDoc!2026",
            "admin",
            ["all", "tech_san", "tech_energy", "lead_maintenance", "admin"],
            1000,
        ),
    ]
    with db.SessionLocal() as session:
        for gid, desc in groups:
            if session.get(GroupRow, gid) is None:
                session.add(GroupRow(group_id=gid, description=desc))
        session.flush()
        for uid, uname, raw_pw, role, ugroups, quota in users:
            if session.get(UserRow, uid) is None:
                session.add(
                    UserRow(
                        user_id=uid,
                        username=uname,
                        password_hash=hash_password(raw_pw),
                        role=role,
                        daily_quota=quota,
                        is_active=True,
                    )
                )
                session.flush()
                for gid in ugroups:
                    session.add(UserGroupRow(user_id=uid, group_id=gid))
        session.commit()
