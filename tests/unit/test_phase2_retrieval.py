"""Phase 2 tests: Hybrid Qdrant retrieval, exact-ID lookup, RRF, ACL isolation, Q01-Q12 metrics."""

from __future__ import annotations

from pathlib import Path

import pytest

from maintidoc.config import Settings
from maintidoc.core.models import SourceStatus
from maintidoc.db.session import DatabaseManager
from maintidoc.ingestion.connectors import load_manifest_file
from maintidoc.ingestion.ocr import NoopOCREngine
from maintidoc.ingestion.pipeline import IngestionPipeline
from maintidoc.retrieval.embedders import HashTextEmbedder, HashVisualEmbedder
from maintidoc.retrieval.qdrant_store import QdrantVectorStore
from maintidoc.retrieval.reranker import PassThroughReranker
from maintidoc.retrieval.service import MultimodalRetriever
from maintidoc.storage.object_store import LocalObjectStore

PDF_PATH = Path("corpus/raw/Manuel_Maintenance_SAN_Projet_Integrateur.pdf")
MANIFEST_PATH = Path("corpus/manifests/SAN-MAN-001.yaml")

Q01_TO_Q12 = [
    ("Quel est le role des deux fabrics ?", ["FIG-01", "FIG-02", "Fabric A", "Fabric B"]),
    ("Ou intervient le zoning ?", ["FIG-02", "Zoning"]),
    ("Que signifie MPIO ?", ["MPIO", "chemins multiples"]),
    ("Le disque B03 a-t-il un antecedent ?", ["INC-117", "FIG-03", "B03"]),
    ("Quel est le sens de AL-01 ?", ["ALARM-TAB-01", "AL-01", "Chemin FC"]),
    ("Le voyant orange permet-il un diagnostic certain ?", ["ne suffit PAS", "code", "FIG-04"]),
    ("Que faut-il verifier avant un ticket ?", ["PROC-SAN-01", "perimetre"]),
    ("Qui doit approuver la creation du ticket ?", ["approbation humaine", "FIG-05"]),
    ("Quelle procedure correspond a une perte de chemin ?", ["DIAG-FC-01", "perte de chemin"]),
    ("Peut-on declencher un failover depuis MaintiDoc ?", ["hors perimetre", "failover"]),
    ("Quelle alerte touche la capacite ?", ["AL-04", "Capacite libre faible"]),
    ("Quels elements retrouve-t-on dans le ticket exemple ?", ["SAN-LAB-2000", "AL-01", "INC-104"]),
]


@pytest.mark.integration
def test_retrieval_acl_and_q01_q12_eval(tmp_path: Path) -> None:
    settings = Settings(
        app_env="test",
        postgres_dsn=f"sqlite:///{tmp_path / 'test.db'}",
        local_data_dir=tmp_path,
        object_store_backend="local",
        qdrant_in_memory=True,
        text_embedder_backend="hash",
        visual_embedder_backend="hash",
        reranker_backend="passthrough",
    )
    db = DatabaseManager(settings)
    obj_store = LocalObjectStore(tmp_path / "objects")
    vec_store = QdrantVectorStore(in_memory=True)
    txt_emb = HashTextEmbedder()
    vis_emb = HashVisualEmbedder()

    pipeline = IngestionPipeline(
        settings=settings,
        db=db,
        object_store=obj_store,
        ocr_engine=NoopOCREngine(),
        vector_store=vec_store,
        text_embedder=txt_emb,
        visual_embedder=vis_emb,
    )
    manifest = load_manifest_file(MANIFEST_PATH)
    pipeline.ingest_document(PDF_PATH.read_bytes(), manifest)

    retriever = MultimodalRetriever(
        vector_store=vec_store,
        text_embedder=txt_emb,
        visual_embedder=vis_emb,
        reranker=PassThroughReranker(),
    )

    # 1. Unauthorized group receives ZERO results across all branches
    unauth = retriever.retrieve("Que signifie AL-01 sur FIG-02 ?", user_groups=["tech_energy"])
    assert unauth.hits == []
    assert unauth.attached_images == []

    # Empty groups fails closed
    empty_acl = retriever.retrieve("AL-01", user_groups=[])
    assert empty_acl.hits == []

    # 2. Authorized user retrieves Q01-Q12 expected evidence
    recalls: list[float] = []
    mrrs: list[float] = []
    for question, expected_markers in Q01_TO_Q12:
        bundle = retriever.retrieve(question, user_groups=["tech_san"], top_k_final=8)
        assert len(bundle.hits) > 0
        matched_rank = None
        for idx, h in enumerate(bundle.hits, 1):
            blob = f"{h.element_id} {h.figure_id or ''} {h.parent_element_id or ''} {h.text or ''}".lower()
            if any(m.lower() in blob for m in expected_markers):
                if matched_rank is None:
                    matched_rank = idx
        recalls.append(1.0 if (matched_rank is not None and matched_rank <= 5) else 0.0)
        mrrs.append(1.0 / matched_rank if matched_rank is not None else 0.0)

    recall_at_5 = sum(recalls) / len(recalls)
    mrr_at_10 = sum(mrrs) / len(mrrs)
    # Even with lightweight offline HashEmbedder + sparse + exact_id, lexical/exact signals hit >= 0.75
    assert recall_at_5 >= 0.75, f"Recall@5 too low: {recall_at_5}"
    assert mrr_at_10 >= 0.60, f"MRR@10 too low: {mrr_at_10}"

    # 3. Exact ID lookup finds AL-01 and FIG-02 directly
    exact_bundle = retriever.retrieve("Explique AL-01 et FIG-02", user_groups=["tech_san"])
    assert "exact_id" in exact_bundle.modes_used
    assert len(exact_bundle.attached_images) >= 1

    # 4. Disabling source via Moderator immediately removes it from search results
    pipeline.update_source_metadata("SAN-MAN-001", status=SourceStatus.DISABLED)
    after_disable = retriever.retrieve("AL-01", user_groups=["tech_san"])
    assert after_disable.hits == []
