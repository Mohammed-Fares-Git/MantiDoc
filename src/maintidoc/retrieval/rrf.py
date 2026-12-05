"""Element-level Reciprocal Rank Fusion (RRF) preserving original branch ranks."""

from __future__ import annotations

from collections import defaultdict

from maintidoc.core.models import RetrievalHit


def rrf_fuse(
    branches: dict[str, list[RetrievalHit]],
    k: int = 60,
    weights: dict[str, float] | None = None,
) -> list[RetrievalHit]:
    """Fuse ranked RetrievalHits at element level using 1 / (k + rank)."""
    weights = weights or {}
    scores: defaultdict[tuple[str, str], float] = defaultdict(float)
    best_hit: dict[tuple[str, str], RetrievalHit] = {}
    branch_ranks: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)

    for branch_name, hits in branches.items():
        w = weights.get(branch_name, 1.0)
        seen_in_branch: set[tuple[str, str]] = set()
        for hit in hits:
            key = (hit.document_id, hit.element_id)
            if key in seen_in_branch:
                continue
            seen_in_branch.add(key)
            scores[key] += w * (1.0 / (k + hit.rank))
            branch_ranks[key][branch_name] = hit.rank
            if key not in best_hit:
                best_hit[key] = hit.model_copy(deep=True)
            elif not best_hit[key].text and hit.text:
                best_hit[key].text = hit.text

    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0][0], item[0][1]))
    fused: list[RetrievalHit] = []
    for rank, (key, rrf_score) in enumerate(ordered, 1):
        hit = best_hit[key]
        hit.score = float(rrf_score)
        hit.rank = rank
        hit.source_branch = "rrf"
        meta = dict(hit.metadata or {})
        meta["branch_ranks"] = dict(branch_ranks[key])
        hit.metadata = meta
        fused.append(hit)

    return fused
