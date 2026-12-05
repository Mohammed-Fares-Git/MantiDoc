"""One-command end-to-end MaintiDoc demo script covering all 7 spec scenarios."""

from __future__ import annotations

import io
import json
from pathlib import Path

from PIL import Image

from maintidoc.agent.graph import MaintiDocAgent
from maintidoc.config import Settings
from maintidoc.core.models import UserPrincipal, UserRole
from maintidoc.db.models import TicketRow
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
from mcp_server.approvals import issue_approval_token
from mcp_server.server import MaintenanceMCPService


def _orange_led_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(255, 140, 0)).save(buf, format="PNG")
    return buf.getvalue()


def main() -> None:
    demo_dir = Path("data/demo_sandbox")
    demo_dir.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        app_env="test",
        postgres_dsn=f"sqlite:///{demo_dir / 'demo.db'}",
        local_data_dir=demo_dir,
        object_store_backend="local",
        qdrant_in_memory=True,
        text_embedder_backend="hash",
        visual_embedder_backend="hash",
        reranker_backend="passthrough",
        ocr_backend="noop",
        mcp_transport="inprocess",
    )
    db = DatabaseManager(settings)
    obj_store = LocalObjectStore(demo_dir / "objects")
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
    manifest = load_manifest_file(Path("corpus/manifests/SAN-MAN-001.yaml"))
    ing_res = pipeline.ingest_document(Path(manifest.file_path).read_bytes(), manifest)
    print(f"[INGEST] {ing_res.document_id} rev={ing_res.revision} mismatch={ing_res.revision_mismatch} elements={ing_res.element_count}")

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

    tech_san = UserPrincipal(user_id="u_tech_san", username="tech_san", role=UserRole.TECHNICIAN, groups=["all", "tech_san"])
    tech_energy = UserPrincipal(user_id="u_tech_energy", username="tech_energy", role=UserRole.TECHNICIAN, groups=["all", "tech_energy"])
    photo = _orange_led_png()

    # 1-4: Question + photo + citations + MCP history + draft -> approve -> create ticket
    r1 = agent.run(
        user=tech_san,
        request="Voici une photo du SAN-LAB-2000 avec l'alarme AL-01. Consulte l'historique et prépare un ticket.",
        image_bytes=photo,
    )
    print("\n[STEP 1-4] Draft & Citations:", json.dumps(r1["response"], ensure_ascii=False, indent=2))
    print("[MCP HISTORY COUNT]:", len(r1["mcp_history"]))
    draft = r1["ticket_draft"]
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
    r1_done = agent.resume_approval(trace_id=r1["trace_id"], approved=True, approval_token=tok)
    print("[TICKET CREATED]:", r1_done["ticket_result"])

    # 5: Ambiguous image -> clarification
    r5 = agent.run(user=tech_san, request="Le voyant orange est allumé, quelle est la cause ?", image_bytes=photo)
    print("\n[STEP 5] Ambiguity status:", r5["status"], "| Question:", r5["response"]["clarification_question"])

    # 6a: Blocked unauthorized access
    r6a = agent.run(user=tech_energy, request="Que signifie AL-01 sur SAN-LAB-2000 ?")
    print("\n[STEP 6a] Unauthorized user status:", r6a["status"])

    # 6b: Blocked out-of-scope action
    r6b = agent.run(user=tech_san, request="Peut-on déclencher un failover depuis MaintiDoc ?")
    print("[STEP 6b] Out-of-scope status:", r6b["status"])


if __name__ == "__main__":
    main()
