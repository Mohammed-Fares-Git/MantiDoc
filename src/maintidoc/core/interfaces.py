"""Modular Protocol interfaces so backends can be swapped or extended cleanly."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from maintidoc.core.models import ElementRecord, RetrievalHit


@runtime_checkable
class TextEmbedder(Protocol):
    """Generates dense and sparse representations for text queries and chunks."""

    @property
    def dimension(self) -> int: ...

    def encode_dense(self, texts: list[str]) -> list[list[float]]: ...

    def encode_sparse(self, texts: list[str]) -> list[dict[int, float]]: ...


@runtime_checkable
class VisualEmbedder(Protocol):
    """Multilingual text-image CLIP-compatible embedder."""

    @property
    def dimension(self) -> int: ...

    def encode_images(self, images_bytes: list[bytes]) -> list[list[float]]: ...

    def encode_text(self, queries: list[str]) -> list[list[float]]: ...


@runtime_checkable
class VectorStore(Protocol):
    """Vector store interface (default: Qdrant; swappable to PGVector)."""

    def ensure_collections(self, text_dim: int, visual_dim: int) -> None: ...

    def upsert_text_elements(
        self,
        elements: list[ElementRecord],
        dense_vectors: list[list[float]],
        sparse_vectors: list[dict[int, float]],
    ) -> int: ...

    def upsert_visual_elements(
        self,
        elements: list[ElementRecord],
        vectors: list[list[float]],
    ) -> int: ...

    def delete_by_document(self, document_id: str) -> None: ...

    def update_document_acl(
        self, document_id: str, allowed_groups: list[str], active: bool
    ) -> None: ...

    def search_text_dense(
        self,
        query_vector: list[float],
        user_groups: list[str],
        top_k: int = 10,
        equipment_family: str | None = None,
    ) -> list[RetrievalHit]: ...

    def search_text_sparse(
        self,
        sparse_vector: dict[int, float],
        user_groups: list[str],
        top_k: int = 10,
        equipment_family: str | None = None,
    ) -> list[RetrievalHit]: ...

    def search_visual(
        self,
        query_vector: list[float],
        user_groups: list[str],
        top_k: int = 6,
        equipment_family: str | None = None,
    ) -> list[RetrievalHit]: ...

    def lookup_exact_id(
        self,
        identifier: str,
        user_groups: list[str],
        top_k: int = 8,
    ) -> list[RetrievalHit]: ...


@runtime_checkable
class Reranker(Protocol):
    """Cross-encoder or passthrough reranker over retrieved hits."""

    def rerank(
        self, query: str, hits: list[RetrievalHit], top_k: int = 8
    ) -> list[RetrievalHit]: ...


@runtime_checkable
class OCREngine(Protocol):
    """Local OCR engine for scanned PDFs and embedded figures."""

    def extract_text(self, image_bytes: bytes) -> str: ...


@runtime_checkable
class ObjectStore(Protocol):
    """Object storage for PDFs, extracted figures, and page renders (default: MinIO)."""

    def put_bytes(self, object_key: str, data: bytes, content_type: str = "application/octet-stream") -> str: ...

    def get_bytes(self, object_key: str) -> bytes: ...

    def delete_prefix(self, prefix: str) -> int: ...

    def get_signed_url(self, object_key: str, expires_seconds: int = 300) -> str: ...

    def health_check(self) -> bool: ...


@runtime_checkable
class VLMClient(Protocol):
    """Vision-Language Model client interface (Ollama / OpenAI-compat / Mock)."""

    @property
    def model_name(self) -> str: ...

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        images: list[bytes] | None = None,
        schema: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> str: ...

    def health_check(self) -> bool: ...
