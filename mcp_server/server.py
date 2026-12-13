"""MCP Maintenance Server using official MCP Python SDK + authenticated HTTP tool API."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

from maintidoc.config import Settings, get_settings
from maintidoc.core.exceptions import AccessDeniedError, ApprovalInvalidError
from maintidoc.db.models import AuditEventRow, IdempotencyKeyRow, TicketRow
from maintidoc.db.session import DatabaseManager
from maintidoc.logging import get_logger
from mcp_server.approvals import validate_and_consume_approval_token
from mcp_server.authz import authorize_equipment_access
from mcp_server.seed_data import seed_maintenance_tickets

logger = get_logger(__name__)


class MaintenanceMCPService:
    """Core MCP business logic enforcing authZ, approval tokens, idempotency, and audit."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self.db.init_db()
        with self.db.SessionLocal() as session:
            seed_maintenance_tickets(session)

    def _audit(
        self,
        *,
        user_id: str,
        action: str,
        resource: str,
        outcome: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        with self.db.SessionLocal() as session:
            session.add(
                AuditEventRow(
                    event_id=f"evt_{uuid.uuid4().hex[:14]}",
                    user_id=user_id,
                    event_type="mcp_tool",
                    resource=resource,
                    action=action,
                    outcome=outcome,
                    metadata_json=metadata or {},
                )
            )
            session.commit()

    def get_equipment_history(
        self,
        equipment_id: str,
        caller_id: str,
        caller_groups: list[str],
    ) -> dict[str, Any]:
        try:
            authorize_equipment_access(equipment_id, caller_groups)
        except AccessDeniedError as exc:
            self._audit(
                user_id=caller_id,
                action="get_equipment_history",
                resource=equipment_id,
                outcome="denied",
            )
            raise exc

        with self.db.SessionLocal() as session:
            rows = (
                session.query(TicketRow)
                .filter(TicketRow.equipment_id == equipment_id)
                .order_by(TicketRow.incident_date.desc(), TicketRow.created_at.desc())
                .all()
            )
            items = [
                {
                    "ticket_id": r.ticket_id,
                    "equipment_id": r.equipment_id,
                    "title": r.title,
                    "description": r.description,
                    "status": r.status,
                    "incident_date": r.incident_date,
                    "evidence": r.evidence,
                }
                for r in rows
            ]
        self._audit(
            user_id=caller_id,
            action="get_equipment_history",
            resource=equipment_id,
            outcome="allowed",
            metadata={"count": len(items)},
        )
        return {"equipment_id": equipment_id, "history": items}

    def get_open_tickets(
        self,
        equipment_id: str,
        caller_id: str,
        caller_groups: list[str],
    ) -> dict[str, Any]:
        try:
            authorize_equipment_access(equipment_id, caller_groups)
        except AccessDeniedError as exc:
            self._audit(
                user_id=caller_id,
                action="get_open_tickets",
                resource=equipment_id,
                outcome="denied",
            )
            raise exc

        with self.db.SessionLocal() as session:
            rows = (
                session.query(TicketRow)
                .filter(TicketRow.equipment_id == equipment_id, TicketRow.status == "open")
                .order_by(TicketRow.created_at.desc())
                .all()
            )
            items = [
                {
                    "ticket_id": r.ticket_id,
                    "equipment_id": r.equipment_id,
                    "title": r.title,
                    "description": r.description,
                    "status": r.status,
                    "incident_date": r.incident_date,
                    "evidence": r.evidence,
                }
                for r in rows
            ]
        self._audit(
            user_id=caller_id,
            action="get_open_tickets",
            resource=equipment_id,
            outcome="allowed",
            metadata={"count": len(items)},
        )
        return {"equipment_id": equipment_id, "open_tickets": items}

    def create_ticket(
        self,
        *,
        equipment_id: str,
        title: str,
        description: str,
        approval_token: str,
        idempotency_key: str,
        caller_id: str,
        caller_groups: list[str],
        evidence: list[str] | None = None,
    ) -> dict[str, Any]:
        try:
            authorize_equipment_access(equipment_id, caller_groups)
        except AccessDeniedError as exc:
            self._audit(
                user_id=caller_id,
                action="create_ticket",
                resource=equipment_id,
                outcome="denied",
            )
            raise exc

        if not idempotency_key:
            raise ApprovalInvalidError("Clé d'idempotence requise.")

        with self.db.SessionLocal() as session:
            existing_idem = session.get(IdempotencyKeyRow, idempotency_key)
            if existing_idem is not None:
                if existing_idem.user_id != caller_id:
                    raise AccessDeniedError("Clé d'idempotence associée à un autre utilisateur.")
                self._audit(
                    user_id=caller_id,
                    action="create_ticket",
                    resource=equipment_id,
                    outcome="idempotent_replay",
                    metadata={"ticket_id": existing_idem.ticket_id},
                )
                return dict(existing_idem.response_json)

            try:
                approval = validate_and_consume_approval_token(
                    session,
                    raw_token=approval_token,
                    user_id=caller_id,
                    equipment_id=equipment_id,
                    title=title,
                    description=description,
                    evidence=evidence,
                )
            except ApprovalInvalidError as exc:
                session.rollback()
                self._audit(
                    user_id=caller_id,
                    action="create_ticket",
                    resource=equipment_id,
                    outcome="approval_rejected",
                    metadata={"reason": str(exc)},
                )
                raise exc

            ticket_id = f"INC-{uuid.uuid4().hex[:6].upper()}"
            ticket = TicketRow(
                ticket_id=ticket_id,
                equipment_id=equipment_id.strip(),
                title=title.strip(),
                description=description.strip(),
                status="open",
                created_by=caller_id,
                approved_by=approval.user_id,
                evidence=list(evidence or []),
            )
            session.add(ticket)
            response_payload = {
                "created": True,
                "ticket_id": ticket_id,
                "equipment_id": ticket.equipment_id,
                "title": ticket.title,
                "status": ticket.status,
                "approved_by": ticket.approved_by,
            }
            session.add(
                IdempotencyKeyRow(
                    key=idempotency_key,
                    user_id=caller_id,
                    ticket_id=ticket_id,
                    response_json=response_payload,
                )
            )
            session.commit()

        self._audit(
            user_id=caller_id,
            action="create_ticket",
            resource=equipment_id,
            outcome="created",
            metadata={"ticket_id": ticket_id},
        )
        return response_payload


# Official MCP SDK server definition
mcp = MCPServer("maintidoc-maintenance")
_service_singleton: MaintenanceMCPService | None = None


def get_mcp_service(settings: Settings | None = None) -> MaintenanceMCPService:
    global _service_singleton
    if _service_singleton is None:
        cfg = settings or get_settings()
        _service_singleton = MaintenanceMCPService(DatabaseManager(cfg))
    return _service_singleton


@mcp.tool()
def get_equipment_history(
    equipment_id: str,
    caller_id: str,
    caller_groups: list[str],
) -> dict[str, Any]:
    """Read maintenance incident history for an authorised equipment_id."""
    return get_mcp_service().get_equipment_history(equipment_id, caller_id, caller_groups)


@mcp.tool()
def get_open_tickets(
    equipment_id: str,
    caller_id: str,
    caller_groups: list[str],
) -> dict[str, Any]:
    """Read open maintenance tickets for an authorised equipment_id."""
    return get_mcp_service().get_open_tickets(equipment_id, caller_id, caller_groups)


@mcp.tool()
def create_ticket(
    equipment_id: str,
    title: str,
    description: str,
    approval_token: str,
    idempotency_key: str,
    caller_id: str,
    caller_groups: list[str],
    evidence: list[str] | None = None,
) -> dict[str, Any]:
    """Create a maintenance ticket only after valid user- and content-bound approval."""
    return get_mcp_service().create_ticket(
        equipment_id=equipment_id,
        title=title,
        description=description,
        approval_token=approval_token,
        idempotency_key=idempotency_key,
        caller_id=caller_id,
        caller_groups=caller_groups,
        evidence=evidence,
    )


# HTTP bridge app for microservice Docker deployment
class EquipmentQueryReq(BaseModel):
    equipment_id: str
    caller_id: str
    caller_groups: list[str] = Field(default_factory=list)


class CreateTicketReq(BaseModel):
    equipment_id: str
    title: str
    description: str
    approval_token: str
    idempotency_key: str
    caller_id: str
    caller_groups: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)


