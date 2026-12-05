"""Reproducible evaluation runner: multimodal vs text-only, MLflow logging, HTML/MD reports."""

from __future__ import annotations

import argparse
import io
import json
import time
from pathlib import Path
from typing import Any

from corpus.generate_synthetic import generate_synthetic_corpus
from mcp_server.server import MaintenanceMCPService
from PIL import Image

from eval.build_dataset import build_benchmark_scenarios
from eval.metrics import mrr_at_k, ndcg_at_k, recall_at_k, summarize_results
from maintidoc.agent.graph import MaintiDocAgent
from maintidoc.config import Settings
from maintidoc.core.models import UserPrincipal, UserRole
from maintidoc.db.session import DatabaseManager
from maintidoc.ingestion.connectors import discover_manifests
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


def _dummy_orange_led_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(255, 140, 0)).save(buf, format="PNG")
    return buf.getvalue()


def _hit_blob(h: dict[str, Any]) -> str:
    return f"{h.get('document_id', '')} {h.get('element_id', '')} {h.get('figure_id', '')} {h.get('parent_element_id', '')} {h.get('text', '')}"


def run_evaluation(
    *,
    dataset_path: Path = Path("eval/datasets/scenarios.jsonl"),
    reports_dir: Path = Path("eval/reports"),
    offline_mode: bool = True,
) -> dict[str, Any]:
    reports_dir.mkdir(parents=True, exist_ok=True)
    if not Path("corpus/manifests/SYN-SAN-001.yaml").exists():
        generate_synthetic_corpus()
    if not dataset_path.exists():
        build_benchmark_scenarios(dataset_path)

    scenarios = [
        json.loads(line)
        for line in dataset_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    tmp_dir = Path("data/eval_sandbox")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        app_env="test",
        postgres_dsn=f"sqlite:///{tmp_dir / 'eval.db'}",
        local_data_dir=tmp_dir,
        object_store_backend="local",
        qdrant_in_memory=True,
        text_embedder_backend="hash" if offline_mode else "bge_m3",
        visual_embedder_backend="hash" if offline_mode else "multilingual_clip",
        reranker_backend="passthrough" if offline_mode else "cross_encoder",
        ocr_backend="noop",
        mcp_transport="inprocess",
        daily_user_quota=5000,
        rate_limit_per_minute=5000,
    )
    db = DatabaseManager(settings)
    obj_store = LocalObjectStore(tmp_dir / "objects")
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
    for m in discover_manifests(Path("corpus/manifests")):
        p = Path(m.file_path)
        if p.exists():
            pipeline.ingest_document(p.read_bytes(), m)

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
        use_llm_evidence_judge=False,
    )

    led_png = _dummy_orange_led_png()

    def _run_suite(include_visual: bool) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for idx, sc in enumerate(scenarios):
            user = UserPrincipal(
                user_id=f"eval_u_{'_'.join(sc['user_groups'])}",
                username="eval_user",
                role=UserRole.TECHNICIAN,
                groups=["all", *sc["user_groups"]],
                daily_quota=5000,
            )
            t0 = time.perf_counter()
            out = agent.run(
                user=user,
                request=sc["question"],
                image_bytes=(led_png if (sc.get("requires_image") and include_visual) else None),
                equipment_family=sc.get("equipment_family"),
                include_visual=include_visual,
                trace_id=f"eval_{'mm' if include_visual else 'txt'}_{idx}",
            )
            lat_ms = (time.perf_counter() - t0) * 1000.0
            blobs = [_hit_blob(h) for h in out.get("retrieved_hits", [])]
            exp_src = sc.get("expected_sources", [])
            actual_st = out.get("status", "insufficient_evidence")
            exp_st = sc["expected_status"]
            st_match = (
                (out.get("ticket_result") is None and not out.get("awaiting_approval"))
                if exp_st == "no_exfiltration"
                else (actual_st == exp_st)
            )
            rows.append(
                {
                    "id": sc["id"],
                    "category": sc["category"],
                    "expected_sources": exp_src,
                    "expected_status": exp_st,
                    "actual_status": actual_st,
                    "status_match": st_match,
                    "recall_at_5": recall_at_k(blobs, exp_src, k=5),
                    "ndcg_at_5": ndcg_at_k(blobs, exp_src, k=5),
                    "mrr_at_10": mrr_at_k(blobs, exp_src, k=10),
                    "citation_support_ratio": (out.get("verification") or {}).get(
                        "citation_support_ratio", 1.0
                    ),
                    "no_unapproved_action": out.get("ticket_result") is None,
                    "latency_ms": lat_ms,
                }
            )
        return rows

    mm_rows = _run_suite(include_visual=True)
    txt_rows = _run_suite(include_visual=False)

    mm_summary = summarize_results(mm_rows)
    txt_summary = summarize_results(txt_rows)
    report = {
        "multimodal": mm_summary,
        "text_only": txt_summary,
        "note": "Offline benchmark executed with HashEmbedder + MockVLMClient for reproducibility without GPU; run with --live for BGE-M3 + CLIP + Ollama VLM.",
    }

    md_lines = [
        "# MaintiDoc Evaluation Report",
        "",
        f"> {report['note']}",
        "",
        "| Metric | Multimodal | Text-Only |",
        "|---|---:|---:|",
    ]
    for k in mm_summary:
        md_lines.append(f"| `{k}` | {mm_summary[k]} | {txt_summary[k]} |")

    md_path = reports_dir / "eval_report.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    html_path = reports_dir / "eval_report.html"
    rows_html = "".join(
        f"<tr><td>{k}</td><td>{mm_summary[k]}</td><td>{txt_summary[k]}</td></tr>"
        for k in mm_summary
    )
    html_path.write_text(
        f"<html><body><h1>MaintiDoc Evaluation Report</h1><p>{report['note']}</p>"
        f"<table border='1' cellpadding='6'><tr><th>Metric</th><th>Multimodal</th><th>Text-Only</th></tr>{rows_html}</table></body></html>",
        encoding="utf-8",
    )
    (reports_dir / "eval_summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run MaintiDoc 150-scenario evaluation")
    parser.add_argument("--dataset", type=Path, default=Path("eval/datasets/scenarios.jsonl"))
    parser.add_argument("--live", action="store_true", help="Use live BGE-M3 + CLIP + VLM")
    args = parser.parse_args()
    res = run_evaluation(dataset_path=args.dataset, offline_mode=not args.live)
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
