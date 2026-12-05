"""Element chunking and technical named-entity extraction."""

from __future__ import annotations

import re

_ENTITY_PATTERNS: dict[str, re.Pattern[str]] = {
    "alarm_codes": re.compile(r"\b(AL-\d{2,3}|ERR-[A-Z0-9\-]+)\b"),
    "procedure_ids": re.compile(r"\b((?:DIAG|PROC)-[A-Z0-9\-]+|DISC-\d{2,3})\b"),
    "figure_ids": re.compile(r"\b(FIG-\d{1,3})\b"),
    "ticket_ids": re.compile(r"\b(INC-\d{2,6})\b"),
    "table_ids": re.compile(r"\b([A-Z]+-TAB-\d{2,3})\b"),
    "equipment_ids": re.compile(r"\b((?:SAN|UPS)-[A-Z0-9\-]{2,})\b"),
}


def extract_technical_entities(text: str) -> dict[str, list[str]]:
    """Extract exact technical identifiers for hybrid & exact-match retrieval."""
    found: dict[str, list[str]] = {}
    for key, pat in _ENTITY_PATTERNS.items():
        matches = sorted(set(pat.findall(text)))
        if matches:
            found[key] = matches
    return found


def chunk_text(text: str, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    """Split text cleanly along paragraph/line boundaries when exceeding max_chars."""
    clean = text.strip()
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]

    chunks: list[str] = []
    start = 0
    n = len(clean)
    while start < n:
        end = min(n, start + max_chars)
        if end < n:
            split_at = clean.rfind("\n", start + max_chars // 2, end)
            if split_at == -1:
                split_at = clean.rfind(" ", start + max_chars // 2, end)
            if split_at > start:
                end = split_at
        part = clean[start:end].strip()
        if part:
            chunks.append(part)
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return chunks