def _verify_service_token(x_mcp_service_token: str = Header(default="")) -> None:
    expected = get_settings().mcp_service_token
    if expected and x_mcp_service_token != expected:
        raise HTTPException(status_code=401, detail="Invalid MCP service token")


def create_mcp_http_app(service: MaintenanceMCPService | None = None) -> FastAPI:
    from contextlib import asynccontextmanager

    def _svc() -> MaintenanceMCPService:
        return service or get_mcp_service()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if service is None:
            get_mcp_service()
        yield

    api = FastAPI(title="MaintiDoc MCP Maintenance Service", version="0.1.0", lifespan=lifespan)

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @api.post("/mcp/tools/get_equipment_history", dependencies=[Depends(_verify_service_token)])
    def http_history(req: EquipmentQueryReq) -> dict[str, Any]:
        try:
            return _svc().get_equipment_history(req.equipment_id, req.caller_id, req.caller_groups)
        except AccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @api.post("/mcp/tools/get_open_tickets", dependencies=[Depends(_verify_service_token)])
    def http_open_tickets(req: EquipmentQueryReq) -> dict[str, Any]:
        try:
            return _svc().get_open_tickets(req.equipment_id, req.caller_id, req.caller_groups)
        except AccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @api.post("/mcp/tools/create_ticket", dependencies=[Depends(_verify_service_token)])
    def http_create_ticket(req: CreateTicketReq) -> dict[str, Any]:
        try:
            return _svc().create_ticket(
                equipment_id=req.equipment_id,
                title=req.title,
                description=req.description,
                approval_token=req.approval_token,
                idempotency_key=req.idempotency_key,
                caller_id=req.caller_id,
                caller_groups=req.caller_groups,
                evidence=req.evidence,
            )
        except AccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ApprovalInvalidError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return api


app = create_mcp_http_app()


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
