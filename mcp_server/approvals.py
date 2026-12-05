"""Approval token lifecycle (SHA-256 content-bound, single-use, TTL) and idempotency."""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from maintidoc.core.exceptions import ApprovalInvalidError
from maintidoc.db.models import ApprovalRow, TicketDraftRow


def compute_ticket_content_hash(
    equipment_id: str,
    title: str,
    description: str,
    evidence: list[str] | None = None,
) -> str:
    payload = {
        "equipment_id": equipment_id.strip(),
        "title": title.strip(),
        "description": description.strip(),
        "evidence": sorted(str(e).strip() for e in (evidence or [])),
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_approval_token(
    session: Session,
    *,
    draft_id: str,
    user_id: str,
    equipment_id: str,
    title: str,
    description: str,
    evidence: list[str] | None = None,
    ttl_seconds: int = 600,
) -> str:
    """Create a single-use approval token bound to user_id and exact ticket content SHA-256."""
    raw_token = f"appr_{secrets.token_urlsafe(32)}"
    content_hash = compute_ticket_content_hash(equipment_id, title, description, evidence)
    now = datetime.now(UTC)
    row = ApprovalRow(
        approval_id=f"apr_{uuid.uuid4().hex[:12]}",
        draft_id=draft_id,
        user_id=user_id,
        content_sha256=content_hash,
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(seconds=ttl_seconds),
        used_at=None,
    )
    session.add(row)
    draft = session.get(TicketDraftRow, draft_id)
    if draft is not None:
        draft.status = "approved"
    session.commit()
    return raw_token


def validate_and_consume_approval_token(
    session: Session,
    *,
    raw_token: str,
    user_id: str,
    equipment_id: str,
    title: str,
    description: str,
    evidence: list[str] | None = None,
) -> ApprovalRow:
    """Verify token matches caller, exact content SHA-256, is unexpired and unused; mark used."""
    if not raw_token:
        raise ApprovalInvalidError("Jeton d'approbation manquant.")

    t_hash = hash_token(raw_token)
    row = session.query(ApprovalRow).filter(ApprovalRow.token_hash == t_hash).first()
    if row is None:
        raise ApprovalInvalidError("Jeton d'approbation inconnu ou invalide.")

    if row.user_id != user_id:
        raise ApprovalInvalidError("Jeton d'approbation lié à un autre utilisateur.")

    if row.used_at is not None:
        raise ApprovalInvalidError("Jeton d'approbation déjà utilisé (usage unique).")

    now = datetime.now(UTC)
    expires_at = row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if now > expires_at:
        raise ApprovalInvalidError("Jeton d'approbation expiré.")

    expected_hash = compute_ticket_content_hash(equipment_id, title, description, evidence)
    if row.content_sha256 != expected_hash:
        raise ApprovalInvalidError(
            "Le contenu du ticket a été modifié après approbation ; une nouvelle validation est requise."
        )

    row.used_at = now
    session.flush()
    return row
