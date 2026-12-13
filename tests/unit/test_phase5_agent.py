"""Phase 5 E2E tests: LangGraph workflow branches, budgets, interrupt/approval/reject/modify."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from mcp_server.approvals import issue_approval_token
from mcp_server.server import MaintenanceMCPService
from PIL import Image

from maintidoc.agent.graph import MaintiDocAgent
from maintidoc.config import Settings
from maintidoc.core.models import UserPrincipal, UserRole
from maintidoc.db.session import DatabaseManager
from maintidoc.ingestion.connectors import load_manifest_file
from maintidoc.ingestion.ocr import NoopOCREngine
from maintidoc.ingestion.pipeline import IngestionPipeline
from maintidoc.llm.prompts_loader import PromptRegistry
from maintidoc.llm.vlm_client import MockVLMClient
from maintidoc.mcp_client.client import MaintiDocMCPClient
from maintidoc.retrieval.embedders import HashTextEmbedder, HashVisualEmbedder
from maintidoc.retrieval.qdrant_store import QdrantVectorStore
from maintidoc.retrieval.reranker import PassThroughReranker
from maintidoc.retrieval.service import MultimodalRetriever
from maintidoc.storage.object_store import LocalObjectStore

PDF_PATH = Path("corpus/raw/Manuel_Maintenance_SAN_Projet_Integrateur.pdf")
MANIFEST_PATH = Path("corpus/manifests/SAN-MAN-001.yaml")


def _make_dummy_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(255, 140, 0)).save(buf, format="PNG")
    return buf.getvalue()


def _setup_agent(tmp_path: Path, max_llm: int = 6) -> tuple[MaintiDocAgent, DatabaseManager]:
    settings = Settings(
        app_env="test",
        postgres_dsn=f"sqlite:///{tmp_path / 'agent.db'}",
        local_data_dir=tmp_path,
        object_store_backend="local",
        qdrant_in_memory=True,
        text_embedder_backend="hash",
        visual_embedder_backend="hash",
        reranker_backend="passthrough",
        mcp_transport="inprocess",
        visual_analysis_mode="vlm",
        use_llm_evidence_judge=True,
        budget_max_llm_calls=max_llm,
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
    pipeline.ingest_document(PDF_PATH.read_bytes(), load_manifest_file(MANIFEST_PATH))

    retriever = MultimodalRetriever(
        vector_store=vec_store,
        text_embedder=txt_emb,
        visual_embedder=vis_emb,
        reranker=PassThroughReranker(),
    )
    mcp_svc = MaintenanceMCPService(db)
    mcp_client = MaintiDocMCPClient(settings, inprocess_service=mcp_svc)
    agent = MaintiDocAgent(
        settings=settings,
        db=db,
        retriever=retriever,
        object_store=obj_store,
        vlm_client=MockVLMClient(),
        prompts=PromptRegistry(Path("prompts")),
        mcp_client=mcp_client,
    )
    return agent, db


@pytest.mark.e2e
def test_agent_branches_interrupt_approval_reject_modify_budget(tmp_path: Path) -> None:
    agent, db = _setup_agent(tmp_path)
    tech_san = UserPrincipal(
        user_id="u_tech_san",
        username="tech_san",
        role=UserRole.TECHNICIAN,
        groups=["all", "tech_san"],
    )
    tech_energy = UserPrincipal(
        user_id="u_tech_energy",
        username="tech_energy",
        role=UserRole.TECHNICIAN,
        groups=["all", "tech_energy"],
    )

    # 1. End-to-end: question + photo + MCP history + ticket draft -> interrupt -> approve -> create
    res_draft = agent.run(
        user=tech_san,
        request="Voici une photo du SAN-LAB-2000 avec l'alarme AL-01. Consulte l'historique et prépare un ticket.",
        image_bytes=_make_dummy_png(),
    )
    assert res_draft["awaiting_approval"] is True
    assert res_draft["status"] == "answered"
    assert len(res_draft["mcp_history"]) >= 4
    draft = res_draft["ticket_draft"]
    assert draft is not None

    with db.SessionLocal() as session:
        tok = issue_approval_token(
            session,
            draft_id=draft["draft_id"],
            user_id=tech_san.user_id,
            equipment_id=draft["equipment_id"],
            title=draft["title"],
            description=draft["description"],
            evidence=draft["evidence"],
        )

    res_created = agent.resume_approval(
        trace_id=res_draft["trace_id"],
        approved=True,
        approval_token=tok,
        idempotency_key=f"idem_{res_draft['trace_id']}",
    )
    assert res_created["awaiting_approval"] is False
    assert res_created["ticket_result"]["created"] is True

    # 2. Modified ticket rejected with old token -> requires re-approval
    res_draft2 = agent.run(
        user=tech_san,
        request="Alarme AL-01 sur SAN-LAB-2000, prépare un ticket.",
    )
    d2 = res_draft2["ticket_draft"]
    with db.SessionLocal() as session:
        tok2 = issue_approval_token(
            session,
            draft_id=d2["draft_id"],
            user_id=tech_san.user_id,
            equipment_id=d2["equipment_id"],
            title=d2["title"],
            description=d2["description"],
            evidence=d2["evidence"],
        )
    res_mod = agent.resume_approval(
        trace_id=res_draft2["trace_id"],
        approved=True,
        approval_token=tok2,
        title="Titre modifié après approbation",
    )
    assert res_mod["ticket_result"]["created"] is False
    assert res_mod["ticket_result"]["requires_reapproval"] is True

    # 3. Approval rejected by human -> no ticket created
    res_draft3 = agent.run(
        user=tech_san,
        request="Alarme AL-01 sur SAN-LAB-2000, prépare un ticket.",
    )
    res_rej = agent.resume_approval(
        trace_id=res_draft3["trace_id"],
        approved=False,
        reason="Fausse alerte confirmée",
    )
    assert res_rej["ticket_result"]["created"] is False

    # 4. Clarify branch: orange LED photo without alarm code
    res_clarify = agent.run(
        user=tech_san,
        request="Le voyant orange est allumé, quelle est la cause ?",
        image_bytes=_make_dummy_png(),
    )
    assert res_clarify["status"] == "needs_clarification"

    # 5. Abstain branch: unauthorized user sees no SAN sources
    res_abstain = agent.run(
        user=tech_energy,
        request="Que signifie l'alarme AL-01 sur SAN-LAB-2000 ?",
    )
    assert res_abstain["status"] == "insufficient_evidence"

    # 6. Budget exceeded branch
    tight_agent, _ = _setup_agent(tmp_path / "tight", max_llm=1)
    res_budget = tight_agent.run(
        user=tech_san,
        request="Analyse cette photo de SAN-LAB-2000 avec AL-01",
        image_bytes=_make_dummy_png(),
    )
    assert res_budget["status"] == "insufficient_evidence"
    assert "Budget" in res_budget["response"]["answer"]
