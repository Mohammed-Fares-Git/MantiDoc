"""Dependency injection container wiring modular components from Settings."""

from __future__ import annotations

from dataclasses import dataclass

from maintidoc.config import Settings, get_settings
from maintidoc.core.interfaces import (
    ObjectStore,
    OCREngine,
    Reranker,
    TextEmbedder,
    VisualEmbedder,
    VLMClient,
)
from maintidoc.db.session import DatabaseManager
from maintidoc.ingestion.ocr import NoopOCREngine, RapidOCREngine, TesseractOCREngine
from maintidoc.ingestion.pipeline import IngestionPipeline
from maintidoc.retrieval.embedders import (
    BGEM3TextEmbedder,
    HashTextEmbedder,
    HashVisualEmbedder,
    MultilingualCLIPVisualEmbedder,
)
from maintidoc.retrieval.qdrant_store import QdrantVectorStore
from maintidoc.retrieval.reranker import CrossEncoderReranker, PassThroughReranker
from maintidoc.retrieval.service import MultimodalRetriever
from maintidoc.storage.object_store import LocalObjectStore, MinioObjectStore


def build_object_store(settings: Settings) -> ObjectStore:
    if settings.object_store_backend == "local":
        return LocalObjectStore(
            root_dir=settings.local_data_dir / "object_store",
            signing_secret=settings.jwt_secret_key,
        )
    return MinioObjectStore(settings)


def build_ocr_engine(settings: Settings) -> OCREngine:
    if settings.ocr_backend == "rapidocr":
        return RapidOCREngine()
    if settings.ocr_backend == "tesseract":
        return TesseractOCREngine()
    return NoopOCREngine()


def build_text_embedder(settings: Settings) -> TextEmbedder:
    if settings.text_embedder_backend == "hash":
        return HashTextEmbedder()
    return BGEM3TextEmbedder(model_name=settings.text_embedder_model, device=settings.device)


def build_visual_embedder(settings: Settings) -> VisualEmbedder:
    if settings.visual_embedder_backend == "hash":
        return HashVisualEmbedder()
    return MultilingualCLIPVisualEmbedder(
        text_model_name=settings.visual_embedder_model,
        device=settings.device,
    )


def build_reranker(settings: Settings) -> Reranker:
    if settings.reranker_backend == "passthrough":
        return PassThroughReranker()
    return CrossEncoderReranker(model_name=settings.reranker_model, device=settings.device)


def build_vector_store(settings: Settings) -> QdrantVectorStore:
    return QdrantVectorStore(
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key,
        in_memory=settings.qdrant_in_memory,
        text_collection=settings.qdrant_text_collection,
        visual_collection=settings.qdrant_visual_collection,
    )


def build_ingestion_pipeline(
    settings: Settings | None = None,
    *,
    with_vectors: bool = True,
    vlm_client: VLMClient | None = None,
) -> IngestionPipeline:
    cfg = settings or get_settings()
    db = DatabaseManager(cfg)
    obj_store = build_object_store(cfg)
    ocr = build_ocr_engine(cfg)
    if with_vectors:
        return IngestionPipeline(
            settings=cfg,
            db=db,
            object_store=obj_store,
            ocr_engine=ocr,
            vector_store=build_vector_store(cfg),
            text_embedder=build_text_embedder(cfg),
            visual_embedder=build_visual_embedder(cfg),
            vlm_client=vlm_client,
        )
    return IngestionPipeline(
        settings=cfg,
        db=db,
        object_store=obj_store,
        ocr_engine=ocr,
        vlm_client=vlm_client,
    )


@dataclass
class AppContainer:
    settings: Settings
    db: DatabaseManager
    object_store: ObjectStore
    ocr_engine: OCREngine
    vector_store: QdrantVectorStore
    text_embedder: TextEmbedder
    visual_embedder: VisualEmbedder
    reranker: Reranker
    retriever: MultimodalRetriever
    ingestion: IngestionPipeline


def build_container(settings: Settings | None = None) -> AppContainer:
    cfg = settings or get_settings()
    db = DatabaseManager(cfg)
    db.init_db()
    obj_store = build_object_store(cfg)
    ocr = build_ocr_engine(cfg)
    vec_store = build_vector_store(cfg)
    txt_emb = build_text_embedder(cfg)
    vis_emb = build_visual_embedder(cfg)
    reranker = build_reranker(cfg)
    retriever = MultimodalRetriever(
        vector_store=vec_store,
        text_embedder=txt_emb,
        visual_embedder=vis_emb,
        reranker=reranker,
    )
    ingestion = IngestionPipeline(
        settings=cfg,
        db=db,
        object_store=obj_store,
        ocr_engine=ocr,
        vector_store=vec_store,
        text_embedder=txt_emb,
        visual_embedder=vis_emb,
    )
    return AppContainer(
        settings=cfg,
        db=db,
        object_store=obj_store,
        ocr_engine=ocr,
        vector_store=vec_store,
        text_embedder=txt_emb,
        visual_embedder=vis_emb,
        reranker=reranker,
        retriever=retriever,
        ingestion=ingestion,
    )
