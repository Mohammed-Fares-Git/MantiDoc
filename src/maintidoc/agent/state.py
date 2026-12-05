"""LangGraph state and budget definitions per spec B.4."""

from __future__ import annotations

from typing import Any, TypedDict


class BudgetDict(TypedDict):
    mcp_calls: int
    llm_calls: int
    started_at: float
    max_mcp_calls: int
    max_llm_calls: int
    max_auto_seconds: float
    exceeded_reason: str | None


class AgentState(TypedDict, total=False):
    trace_id: str
    user: dict[str, Any]
    request: str
    image_bytes: bytes | None
    equipment_family: str | None
    equipment_id: str | None
    include_visual: bool
    visual_analysis: dict[str, Any]
    retrieved_hits: list[dict[str, Any]]
    attached_images: list[dict[str, Any]]
    mcp_history: list[dict[str, Any]]
    mcp_open_tickets: list[dict[str, Any]]
    injection_signals: list[str]
    draft_response: dict[str, Any]
    verification: dict[str, Any]
    ticket_draft: dict[str, Any] | None
    approval_decision: dict[str, Any] | None
    ticket_result: dict[str, Any] | None
    status: str
    budget: BudgetDict
    error: str | None
    step_count: int
