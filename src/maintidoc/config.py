"""Centralised configuration using pydantic-settings and company YAML config."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class BrandingConfig(BaseModel):
    app_title: str = "MaintiDoc · Assistant Technique"
    subtitle: str = "Aide documentaire multimodale et validation humaine"
    primary_color: str = "#1B4F72"
    accent_color: str = "#D97706"
    logo_path: str = ""


class CompanyProfile(BaseModel):
    name: str = "MaintiDoc Industrial Demo"
    department: str = "Maintenance & Infrastructure"
    language: str = "fr"
    branding: BrandingConfig = Field(default_factory=BrandingConfig)
    safety_banner: str = (
        "Aide documentaire uniquement. MaintiDoc ne pilote aucun équipement, "
        "ne garantit pas un diagnostic et ne remplace pas un technicien habilité."
    )


class EquipmentFamilyConfig(BaseModel):
    id: str
    label: str
    description: str = ""
    default_groups: list[str] = Field(default_factory=lambda: ["admin"])


class AccessGroupConfig(BaseModel):
    id: str
    description: str = ""


class VersioningConfig(BaseModel):
    active_corpus_version: str = "v1.0.0"
    active_index_version: str = "idx-v1.0.0"
    active_prompt_version: str = "v1"
    active_reranker_version: str = "pretrained-base"


class CompanyConfig(BaseModel):
    company: CompanyProfile = Field(default_factory=CompanyProfile)
    equipment_families: list[EquipmentFamilyConfig] = Field(default_factory=list)
    access_groups: list[AccessGroupConfig] = Field(default_factory=list)
    out_of_scope_actions: list[str] = Field(default_factory=list)
    versioning: VersioningConfig = Field(default_factory=VersioningConfig)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_name: str = "MaintiDoc"
    log_level: str = "INFO"
    log_raw_content: bool = False
    company_config_path: Path = Path("config/company.yaml")
    sources_config_path: Path = Path("config/sources.example.yaml")
    prompts_dir: Path = Path("prompts")
    local_data_dir: Path = Path("data")

    # Security
    jwt_secret_key: str = "dev-only-change-me-in-production-32bytes-min"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480
    approval_token_ttl_seconds: int = 600
    rate_limit_per_minute: int = 30
    daily_user_quota: int = 200

    # Databases & Object Storage
    postgres_dsn: str = "sqlite:///data/maintidoc_dev.db"
    qdrant_url: str = "http://127.0.0.1:6333"
    qdrant_api_key: str = ""
    qdrant_in_memory: bool = False
    qdrant_text_collection: str = "text_elements"
    qdrant_visual_collection: str = "visual_elements"

    minio_endpoint: str = "127.0.0.1:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin_dev_pass"
    minio_secure: bool = False
    minio_bucket: str = "maintidoc-corpus"
    minio_signed_url_expiry_seconds: int = 300
    object_store_backend: Literal["minio", "local"] = "minio"

    # MLflow
    mlflow_tracking_uri: str = "http://127.0.0.1:5000"
    mlflow_experiment_name: str = "maintidoc-eval"

    # Compute & Models
    device: str = "cpu"
    hf_hub_offline: bool = False
    vlm_backend: Literal["ollama", "openai_compat", "groq", "mock"] = "ollama"
    vlm_base_url: str = "http://127.0.0.1:11434"
    vlm_api_key: str = ""
    vlm_model: str = "qwen2.5vl:3b"
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "qwen/qwen3.8-27b"
    vlm_timeout_seconds: int = 120
    vlm_max_context_tokens: int = 4096
    vlm_max_output_tokens: int = 1200
    vlm_max_images: int = 2
    vlm_image_max_side: int = 512
    visual_analysis_mode: Literal["vlm", "ocr_fast"] = "vlm"
    vlm_top_k_evidence: int = 5
    vlm_max_chars_per_evidence: int = 750
    use_llm_evidence_judge: bool = True
    max_upload_image_bytes: int = 5 * 1024 * 1024

    text_embedder_backend: Literal["bge_m3", "hash"] = "bge_m3"
    text_embedder_model: str = "BAAI/bge-m3"
    visual_embedder_backend: Literal["multilingual_clip", "hash"] = "multilingual_clip"
    visual_embedder_model: str = "sentence-transformers/clip-ViT-B-32-multilingual-v1"
    reranker_backend: Literal["passthrough", "cross_encoder"] = "cross_encoder"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    ocr_backend: Literal["rapidocr", "tesseract", "noop"] = "rapidocr"

    # Agent Budgets
    budget_max_mcp_calls: int = 3
    budget_max_llm_calls: int = 6
    budget_max_auto_seconds: int = 60

    # MCP Server
    mcp_transport: Literal["http", "inprocess"] = "http"
    mcp_server_url: str = "http://127.0.0.1:8001"
    mcp_service_token: str = "dev-mcp-service-token-change-me"

    # API & UI
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_base_url: str = "http://127.0.0.1:8000"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:8501", "http://127.0.0.1:8501"]
    )

    def model_post_init(self, __context: Any) -> None:
        if self.hf_hub_offline:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

    def load_company_config(self) -> CompanyConfig:
        if self.company_config_path.exists():
            raw: dict[str, Any] = yaml.safe_load(self.company_config_path.read_text(encoding="utf-8")) or {}
            return CompanyConfig.model_validate(raw)
        return CompanyConfig()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
