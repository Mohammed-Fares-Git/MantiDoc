"""Metadata-only audit trail writer (zero raw content by default)."""

from __future__ import annotations

import uuid
from typing import Any

from maintidoc.db.models import AuditEventRow
from maintidoc.db.session import DatabaseManager


class AuditLogger:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def log_event(
        self,
        *,
        event_type: str,
        action: str,
        outcome: str,
        user_id: str | None = None,
        resource: str | None = None,
        trace_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        event_id = f"evt_{uuid.uuid4().hex[:14]}"
        with self.db.SessionLocal() as session:
            session.add(
                AuditEventRow(
                    event_id=event_id,
                    user_id=user_id,
                    event_type=event_type,
                    resource=resource,
                    action=action,
                    outcome=outcome,
                    trace_id=trace_id,
                    metadata_json=metadata or {},
                )
            )
            session.commit()
        return event_id
