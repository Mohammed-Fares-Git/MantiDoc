"""Authentication and public white-label company configuration endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from maintidoc.api.deps import APIServices, get_current_user, get_services
from maintidoc.api.schemas import LoginRequest, TokenResponse
from maintidoc.core.exceptions import AccessDeniedError
from maintidoc.core.models import UserPrincipal
from maintidoc.security.audit import AuditLogger
from maintidoc.security.auth import authenticate_user, create_access_token

router = APIRouter(tags=["auth"])


@router.post("/api/v1/auth/login", response_model=TokenResponse)
def login(body: LoginRequest, services: APIServices = Depends(get_services)) -> TokenResponse:
    audit = AuditLogger(services.container.db)
    try:
        user = authenticate_user(services.container.db, body.username, body.password)
    except AccessDeniedError as exc:
        audit.log_event(
            event_type="auth_login",
            action="login",
            outcome="denied",
            resource=body.username,
        )
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    token = create_access_token(user, services.settings)
    audit.log_event(
        event_type="auth_login",
        action="login",
        outcome="allowed",
        user_id=user.user_id,
    )
    return TokenResponse(access_token=token, user=user.model_dump())


@router.get("/api/v1/auth/me")
def me(user: UserPrincipal = Depends(get_current_user)) -> dict[str, Any]:
    return user.model_dump()


@router.get("/api/v1/config/public")
def public_company_config(services: APIServices = Depends(get_services)) -> dict[str, Any]:
    """Return company branding, domain metadata, and out-of-scope rules for custom UIs."""
    cfg = services.settings.load_company_config()
    return {
        "company": cfg.company.model_dump(),
        "equipment_families": [f.model_dump() for f in cfg.equipment_families],
        "out_of_scope_actions": cfg.out_of_scope_actions,
        "versioning": cfg.versioning.model_dump(),
    }
