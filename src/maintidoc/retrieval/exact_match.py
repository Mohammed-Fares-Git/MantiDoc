"""Exact technical ID extraction and lookup path (AL-01, FIG-02, DIAG-FC-01, INC-104)."""

from __future__ import annotations

import re

from maintidoc.core.interfaces import VectorStore
from maintidoc.core.models import RetrievalHit

_EXACT_ID_RE = re.compile(
    r"\b(AL-\d{2,3}|FIG-\d{1,3}|DIAG-[A-Z0-9\-]+|DISC-\d{2,3}|PROC-[A-Z0-9\-]+|"
    r"INC-\d{2,6}|[A-Z]+-TAB-\d{2,3}|(?:SAN|UPS)-[A-Z0-9\-]{2,})\b",
    re.IGNORECASE,
)


def extract_query_ids(query: str) -> list[str]:
    return sorted({m.upper() for m in _EXACT_ID_RE.findall(query)})


def exact_id_lookup(
    query: str,
    vector_store: VectorStore,
    user_groups: list[str],
    top_k: int = 8,
) -> list[RetrievalHit]:
    identifiers = extract_query_ids(query)
    if not identifiers:
        return []
    hits: list[RetrievalHit] = []
    seen: set[tuple[str, str]] = set()
    for ident in identifiers:
        for h in vector_store.lookup_exact_id(ident, user_groups=user_groups, top_k=top_k):
            key = (h.document_id, h.element_id)
            if key not in seen:
                seen.add(key)
                hits.append(h)
    for rank, h in enumerate(hits, 1):
        h.rank = rank
    return hits[:top_k]
