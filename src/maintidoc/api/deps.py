"""FastAPI dependencies for service container, JWT authentication, and RBAC."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from mcp_server.server import MaintenanceMCPService

from maintidoc.agent.graph import MaintiDocAgent
from maintidoc.config import Settings, get_settings
from maintidoc.core.container import AppContainer, build_container
from maintidoc.core.exceptions import AccessDeniedError
from maintidoc.core.interfaces import VLMClient
from maintidoc.core.models import UserPrincipal, UserRole
from maintidoc.llm.prompts_loader import PromptRegistry
from maintidoc.llm.vlm_client import MockVLMClient, OllamaVLMClient, OpenAICompatVLMClient
from maintidoc.mcp_client.client import MaintiDocMCPClient
from maintidoc.security.auth import decode_access_token, seed_default_users_and_groups
from maintidoc.security.rbac import require_roles

_BEARER = HTTPBearer(auto_error=False)


def build_vlm_client(settings: Settings) -> VLMClient:
    if settings.vlm_backend == "mock":
        return MockVLMClient()
    if settings.vlm_backend == "groq":
        base_url = (
            settings.vlm_base_url
            if (settings.vlm_base_url and "11434" not in settings.vlm_base_url)
            else settings.groq_base_url
        )
        api_key = settings.vlm_api_key or settings.groq_api_key
        # If VLM_MODEL still holds an Ollama tag (e.g. "qwen2.5vl:3b"), use GROQ_MODEL.
        model_name = (
            settings.vlm_model
            if (settings.vlm_model and ":" not in settings.vlm_model)
            else settings.groq_model
        )
        return OpenAICompatVLMClient(
            settings,
            base_url=base_url,
            api_key=api_key,
            model_name=model_name,
        )
    if settings.vlm_backend == "openai_compat":
        return OpenAICompatVLMClient(settings)
    return OllamaVLMClient(settings)


@dataclass
class APIServices:
    settings: Settings
    container: AppContainer
    vlm_client: VLMClient
    prompts: PromptRegistry
    mcp_client: MaintiDocMCPClient
    agent: MaintiDocAgent


def create_api_services(
    settings: Settings | None = None,
    *,
    vlm_client: VLMClient | None = None,
) -> APIServices:
    cfg = settings or get_settings()
    container = build_container(cfg)
    seed_default_users_and_groups(container.db)
    vlm = vlm_client or build_vlm_client(cfg)
    prompts = PromptRegistry(cfg.prompts_dir)
    inproc_mcp = MaintenanceMCPService(container.db) if cfg.mcp_transport == "inprocess" else None
    mcp_client = MaintiDocMCPClient(cfg, inprocess_service=inproc_mcp)
    agent = MaintiDocAgent(
        settings=cfg,
        db=container.db,
        retriever=container.retriever,
        object_store=container.object_store,
        vlm_client=vlm,
        prompts=prompts,
        mcp_client=mcp_client,
        ocr_engine=container.ocr_engine,
        use_llm_evidence_judge=(True if cfg.vlm_backend == "mock" else cfg.use_llm_evidence_judge),
    )
    return APIServices(
        settings=cfg,
        container=container,
        vlm_client=vlm,
        prompts=prompts,
        mcp_client=mcp_client,
        agent=agent,
    )


def get_services(request: Request) -> APIServices:
    return request.app.state.services  # type: ignore[no-any-return]


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_BEARER),
    services: APIServices = Depends(get_services),
) -> UserPrincipal:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authentification Bearer requise.")
    try:
        return decode_access_token(credentials.credentials, services.settings)
    except AccessDeniedError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


def require_moderator(user: UserPrincipal = Depends(get_current_user)) -> UserPrincipal:
    try:
        require_roles(user, UserRole.MODERATOR, UserRole.ADMIN)
        return user
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def require_admin(user: UserPrincipal = Depends(get_current_user)) -> UserPrincipal:
    try:
        require_roles(user, UserRole.ADMIN)
        return user
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
