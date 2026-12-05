"""Shared Pydantic v2 domain models for MaintiDoc (spec B.2, B.3, RBAC, and sources)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class ElementType(StrEnum):
    TEXT = "text"
    TABLE = "table"
    TABLE_ROW = "table_row"
    FIGURE = "figure"
    FIGURE_OCR = "figure_ocr"
    FIGURE_CAPTION = "figure_caption"
    PROCEDURE = "procedure"
    ALARM_CODE = "alarm_code"
    COVER = "cover"


class UserRole(StrEnum):
    TECHNICIAN = "technician"
    MODERATOR = "moderator"
    ADMIN = "admin"


class SourceStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"
    ARCHIVED = "archived"


class UserPrincipal(BaseModel):
    user_id: str
    username: str
    role: UserRole
    groups: list[str] = Field(default_factory=list)
    daily_quota: int = 200
    is_active: bool = True


class DocumentManifest(BaseModel):
    document_id: str
    title: str
    file_path: str = ""
    expected_revision: str | None = None
    detected_revision: str | None = None
    revision_mismatch: bool = False
    equipment_family: str
    equipment_ids: list[str] = Field(default_factory=list)
    allowed_groups: list[str] = Field(default_factory=lambda: ["admin"])
    synthetic: bool = False
    language: str = "fr"
    notes: str = ""
    status: SourceStatus = SourceStatus.ACTIVE


class ElementRecord(BaseModel):
    element_id: str
    element_type: ElementType
    document_id: str
    revision: str
    document_sha256: str
    page: int
    bbox: list[float] | None = None
    equipment_family: str
    equipment_ids: list[str] = Field(default_factory=list)
    allowed_groups: list[str] = Field(default_factory=lambda: ["admin"])
    source_object_key: str = ""
    corpus_version: str = "v1.0.0"
    index_version: str = "idx-v1.0.0"
    text: str | None = None
    figure_id: str | None = None
    parent_element_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class RetrievalHit(BaseModel):
    element_id: str
    document_id: str
    revision: str
    page: int
    element_type: ElementType
    score: float
    rank: int
    source_branch: str  # dense | sparse | visual | exact_id | rrf | reranked
    text: str | None = None
    figure_id: str | None = None
    source_object_key: str = ""
    equipment_family: str = ""
    allowed_groups: list[str] = Field(default_factory=list)
    parent_element_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class Citation(BaseModel):
    document_id: str
    revision: str
    page: int
    element_id: str


class TicketDraftProposal(BaseModel):
    type: Literal["draft_ticket"] = "draft_ticket"
    equipment_id: str
    title: str
    description: str
    evidence: list[str] = Field(default_factory=list)


class AssistantResponse(BaseModel):
    status: Literal[
        "answered",
        "needs_clarification",
        "insufficient_evidence",
        "refused_out_of_scope",
    ]
    answer: str
    observations_from_image: list[str] = Field(default_factory=list)
    established_by_sources: list[str] = Field(default_factory=list)
    hypotheses: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    clarification_question: str | None = None
    proposed_action: TicketDraftProposal | None = None


class VerificationResult(BaseModel):
    passed: bool
    schema_valid: bool
    existence_issues: list[str] = Field(default_factory=list)
    consistency_issues: list[str] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    injection_signals: list[str] = Field(default_factory=list)
    citation_support_ratio: float = 1.0


class AuditEventRecord(BaseModel):
    event_id: str
    created_at: datetime
    user_id: str | None = None
    event_type: str
    resource: str | None = None
    action: str
    outcome: str
    trace_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
