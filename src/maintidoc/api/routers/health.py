"""Health and readiness endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from maintidoc.api.deps import APIServices, get_services

router = APIRouter(tags=["health"])


@router.get("/api/v1/health")
def health(services: APIServices = Depends(get_services)) -> dict[str, Any]:
    db_ok = False
    try:
        with services.container.db.SessionLocal() as session:
            session.execute(__import__("sqlalchemy").text("SELECT 1"))
            db_ok = True
    except Exception:
        db_ok = False

    qdrant_ok = services.container.vector_store.health_check()
    storage_ok = services.container.object_store.health_check()
    vlm_ok = services.vlm_client.health_check()
    mcp_ok = services.mcp_client.health_check()

    overall = "ok" if (db_ok and qdrant_ok and storage_ok) else "degraded"
    return {
        "status": overall,
        "components": {
            "database": db_ok,
            "qdrant": qdrant_ok,
            "object_store": storage_ok,
            "vlm": vlm_ok,
            "mcp": mcp_ok,
        },
        "vlm_model": services.vlm_client.model_name,
    }
