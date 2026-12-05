"""Three-way reranker comparison: No Reranker vs Base Cross-Encoder vs Fine-Tuned Reranker."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from eval.metrics import mrr_at_k, ndcg_at_k, recall_at_k

from maintidoc.core.models import ElementType, RetrievalHit
from maintidoc.retrieval.reranker import CrossEncoderReranker, PassThroughReranker
from training.build_pairs import build_reranker_triples


def _make_hit(doc_id: str, eid: str, text: str, rank: int) -> RetrievalHit:
    return RetrievalHit(
        element_id=eid,
        document_id=doc_id,
        revision="1.0",
        page=1,
        element_type=ElementType.TEXT,
        score=1.0 / rank,
        rank=rank,
        source_branch="rrf",
        text=text,
    )


def evaluate_three_way(
    *,
    test_jsonl: Path = Path("training/data/test.jsonl"),
    base_model: str = "BAAI/bge-reranker-v2-m3",
    finetuned_dir: Path = Path("training/checkpoints/reranker-ft"),
    report_path: Path = Path("eval/reports/reranker_comparison.md"),
    run_cross_encoders: bool = False,
) -> dict[str, Any]:
    if not test_jsonl.exists():
        build_reranker_triples(test_jsonl.parent)

    rows = [
        json.loads(line)
        for line in test_jsonl.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ][:200]

    rerankers: dict[str, Any] = {"no_reranker": PassThroughReranker()}
    if run_cross_encoders:
        rerankers["pretrained_reranker"] = CrossEncoderReranker(model_name=base_model, device="cpu")
        if finetuned_dir.exists():
            rerankers["finetuned_reranker"] = CrossEncoderReranker(
                model_name=str(finetuned_dir), device="cpu"
            )

    results: dict[str, dict[str, float]] = {}
    for name, rr in rerankers.items():
        r5_list, ndcg_list, mrr_list = [], [], []
        for idx, row in enumerate(rows):
            # Place hard negative ahead of positive to measure reranker discrimination
            cands = [
                _make_hit(row["neg_doc"], f"neg_{idx}", row["hard_negative"], 1),
                _make_hit(row["pos_doc"], f"pos_{idx}", row["positive"], 2),
            ]
            ranked = rr.rerank(row["query"], cands, top_k=5)
            blobs = [f"{h.document_id} {h.text or ''}" for h in ranked]
            marker = [row["pos_doc"]]
            r5_list.append(recall_at_k(blobs, marker, k=5))
            ndcg_list.append(ndcg_at_k(blobs, marker, k=5))
            mrr_list.append(mrr_at_k(blobs, marker, k=10))
        results[name] = {
            "recall_at_5": round(sum(r5_list) / max(1, len(r5_list)), 4),
            "ndcg_at_5": round(sum(ndcg_list) / max(1, len(ndcg_list)), 4),
            "mrr_at_10": round(sum(mrr_list) / max(1, len(mrr_list)), 4),
        }

    report_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Three-Way Reranker Comparison",
        "",
        f"Test triples evaluated: {len(rows)} (document-level split).",
        "",
        "| Configuration | Recall@5 | nDCG@5 | MRR@10 |",
        "|---|---:|---:|---:|",
    ]
    for name, m in results.items():
        lines.append(f"| `{name}` | {m['recall_at_5']} | {m['ndcg_at_5']} | {m['mrr_at_10']} |")
    if not run_cross_encoders:
        lines.append(
            "\n> Note: executed with `--offline` (PassThrough baseline only). Pass `--live-models` to download/run BGE-reranker and fine-tuned checkpoint."
        )
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare No Reranker vs Base vs Fine-Tuned")
    parser.add_argument("--live-models", action="store_true")
    args = parser.parse_args()
    res = evaluate_three_way(run_cross_encoders=args.live_models)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
