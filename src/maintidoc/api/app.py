"""FastAPI application factory with CORS, OpenAPI docs, and configurable services."""

from __future__ import annotations

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from maintidoc.api.deps import APIServices, create_api_services
from maintidoc.api.routers import (
    admin_monitoring,
    admin_sources,
    admin_users,
    ask,
    auth,
    documents,
    health,
)
from maintidoc.config import Settings, get_settings
from maintidoc.logging import configure_logging


def create_app(
    settings: Settings | None = None,
    services: APIServices | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    app = FastAPI(
        title="MaintiDoc Commercial API",
        version="0.1.0",
        description=(
            "API multimodale et agentique pour la maintenance industrielle : "
            "RAG hybride avec contrôle d'accès, vérification de citations, historique MCP, "
            "validation humaine de tickets et console d'administration des sources."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.services = services or create_api_services(cfg)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(ask.router)
    app.include_router(documents.router)
    app.include_router(admin_sources.router)
    app.include_router(admin_monitoring.router)
    app.include_router(admin_users.router)
    return app


app = create_app()


def main() -> None:
    cfg = get_settings()
    uvicorn.run("maintidoc.api.app:app", host=cfg.api_host, port=cfg.api_port, reload=False)


if __name__ == "__main__":
    main()
