"""Moderator & Admin RAG Source Management API (inject, inspect, update, reindex, remove)."""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from maintidoc.api.deps import APIServices, get_services, require_moderator
from maintidoc.api.schemas import SourceUpdateRequest
from maintidoc.core.models import DocumentManifest, SourceStatus, UserPrincipal
from maintidoc.db.models import DocumentRow, ElementRow
from maintidoc.ingestion.connectors import discover_manifests
from maintidoc.security.audit import AuditLogger

router = APIRouter(prefix="/api/v1/admin/sources", tags=["admin-sources"])
_JOBS_LOCK = threading.Lock()


def _get_jobs_store(request: Request) -> dict[str, dict[str, Any]]:
    store = getattr(request.app.state, "ingest_jobs", None)
    if store is None:
        store = {}
        request.app.state.ingest_jobs = store
    return store


def _build_manifest(
    *,
    document_id: str,
    title: str,
    equipment_family: str,
    allowed_groups: str,
    expected_revision: str | None,
    equipment_ids: str,
    synthetic: bool,
    notes: str,
) -> DocumentManifest:
    groups = [g.strip() for g in allowed_groups.split(",") if g.strip()]
    eq_ids = [e.strip() for e in equipment_ids.split(",") if e.strip()]
    return DocumentManifest(
        document_id=document_id.strip(),
        title=title.strip(),
        expected_revision=expected_revision.strip() if expected_revision else None,
        equipment_family=equipment_family.strip(),
        equipment_ids=eq_ids,
        allowed_groups=groups or ["admin"],
        synthetic=synthetic,
        notes=notes,
    )


def _execute_ingest(
    services: APIServices,
    user: UserPrincipal,
    pdf_bytes: bytes,
    manifest: DocumentManifest,
) -> dict[str, Any]:
    res = services.container.ingestion.ingest_document(pdf_bytes, manifest)
    AuditLogger(services.container.db).log_event(
        event_type="source_management",
        action="inject_source",
        outcome="allowed",
        user_id=user.user_id,
        resource=manifest.document_id,
        metadata={
            "revision": res.revision,
            "revision_mismatch": res.revision_mismatch,
            "element_count": res.element_count,
        },
    )
    return {
        "document_id": res.document_id,
        "revision": res.revision,
        "detected_revision": res.detected_revision,
        "revision_mismatch": res.revision_mismatch,
        "revision_note": res.revision_note,
        "page_count": res.page_count,
        "figure_count": res.figure_count,
        "table_count": res.table_count,
        "element_count": res.element_count,
        "pii_redactions": res.pii_redactions,
    }


