"""Typed HTTP client for MaintiDoc FastAPI backend (decoupled UI adapter)."""

from __future__ import annotations

from typing import Any

import httpx


class MaintiDocAPIClient:
    def __init__(self, base_url: str, token: str = "") -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def get_public_config(self) -> dict[str, Any]:
        with httpx.Client(timeout=10) as client:
            r = client.get(f"{self.base_url}/api/v1/config/public")
            r.raise_for_status()
            return dict(r.json())

    def login(self, username: str, password: str) -> dict[str, Any]:
        with httpx.Client(timeout=10) as client:
            r = client.post(
                f"{self.base_url}/api/v1/auth/login",
                json={"username": username, "password": password},
            )
            r.raise_for_status()
            data = dict(r.json())
            self.token = data["access_token"]
            return data

    def health(self) -> dict[str, Any]:
        with httpx.Client(timeout=10) as client:
            r = client.get(f"{self.base_url}/api/v1/health")
            r.raise_for_status()
            return dict(r.json())

    def ask(
        self,
        *,
        question: str,
        image_bytes: bytes | None = None,
        image_name: str = "photo.png",
        equipment_family: str | None = None,
        equipment_id: str | None = None,
        include_visual: bool = True,
    ) -> dict[str, Any]:
        data: dict[str, Any] = {
            "question": question,
            "include_visual": str(include_visual).lower(),
        }
        if equipment_family:
            data["equipment_family"] = equipment_family
        if equipment_id:
            data["equipment_id"] = equipment_id
        files = {"image": (image_name, image_bytes, "image/png")} if image_bytes else None
        with httpx.Client(timeout=300) as client:
            r = client.post(
                f"{self.base_url}/api/v1/ask",
                headers=self._headers(),
                data=data,
                files=files,
            )
            r.raise_for_status()
            return dict(r.json())

    def decide_approval(
        self,
        trace_id: str,
        *,
        approved: bool,
        equipment_id: str | None = None,
        title: str | None = None,
        description: str | None = None,
        evidence: list[str] | None = None,
        reason: str = "",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"approved": approved, "reason": reason}
        if equipment_id is not None:
            payload["equipment_id"] = equipment_id
        if title is not None:
            payload["title"] = title
        if description is not None:
            payload["description"] = description
        if evidence is not None:
            payload["evidence"] = evidence
        with httpx.Client(timeout=30) as client:
            r = client.post(
                f"{self.base_url}/api/v1/approvals/{trace_id}/decide",
                headers=self._headers(),
                json=payload,
            )
            r.raise_for_status()
            return dict(r.json())

    def fetch_signed_asset(self, preview_url: str) -> bytes:
        full_url = (
            preview_url if preview_url.startswith("http") else f"{self.base_url}{preview_url}"
        )
        with httpx.Client(timeout=15) as client:
            r = client.get(full_url, headers=self._headers())
            r.raise_for_status()
            return r.content

    def list_sources(self) -> list[dict[str, Any]]:
        with httpx.Client(timeout=15) as client:
            r = client.get(f"{self.base_url}/api/v1/admin/sources", headers=self._headers())
            r.raise_for_status()
            return list(r.json().get("sources", []))

    def _post_source_upload(
        self,
        path: str,
        *,
        document_id: str,
        title: str,
        equipment_family: str,
        allowed_groups: str,
        expected_revision: str,
        equipment_ids: str,
        pdf_bytes: bytes,
        filename: str,
        timeout: int,
    ) -> dict[str, Any]:
        with httpx.Client(timeout=timeout) as client:
            r = client.post(
                f"{self.base_url}{path}",
                headers=self._headers(),
                data={
                    "document_id": document_id,
                    "title": title,
                    "equipment_family": equipment_family,
                    "allowed_groups": allowed_groups,
                    "expected_revision": expected_revision,
                    "equipment_ids": equipment_ids,
                },
                files={"file": (filename, pdf_bytes, "application/pdf")},
            )
            r.raise_for_status()
            return dict(r.json())

    def inject_source(
        self,
        *,
        document_id: str,
        title: str,
        equipment_family: str,
        allowed_groups: str,
        expected_revision: str,
        equipment_ids: str,
        pdf_bytes: bytes,
        filename: str,
    ) -> dict[str, Any]:
        return self._post_source_upload(
            "/api/v1/admin/sources/inject",
            document_id=document_id,
            title=title,
            equipment_family=equipment_family,
            allowed_groups=allowed_groups,
            expected_revision=expected_revision,
            equipment_ids=equipment_ids,
            pdf_bytes=pdf_bytes,
            filename=filename,
            timeout=600,
        )

    def inject_source_async(
        self,
        *,
        document_id: str,
        title: str,
        equipment_family: str,
        allowed_groups: str,
        expected_revision: str,
        equipment_ids: str,
        pdf_bytes: bytes,
        filename: str,
    ) -> dict[str, Any]:
        return self._post_source_upload(
            "/api/v1/admin/sources/inject-async",
            document_id=document_id,
            title=title,
            equipment_family=equipment_family,
            allowed_groups=allowed_groups,
            expected_revision=expected_revision,
            equipment_ids=equipment_ids,
            pdf_bytes=pdf_bytes,
            filename=filename,
            timeout=60,
        )

    def get_ingest_job(self, job_id: str) -> dict[str, Any]:
        with httpx.Client(timeout=15) as client:
            r = client.get(
                f"{self.base_url}/api/v1/admin/sources/jobs/{job_id}",
                headers=self._headers(),
            )
            r.raise_for_status()
            return dict(r.json())

    def sync_connectors(self) -> dict[str, Any]:
        with httpx.Client(timeout=600) as client:
            r = client.post(
                f"{self.base_url}/api/v1/admin/sources/sync-connectors",
                headers=self._headers(),
            )
            r.raise_for_status()
            return dict(r.json())

    def inspect_source_elements(self, document_id: str) -> list[dict[str, Any]]:
        with httpx.Client(timeout=15) as client:
            r = client.get(
                f"{self.base_url}/api/v1/admin/sources/{document_id}/elements",
                headers=self._headers(),
            )
            r.raise_for_status()
            return list(r.json().get("elements", []))

    def update_source(self, document_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with httpx.Client(timeout=20) as client:
            r = client.patch(
                f"{self.base_url}/api/v1/admin/sources/{document_id}",
                headers=self._headers(),
                json=payload,
            )
            r.raise_for_status()
            return dict(r.json())

    def delete_source(self, document_id: str) -> dict[str, Any]:
        with httpx.Client(timeout=20) as client:
            r = client.delete(
                f"{self.base_url}/api/v1/admin/sources/{document_id}",
                headers=self._headers(),
            )
            r.raise_for_status()
            return dict(r.json())

    def monitoring_overview(self) -> dict[str, Any]:
        with httpx.Client(timeout=15) as client:
            r = client.get(
                f"{self.base_url}/api/v1/admin/monitoring/overview",
                headers=self._headers(),
            )
            r.raise_for_status()
            return dict(r.json())

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        with httpx.Client(timeout=15) as client:
            r = client.get(
                f"{self.base_url}/api/v1/admin/monitoring/runs",
                headers=self._headers(),
                params={"limit": limit},
            )
            r.raise_for_status()
            return list(r.json().get("runs", []))

    def list_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        with httpx.Client(timeout=15) as client:
            r = client.get(
                f"{self.base_url}/api/v1/admin/monitoring/audit",
                headers=self._headers(),
                params={"limit": limit},
            )
            r.raise_for_status()
            return list(r.json().get("events", []))

    def switch_versions(self, payload: dict[str, Any]) -> dict[str, Any]:
        with httpx.Client(timeout=15) as client:
            r = client.post(
                f"{self.base_url}/api/v1/admin/monitoring/versions",
                headers=self._headers(),
                json=payload,
            )
            r.raise_for_status()
            return dict(r.json())

    def list_users(self) -> dict[str, Any]:
        with httpx.Client(timeout=15) as client:
            r = client.get(f"{self.base_url}/api/v1/admin/users", headers=self._headers())
            r.raise_for_status()
            return dict(r.json())

    def create_user(self, payload: dict[str, Any]) -> dict[str, Any]:
        with httpx.Client(timeout=15) as client:
            r = client.post(
                f"{self.base_url}/api/v1/admin/users",
                headers=self._headers(),
                json=payload,
            )
            r.raise_for_status()
            return dict(r.json())

    def update_user(self, user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with httpx.Client(timeout=15) as client:
            r = client.patch(
                f"{self.base_url}/api/v1/admin/users/{user_id}",
                headers=self._headers(),
                json=payload,
            )
            r.raise_for_status()
            return dict(r.json())
