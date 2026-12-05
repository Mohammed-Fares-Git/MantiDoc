"""Pydantic v2 API request/response schemas for OpenAPI contract."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict[str, Any]


class ApprovalDecisionRequest(BaseModel):
    approved: bool
    equipment_id: str | None = None
    title: str | None = None
    description: str | None = None
    evidence: list[str] | None = None
    reason: str = ""


class SourceUpdateRequest(BaseModel):
    title: str | None = None
    allowed_groups: list[str] | None = None
    equipment_family: str | None = None
    status: Literal["active", "disabled", "archived"] | None = None
    notes: str | None = None


class UserCreateRequest(BaseModel):
    username: str
    password: str = Field(min_length=8)
    role: Literal["technician", "moderator", "admin"] = "technician"
    groups: list[str] = Field(default_factory=lambda: ["all"])
    daily_quota: int = 200


class UserUpdateRequest(BaseModel):
    role: Literal["technician", "moderator", "admin"] | None = None
    groups: list[str] | None = None
    daily_quota: int | None = None
    is_active: bool | None = None


class VersionSwitchRequest(BaseModel):
    active_corpus_version: str | None = None
    active_index_version: str | None = None
    active_prompt_version: str | None = None
    active_reranker_version: str | None = None
    reason: str = "manual_update"
