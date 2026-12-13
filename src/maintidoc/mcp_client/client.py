"""MaintiDoc MCP Client supporting in-process and authenticated HTTP calls with injection filtering."""

from __future__ import annotations

import json
from typing import Any

import httpx
from mcp_server.server import MaintenanceMCPService

from maintidoc.config import Settings
from maintidoc.core.exceptions import AccessDeniedError, ApprovalInvalidError
from maintidoc.core.models import UserPrincipal
from maintidoc.verification.injection_guard import sanitize_untrusted_text


class MaintiDocMCPClient:
    """Client adapter for MCP maintenance tools; treats all returned records as untrusted data."""

    def __init__(
        self,
        settings: Settings,
        inprocess_service: MaintenanceMCPService | None = None,
    ) -> None:
        self.settings = settings
        self.inprocess_service = inprocess_service

    def _sanitize_records(
        self, records: list[dict[str, Any]], label: str
    ) -> tuple[list[dict[str, Any]], list[str]]:
        signals: list[str] = []
        cleaned: list[dict[str, Any]] = []
        for rec in records:
            copy_rec = dict(rec)
            for field in ("title", "description"):
                if isinstance(copy_rec.get(field), str):
                    txt, sigs = sanitize_untrusted_text(copy_rec[field], source_label=label)
                    copy_rec[field] = txt
                    signals.extend(sigs)
            cleaned.append(copy_rec)
        return cleaned, signals

    def get_equipment_history(
        self, equipment_id: str, user: UserPrincipal
    ) -> tuple[list[dict[str, Any]], list[str]]:
        if self.settings.mcp_transport == "inprocess" and self.inprocess_service is not None:
            res = self.inprocess_service.get_equipment_history(
                equipment_id, user.user_id, user.groups
            )
        else:
            res = self._post(
                "/mcp/tools/get_equipment_history",
                {
                    "equipment_id": equipment_id,
                    "caller_id": user.user_id,
                    "caller_groups": user.groups,
                },
            )
        return self._sanitize_records(res.get("history", []), label="mcp_history")

    def get_open_tickets(
        self, equipment_id: str, user: UserPrincipal
    ) -> tuple[list[dict[str, Any]], list[str]]:
        if self.settings.mcp_transport == "inprocess" and self.inprocess_service is not None:
            res = self.inprocess_service.get_open_tickets(
                equipment_id, user.user_id, user.groups
            )
        else:
            res = self._post(
                "/mcp/tools/get_open_tickets",
                {
                    "equipment_id": equipment_id,
                    "caller_id": user.user_id,
                    "caller_groups": user.groups,
                },
            )
        return self._sanitize_records(res.get("open_tickets", []), label="mcp_tickets")

    def create_ticket(
        self,
        *,
        equipment_id: str,
        title: str,
        description: str,
        approval_token: str,
        idempotency_key: str,
        user: UserPrincipal,
        evidence: list[str] | None = None,
    ) -> dict[str, Any]:
        if self.settings.mcp_transport == "inprocess" and self.inprocess_service is not None:
            return self.inprocess_service.create_ticket(
                equipment_id=equipment_id,
                title=title,
                description=description,
                approval_token=approval_token,
                idempotency_key=idempotency_key,
                caller_id=user.user_id,
                caller_groups=user.groups,
                evidence=evidence,
            )
        return self._post(
            "/mcp/tools/create_ticket",
            {
                "equipment_id": equipment_id,
                "title": title,
                "description": description,
                "approval_token": approval_token,
                "idempotency_key": idempotency_key,
                "caller_id": user.user_id,
                "caller_groups": user.groups,
                "evidence": list(evidence or []),
            },
        )

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = self.settings.mcp_server_url.rstrip("/") + path
        headers = {"X-MCP-Service-Token": self.settings.mcp_service_token}
        with httpx.Client(timeout=100) as client:
            resp = client.post(url, json=payload, headers=headers)
            if resp.status_code == 403:
                raise AccessDeniedError(resp.json().get("detail", "Access denied"))
            if resp.status_code == 400:
                raise ApprovalInvalidError(resp.json().get("detail", "Approval invalid"))
            resp.raise_for_status()
            return dict(resp.json())

    def health_check(self) -> bool:
        if self.settings.mcp_transport == "inprocess" and self.inprocess_service is not None:
            return True
        try:
            url = self.settings.mcp_server_url.rstrip("/") + "/health"
            with httpx.Client(timeout=100) as client:
                return client.get(url).status_code == 200
        except Exception:
            return False

    @staticmethod
    def format_for_prompt(history: list[dict[str, Any]], open_tickets: list[dict[str, Any]]) -> str:
        if not history and not open_tickets:
            return "Aucun historique ou ticket ouvert récupéré."
        return json.dumps(
            {"history": history, "open_tickets": open_tickets},
            ensure_ascii=False,
            indent=2,
        )
