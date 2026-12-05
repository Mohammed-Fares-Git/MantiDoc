"""Admin & Moderator System Monitoring, Audit Trail, and Version Rollback API."""

from __future__ import annotations

from typing import Any

import numpy as np
import yaml
from fastapi import APIRouter, Depends

from maintidoc.api.deps import APIServices, get_services, require_admin, require_moderator
from maintidoc.api.schemas import VersionSwitchRequest
from maintidoc.core.models import UserPrincipal
from maintidoc.db.models import AuditEventRow, DocumentRow, RunRow, TicketRow
from maintidoc.security.audit import AuditLogger

router = APIRouter(prefix="/api/v1/admin/monitoring", tags=["admin-monitoring"])


@router.get("/overview")
def monitoring_overview(
    _user: UserPrincipal = Depends(require_moderator),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    cfg = services.settings.load_company_config()
    with services.container.db.SessionLocal() as session:
        runs = session.query(RunRow).order_by(RunRow.created_at.desc()).limit(500).all()
        latencies = [r.latency_ms for r in runs if r.latency_ms > 0]
        p50 = float(np.percentile(latencies, 50)) if latencies else 0.0
        p95 = float(np.percentile(latencies, 95)) if latencies else 0.0
        status_counts: dict[str, int] = {}
        for r in runs:
            status_counts[r.status] = status_counts.get(r.status, 0) + 1
        verified_ok = sum(1 for r in runs if r.verification_passed)

        total_sources = session.query(DocumentRow).count()
        active_sources = session.query(DocumentRow).filter(DocumentRow.status == "active").count()
        total_tickets = session.query(TicketRow).count()
        open_tickets = session.query(TicketRow).filter(TicketRow.status == "open").count()
        access_denials = (
            session.query(AuditEventRow).filter(AuditEventRow.outcome == "denied").count()
        )
        injection_flags = (
            session.query(AuditEventRow)
            .filter(AuditEventRow.event_type == "security_injection")
            .count()
        )

    return {
        "health": {
            "qdrant": services.container.vector_store.health_check(),
            "object_store": services.container.object_store.health_check(),
            "vlm": services.vlm_client.health_check(),
            "mcp": services.mcp_client.health_check(),
        },
        "metrics": {
            "total_runs": len(runs),
            "p50_latency_ms": round(p50, 1),
            "p95_latency_ms": round(p95, 1),
            "verification_pass_rate": round(verified_ok / len(runs), 3) if runs else 1.0,
            "status_breakdown": status_counts,
        },
        "inventory": {
            "total_sources": total_sources,
            "active_sources": active_sources,
            "total_tickets": total_tickets,
            "open_tickets": open_tickets,
        },
        "security": {
            "access_denials": access_denials,
            "injection_flags": injection_flags,
        },
        "versioning": {
            **cfg.versioning.model_dump(),
            "vlm_model": services.vlm_client.model_name,
        },
    }


@router.get("/runs")
def list_recent_runs(
    limit: int = 50,
    _user: UserPrincipal = Depends(require_moderator),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    with services.container.db.SessionLocal() as session:
        runs = session.query(RunRow).order_by(RunRow.created_at.desc()).limit(limit).all()
        items = [
            {
                "trace_id": r.trace_id,
                "user_id": r.user_id,
                "status": r.status,
                "model_version": r.model_version,
                "prompt_version": r.prompt_version,
                "reranker_version": r.reranker_version,
                "index_version": r.index_version,
                "latency_ms": round(r.latency_ms, 1),
                "mcp_calls": r.mcp_calls,
                "llm_calls": r.llm_calls,
                "citation_count": r.citation_count,
                "verification_passed": r.verification_passed,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in runs
        ]
    return {"runs": items}


@router.get("/audit")
def list_audit_events(
    limit: int = 100,
    event_type: str | None = None,
    outcome: str | None = None,
    _user: UserPrincipal = Depends(require_moderator),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    with services.container.db.SessionLocal() as session:
        q = session.query(AuditEventRow)
        if event_type:
            q = q.filter(AuditEventRow.event_type == event_type)
        if outcome:
            q = q.filter(AuditEventRow.outcome == outcome)
        rows = q.order_by(AuditEventRow.created_at.desc()).limit(limit).all()
        items = [
            {
                "event_id": e.event_id,
                "created_at": e.created_at.isoformat() if e.created_at else None,
                "user_id": e.user_id,
                "event_type": e.event_type,
                "resource": e.resource,
                "action": e.action,
                "outcome": e.outcome,
                "trace_id": e.trace_id,
                "metadata": e.metadata_json,
            }
            for e in rows
        ]
    return {"events": items}


@router.post("/versions")
def switch_versions(
    body: VersionSwitchRequest,
    user: UserPrincipal = Depends(require_admin),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    """Update or roll back active corpus/index/prompt/reranker versions in company config."""
    cfg_path = services.settings.company_config_path
    cfg = services.settings.load_company_config()
    if body.active_corpus_version:
        cfg.versioning.active_corpus_version = body.active_corpus_version
    if body.active_index_version:
        cfg.versioning.active_index_version = body.active_index_version
    if body.active_prompt_version:
        cfg.versioning.active_prompt_version = body.active_prompt_version
    if body.active_reranker_version:
        cfg.versioning.active_reranker_version = body.active_reranker_version

    if cfg_path.exists():
        cfg_path.write_text(
            yaml.safe_dump(cfg.model_dump(), sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
    AuditLogger(services.container.db).log_event(
        event_type="version_switch",
        action="switch_versions",
        outcome="allowed",
        user_id=user.user_id,
        metadata={"reason": body.reason, **cfg.versioning.model_dump()},
    )
    return {"versioning": cfg.versioning.model_dump()}
