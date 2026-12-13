"""Phase 6 API tests: Auth, Technician /ask & approvals, Moderator source injection/update/delete, Admin monitoring & RBAC."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from maintidoc.api.app import create_app
from maintidoc.api.deps import create_api_services
from maintidoc.config import Settings
from maintidoc.llm.vlm_client import MockVLMClient

PDF_PATH = Path("corpus/raw/Manuel_Maintenance_SAN_Projet_Integrateur.pdf")


def _make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        app_env="test",
        postgres_dsn=f"sqlite:///{tmp_path / 'api.db'}",
        local_data_dir=tmp_path,
        object_store_backend="local",
        qdrant_in_memory=True,
        text_embedder_backend="hash",
        visual_embedder_backend="hash",
        reranker_backend="passthrough",
        ocr_backend="noop",
        vlm_backend="mock",
        mcp_transport="inprocess",
    )
    services = create_api_services(settings, vlm_client=MockVLMClient())
    app = create_app(settings, services=services)
    return TestClient(app)


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.integration
def test_commercial_api_roles_sources_monitoring_and_approvals(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # 1. Public white-label config
    cfg = client.get("/api/v1/config/public")
    assert cfg.status_code == 200
    assert "equipment_families" in cfg.json()

    # 2. Health check
    h = client.get("/api/v1/health")
    assert h.status_code == 200
    assert h.json()["components"]["database"] is True

    tech_san_hdr = _login(client, "tech_san", "TechSan!2026")
    tech_energy_hdr = _login(client, "tech_energy", "TechEnergy!2026")
    mod_hdr = _login(client, "moderator", "Moderator!2026")
    admin_hdr = _login(client, "admin", "AdminMaintiDoc!2026")

    # 3. Technician cannot inject sources or access admin monitoring
    r_forbidden = client.get("/api/v1/admin/sources", headers=tech_san_hdr)
    assert r_forbidden.status_code == 403
    r_forbidden_users = client.get("/api/v1/admin/users", headers=mod_hdr)
    assert r_forbidden_users.status_code == 403

    # 4. Moderator injects SAN-MAN-001 via API
    r_inj = client.post(
        "/api/v1/admin/sources/inject",
        headers=mod_hdr,
        data={
            "document_id": "SAN-MAN-001",
            "title": "Manuel SAN-LAB 2000",
            "equipment_family": "SAN",
            "allowed_groups": "tech_san,lead_maintenance,admin",
            "expected_revision": "1.1",
            "equipment_ids": "SAN-LAB-2000",
        },
        files={"file": ("san.pdf", PDF_PATH.read_bytes(), "application/pdf")},
    )
    assert r_inj.status_code == 200, r_inj.text
    assert r_inj.json()["revision_mismatch"] is True

    # 5. Technician SAN asks + prepares ticket + approves via /approvals/{trace_id}/decide
    r_ask = client.post(
        "/api/v1/ask",
        headers=tech_san_hdr,
        data={
            "question": "Que signifie AL-01 sur SAN-LAB-2000 ? Prépare un ticket.",
            "include_visual": "true",
        },
    )
    assert r_ask.status_code == 200, r_ask.text
    ask_data = r_ask.json()
    assert ask_data["status"] == "answered"
    assert ask_data["awaiting_approval"] is True
    assert len(ask_data["response"]["citations"]) >= 1

    # 6. Signed URL access check: tech_energy denied from reading SAN-MAN-001 doc or blob
    r_doc_denied = client.get("/api/v1/documents/SAN-MAN-001", headers=tech_energy_hdr)
    assert r_doc_denied.status_code == 403

    r_doc_ok = client.get("/api/v1/documents/SAN-MAN-001", headers=tech_san_hdr)
    assert r_doc_ok.status_code == 200
    signed_pdf_url = r_doc_ok.json()["signed_pdf_url"]
    assert client.get(signed_pdf_url, headers=tech_energy_hdr).status_code == 403
    assert client.get(signed_pdf_url, headers=tech_san_hdr).status_code == 200

    # Approve ticket creation
    r_dec = client.post(
        f"/api/v1/approvals/{ask_data['trace_id']}/decide",
        headers=tech_san_hdr,
        json={"approved": True},
    )
    assert r_dec.status_code == 200
    assert r_dec.json()["ticket_result"]["created"] is True

    # 7. Admin monitoring overview & audit log & user management
    ov = client.get("/api/v1/admin/monitoring/overview", headers=admin_hdr)
    assert ov.status_code == 200
    assert ov.json()["metrics"]["total_runs"] >= 1
    assert ov.json()["security"]["access_denials"] >= 1

    r_new_user = client.post(
        "/api/v1/admin/users",
        headers=admin_hdr,
        json={
            "username": "tech_san_2",
            "password": "StrongPassword!99",
            "role": "technician",
            "groups": ["all", "tech_san"],
            "daily_quota": 100,
        },
    )
    assert r_new_user.status_code == 200

    # 8. Moderator updates & deletes source cleanly
    r_patch = client.patch(
        "/api/v1/admin/sources/SAN-MAN-001",
        headers=mod_hdr,
        json={"status": "disabled"},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["status"] == "disabled"

    r_del = client.delete("/api/v1/admin/sources/SAN-MAN-001", headers=mod_hdr)
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True

    # 9. Moderator async source injection & job polling
    import time

    r_async = client.post(
        "/api/v1/admin/sources/inject-async",
        headers=mod_hdr,
        data={
            "document_id": "SAN-ASYNC-TEST",
            "title": "Test Async Ingestion",
            "equipment_family": "SAN",
            "allowed_groups": "tech_san,admin",
            "expected_revision": "1.1",
            "equipment_ids": "SAN-LAB-2000",
        },
        files={"file": ("san.pdf", PDF_PATH.read_bytes(), "application/pdf")},
    )
    assert r_async.status_code == 202, r_async.text
    job_id = r_async.json()["job_id"]
    job_data = {}
    for _ in range(200):
        r_job = client.get(f"/api/v1/admin/sources/jobs/{job_id}", headers=mod_hdr)
        assert r_job.status_code == 200
        job_data = r_job.json()
        if job_data["status"] in ("completed", "failed"):
            break
        time.sleep(0.25)
    assert job_data["status"] == "completed", job_data
    assert job_data["result"]["document_id"] == "SAN-ASYNC-TEST"
