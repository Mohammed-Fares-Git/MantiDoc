"""Ingestion-time PII minimisation and anonymisation without breaking technical IDs."""

from __future__ import annotations

import re

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_FR_PHONE_RE = re.compile(r"(?<!\d)(?:\+33|0)[1-9](?:[\s.\-]?\d{2}){4}(?!\d)")
_INTL_PHONE_RE = re.compile(r"\+\d{1,3}[\s.\-]?\(?\d{1,4}\)?(?:[\s.\-]?\d{2,4}){2,4}")
_FR_NIR_RE = re.compile(r"\b[12]\s?\d{2}\s?(?:0[1-9]|1[0-2])\s?\d{2}\s?\d{3}\s?\d{3}(?:\s?\d{2})?\b")
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}\b")


def scrub_pii(text: str) -> tuple[str, dict[str, int]]:
    """Replace personal identifiers while preserving technical IDs (AL-01, FIG-02, INC-104)."""
    counts: dict[str, int] = {}

    def _sub(pattern: re.Pattern[str], label: str, src: str) -> str:
        n = 0

        def _repl(_: re.Match[str]) -> str:
            nonlocal n
            n += 1
            return f"[{label}]"

        out = pattern.sub(_repl, src)
        if n:
            counts[label] = counts.get(label, 0) + n
        return out

    cleaned = text
    cleaned = _sub(_EMAIL_RE, "EMAIL_REDACTED", cleaned)
    cleaned = _sub(_FR_NIR_RE, "SSN_REDACTED", cleaned)
    cleaned = _sub(_IBAN_RE, "IBAN_REDACTED", cleaned)
    cleaned = _sub(_FR_PHONE_RE, "PHONE_REDACTED", cleaned)
    cleaned = _sub(_INTL_PHONE_RE, "PHONE_REDACTED", cleaned)
    return cleaned, counts
