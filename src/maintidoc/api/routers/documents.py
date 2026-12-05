"""ACL-checked document metadata and signed-URL blob serving endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from maintidoc.api.deps import APIServices, get_current_user, get_services
from maintidoc.core.exceptions import AccessDeniedError
from maintidoc.core.models import UserPrincipal
from maintidoc.db.models import DocumentRow, ElementRow
from maintidoc.security.audit import AuditLogger
from maintidoc.security.rbac import assert_document_access
from maintidoc.storage.object_store import LocalObjectStore

router = APIRouter(tags=["documents"])


@router.get("/api/v1/documents/blob")
def get_signed_local_blob(
    key: str = Query(...),
    exp: int = Query(...),
    sig: str = Query(...),
    user: UserPrincipal = Depends(get_current_user),
    services: APIServices = Depends(get_services),
) -> Response:
    """Serve local object blobs only with valid HMAC signature + authenticated group ACL."""
    store = services.container.object_store
    if not isinstance(store, LocalObjectStore):
        raise HTTPException(status_code=400, detail="Signed blob proxy only used for local storage.")
    if not store.verify_signed_params(key, exp, sig):
        raise HTTPException(status_code=403, detail="URL signée invalide ou expirée.")

    parts = key.split("/")
    if len(parts) >= 2 and parts[0] == "sources":
        doc_id = parts[1]
        with services.container.db.SessionLocal() as session:
            doc = session.get(DocumentRow, doc_id)
            if doc is None:
                raise HTTPException(status_code=404, detail="Document introuvable.")
            try:
                assert_document_access(user, doc.allowed_groups, doc_id)
            except AccessDeniedError as exc:
                AuditLogger(services.container.db).log_event(
                    event_type="document_access",
                    action="blob_read",
                    outcome="denied",
                    user_id=user.user_id,
                    resource=key,
                )
                raise HTTPException(status_code=403, detail=str(exc)) from exc

    data = store.get_bytes(key)
    media = "application/pdf" if key.endswith(".pdf") else "image/png"
    return Response(content=data, media_type=media)


@router.get("/api/v1/documents/{document_id}")
def get_document_details(
    document_id: str,
    user: UserPrincipal = Depends(get_current_user),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    with services.container.db.SessionLocal() as session:
        doc = session.get(DocumentRow, document_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="Document introuvable.")
        try:
            assert_document_access(user, doc.allowed_groups, document_id)
        except AccessDeniedError as exc:
            AuditLogger(services.container.db).log_event(
                event_type="document_access",
                action="get_document",
                outcome="denied",
                user_id=user.user_id,
                resource=document_id,
            )
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        signed_pdf = services.container.object_store.get_signed_url(
            doc.source_object_key,
            expires_seconds=services.settings.minio_signed_url_expiry_seconds,
        )
        return {
            "document_id": doc.document_id,
            "title": doc.title,
            "revision": doc.revision,
            "equipment_family": doc.equipment_family,
            "equipment_ids": doc.equipment_ids,
            "status": doc.status,
            "page_count": doc.page_count,
            "signed_pdf_url": signed_pdf,
        }


@router.get("/api/v1/documents/{document_id}/elements/{element_id}/preview")
def get_element_preview(
    document_id: str,
    element_id: str,
    user: UserPrincipal = Depends(get_current_user),
    services: APIServices = Depends(get_services),
) -> dict[str, Any]:
    with services.container.db.SessionLocal() as session:
        doc = session.get(DocumentRow, document_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="Document introuvable.")
        try:
            assert_document_access(user, doc.allowed_groups, document_id)
        except AccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        elem = (
            session.query(ElementRow)
            .filter(ElementRow.document_id == document_id, ElementRow.element_id == element_id)
            .first()
        )
        if elem is None:
            raise HTTPException(status_code=404, detail="Élément introuvable.")

        signed = ""
        if elem.source_object_key:
            signed = services.container.object_store.get_signed_url(
                elem.source_object_key,
                expires_seconds=services.settings.minio_signed_url_expiry_seconds,
            )
        return {
            "document_id": elem.document_id,
            "element_id": elem.element_id,
            "element_type": elem.element_type,
            "page": elem.page,
            "figure_id": elem.figure_id,
            "text": elem.text,
            "bbox": elem.bbox,
            "signed_preview_url": signed,
        }