@router.get("")
def list_sources(
    _user: UserPrincipal = Depends(require_moderator),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    with services.container.db.SessionLocal() as session:
        docs = session.query(DocumentRow).order_by(DocumentRow.updated_at.desc()).all()
        items = [
            {
                "document_id": d.document_id,
                "title": d.title,
                "revision": d.revision,
                "detected_revision": d.detected_revision,
                "revision_mismatch": d.revision_mismatch,
                "equipment_family": d.equipment_family,
                "equipment_ids": d.equipment_ids,
                "allowed_groups": d.allowed_groups,
                "status": d.status,
                "synthetic": d.synthetic,
                "page_count": d.page_count,
                "element_count": d.element_count,
                "corpus_version": d.corpus_version,
                "index_version": d.index_version,
                "notes": d.notes,
                "updated_at": d.updated_at.isoformat() if d.updated_at else None,
            }
            for d in docs
        ]
    return {"sources": items}


@router.post("/inject")
async def inject_source(
    document_id: str = Form(...),
    title: str = Form(...),
    equipment_family: str = Form(...),
    allowed_groups: str = Form("lead_maintenance,admin"),
    expected_revision: str | None = Form(default=None),
    equipment_ids: str = Form(default=""),
    synthetic: bool = Form(default=False),
    notes: str = Form(default=""),
    file: UploadFile = File(...),
    user: UserPrincipal = Depends(require_moderator),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    pdf_bytes = await file.read()
    if not pdf_bytes.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Le fichier téléversé doit être un PDF valide.")

    manifest = _build_manifest(
        document_id=document_id,
        title=title,
        equipment_family=equipment_family,
        allowed_groups=allowed_groups,
        expected_revision=expected_revision,
        equipment_ids=equipment_ids,
        synthetic=synthetic,
        notes=notes,
    )
    return await run_in_threadpool(_execute_ingest, services, user, pdf_bytes, manifest)


@router.post("/inject-async", status_code=202)
async def inject_source_async(
    request: Request,
    document_id: str = Form(...),
    title: str = Form(...),
    equipment_family: str = Form(...),
    allowed_groups: str = Form("lead_maintenance,admin"),
    expected_revision: str | None = Form(default=None),
    equipment_ids: str = Form(default=""),
    synthetic: bool = Form(default=False),
    notes: str = Form(default=""),
    file: UploadFile = File(...),
    user: UserPrincipal = Depends(require_moderator),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    pdf_bytes = await file.read()
    if not pdf_bytes.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Le fichier téléversé doit être un PDF valide.")

    manifest = _build_manifest(
        document_id=document_id,
        title=title,
        equipment_family=equipment_family,
        allowed_groups=allowed_groups,
        expected_revision=expected_revision,
        equipment_ids=equipment_ids,
        synthetic=synthetic,
        notes=notes,
    )
    job_id = f"job_{uuid.uuid4().hex[:12]}"
    jobs = _get_jobs_store(request)
    started = time.monotonic()
    with _JOBS_LOCK:
        jobs[job_id] = {
            "job_id": job_id,
            "document_id": manifest.document_id,
            "status": "running",
            "started_at": started,
            "elapsed_seconds": 0.0,
            "result": None,
            "error": None,
        }

    def _worker() -> None:
        try:
            res = _execute_ingest(services, user, pdf_bytes, manifest)
            with _JOBS_LOCK:
                jobs[job_id]["status"] = "completed"
                jobs[job_id]["elapsed_seconds"] = round(time.monotonic() - started, 1)
                jobs[job_id]["result"] = res
        except Exception as exc:
            with _JOBS_LOCK:
                jobs[job_id]["status"] = "failed"
                jobs[job_id]["elapsed_seconds"] = round(time.monotonic() - started, 1)
                jobs[job_id]["error"] = str(exc)

    threading.Thread(target=_worker, name=f"maintidoc-{job_id}", daemon=True).start()
    return {"job_id": job_id, "document_id": manifest.document_id, "status": "running"}


@router.get("/jobs/{job_id}")
def get_ingest_job(
    job_id: str,
    request: Request,
    _user: UserPrincipal = Depends(require_moderator),
) -> dict[str, Any]:
    jobs = _get_jobs_store(request)
    with _JOBS_LOCK:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Tâche d'indexation introuvable.")
        out = dict(job)
        if out["status"] == "running":
            out["elapsed_seconds"] = round(time.monotonic() - float(out["started_at"]), 1)
        out.pop("started_at", None)
        return out


@router.post("/sync-connectors")
def sync_connectors(
    manifests_dir: str = "corpus/manifests",
    user: UserPrincipal = Depends(require_moderator),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    manifests = discover_manifests(Path(manifests_dir))
    synced: list[dict[str, Any]] = []
    for m in manifests:
        pdf_path = Path(m.file_path)
        if not pdf_path.exists():
            continue
        res = services.container.ingestion.ingest_document(pdf_path.read_bytes(), m)
        synced.append({"document_id": res.document_id, "element_count": res.element_count})
    AuditLogger(services.container.db).log_event(
        event_type="source_management",
        action="sync_connectors",
        outcome="allowed",
        user_id=user.user_id,
        metadata={"synced_count": len(synced)},
    )
    return {"synced": synced}


@router.get("/{document_id}/elements")
def inspect_source_elements(
    document_id: str,
    _user: UserPrincipal = Depends(require_moderator),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    with services.container.db.SessionLocal() as session:
        doc = session.get(DocumentRow, document_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="Source introuvable.")
        elems = (
            session.query(ElementRow)
            .filter(ElementRow.document_id == document_id)
            .order_by(ElementRow.page.asc(), ElementRow.id.asc())
            .all()
        )
        items = [
            {
                "element_id": e.element_id,
                "element_type": e.element_type,
                "page": e.page,
                "figure_id": e.figure_id,
                "parent_element_id": e.parent_element_id,
                "text_preview": (e.text or "")[:300],
                "metadata": e.metadata_json,
            }
            for e in elems
        ]
    return {"document_id": document_id, "elements": items}


@router.patch("/{document_id}")
def update_source(
    document_id: str,
    body: SourceUpdateRequest,
    user: UserPrincipal = Depends(require_moderator),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    try:
        doc = services.container.ingestion.update_source_metadata(
            document_id,
            title=body.title,
            allowed_groups=body.allowed_groups,
            equipment_family=body.equipment_family,
            status=SourceStatus(body.status) if body.status else None,
            notes=body.notes,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    AuditLogger(services.container.db).log_event(
        event_type="source_management",
        action="update_source",
        outcome="allowed",
        user_id=user.user_id,
        resource=document_id,
        metadata=json.loads(body.model_dump_json(exclude_none=True)),
    )
    return {
        "document_id": doc.document_id,
        "title": doc.title,
        "allowed_groups": doc.allowed_groups,
        "equipment_family": doc.equipment_family,
        "status": doc.status,
    }


@router.delete("/{document_id}")
def remove_source(
    document_id: str,
    user: UserPrincipal = Depends(require_moderator),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    deleted = services.container.ingestion.delete_source(document_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Source introuvable.")
    AuditLogger(services.container.db).log_event(
        event_type="source_management",
        action="delete_source",
        outcome="allowed",
        user_id=user.user_id,
        resource=document_id,
    )
    return {"deleted": True, "document_id": document_id}
