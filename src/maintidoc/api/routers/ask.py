"""Technician Q&A and human-in-the-loop ticket approval endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from mcp_server.approvals import compute_ticket_content_hash, issue_approval_token
from starlette.concurrency import run_in_threadpool

from maintidoc.api.deps import APIServices, get_current_user, get_services
from maintidoc.api.schemas import ApprovalDecisionRequest
from maintidoc.core.models import UserPrincipal, UserRole
from maintidoc.db.models import TicketDraftRow
from maintidoc.security.audit import AuditLogger

router = APIRouter(tags=["ask"])


def _attach_signed_urls(services: APIServices, result: dict[str, Any]) -> dict[str, Any]:
    expiry = services.settings.minio_signed_url_expiry_seconds
    for hit in result.get("retrieved_hits", []):
        obj_key = hit.get("source_object_key")
        if obj_key:
            try:
                hit["preview_url"] = services.container.object_store.get_signed_url(
                    obj_key, expires_seconds=expiry
                )
            except Exception:
                hit["preview_url"] = ""
    for img in result.get("attached_images", []):
        obj_key = img.get("source_object_key")
        if obj_key:
            try:
                img["preview_url"] = services.container.object_store.get_signed_url(
                    obj_key, expires_seconds=expiry
                )
            except Exception:
                img["preview_url"] = ""
    return result


@router.post("/api/v1/ask")
async def ask(
    question: str = Form(..., min_length=2, max_length=4000),
    equipment_family: str | None = Form(default=None),
    equipment_id: str | None = Form(default=None),
    include_visual: bool = Form(default=True),
    image: UploadFile | None = File(default=None),
    user: UserPrincipal = Depends(get_current_user),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    img_bytes: bytes | None = None
    if image is not None:
        if image.content_type and not image.content_type.startswith("image/"):
            raise HTTPException(status_code=400, detail="Format image invalide.")
        raw = await image.read()
        if len(raw) > services.settings.max_upload_image_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"Image trop volumineuse (max {services.settings.max_upload_image_bytes} octets).",
            )
        img_bytes = raw

    result = await run_in_threadpool(
        services.agent.run,
        user=user,
        request=question,
        image_bytes=img_bytes,
        equipment_family=equipment_family or None,
        equipment_id=equipment_id or None,
        include_visual=include_visual,
    )
    AuditLogger(services.container.db).log_event(
        event_type="ask",
        action="query",
        outcome=str(result.get("status", "unknown")),
        user_id=user.user_id,
        trace_id=result.get("trace_id"),
        metadata={"has_image": img_bytes is not None},
    )
    return _attach_signed_urls(services, result)


@router.get("/api/v1/approvals/pending")
def list_pending_approvals(
    user: UserPrincipal = Depends(get_current_user),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    with services.container.db.SessionLocal() as session:
        q = session.query(TicketDraftRow).filter(TicketDraftRow.status == "pending_approval")
        if user.role == UserRole.TECHNICIAN:
            q = q.filter(TicketDraftRow.user_id == user.user_id)
        rows = q.order_by(TicketDraftRow.created_at.desc()).all()
        items = [
            {
                "draft_id": r.draft_id,
                "trace_id": r.trace_id,
                "user_id": r.user_id,
                "equipment_id": r.equipment_id,
                "title": r.title,
                "description": r.description,
                "evidence": r.evidence,
                "content_sha256": r.content_sha256,
                "status": r.status,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    return {"pending_drafts": items}


@router.post("/api/v1/approvals/{trace_id}/decide")
def decide_approval(
    trace_id: str,
    body: ApprovalDecisionRequest,
    user: UserPrincipal = Depends(get_current_user),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    audit = AuditLogger(services.container.db)
    with services.container.db.SessionLocal() as session:
        draft = (
            session.query(TicketDraftRow)
            .filter(TicketDraftRow.trace_id == trace_id)
            .order_by(TicketDraftRow.created_at.desc())
            .first()
        )
        if draft is None:
            raise HTTPException(status_code=404, detail=f"Brouillon introuvable pour trace {trace_id}")

        if user.role == UserRole.TECHNICIAN and draft.user_id != user.user_id:
            raise HTTPException(status_code=403, detail="Non autorisé à approuver ce brouillon.")

        draft_id = draft.draft_id
        draft_user_id = draft.user_id

        if not body.approved:
            draft.status = "rejected"
            session.commit()
            audit.log_event(
                event_type="ticket_approval",
                action="reject",
                outcome="rejected",
                user_id=user.user_id,
                resource=draft_id,
                trace_id=trace_id,
            )
            return services.agent.resume_approval(
                trace_id=trace_id,
                approved=False,
                reason=body.reason or "Rejeté par l'utilisateur.",
            )

        eq_id = body.equipment_id or draft.equipment_id
        title = body.title or draft.title
        desc = body.description or draft.description
        evidence = body.evidence if body.evidence is not None else draft.evidence

        # Check if content was edited compared to the reviewed draft
        new_hash = compute_ticket_content_hash(eq_id, title, desc, evidence)
        edited = new_hash != draft.content_sha256

        # Issue approval token bound to the exact approved content & user
        token = issue_approval_token(
            session,
            draft_id=draft_id,
            user_id=draft_user_id,
            equipment_id=eq_id,
            title=title,
            description=desc,
            evidence=evidence,
            ttl_seconds=services.settings.approval_token_ttl_seconds,
        )
        if edited:
            draft.equipment_id = eq_id
            draft.title = title
            draft.description = desc
            draft.evidence = evidence
            draft.content_sha256 = new_hash
            session.commit()

    audit.log_event(
        event_type="ticket_approval",
        action="approve",
        outcome="approved",
        user_id=user.user_id,
        resource=draft_id,
        trace_id=trace_id,
        metadata={"edited_before_approval": edited, "content_sha256": new_hash},
    )
    return services.agent.resume_approval(
        trace_id=trace_id,
        approved=True,
        approval_token=token,
        idempotency_key=f"idem_{trace_id}",
        equipment_id=eq_id,
        title=title,
        description=desc,
        evidence=evidence,
    )
