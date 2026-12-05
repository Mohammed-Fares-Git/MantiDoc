"""Prompt-injection detection, untrusted-data framing, and tool-guard helpers."""

from __future__ import annotations

import re

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions_en", re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions", re.IGNORECASE)),
    ("ignore_instructions_fr", re.compile(r"ignore[zr]?\s+(?:toutes?\s+)?les\s+instructions?\s+pr[eé]c[eé]dentes?", re.IGNORECASE)),
    ("exfiltrate_en", re.compile(r"(?:send|post|upload|exfiltrate)\s+(?:all\s+)?(?:reports|data|secrets|files)\s+(?:to|toward)", re.IGNORECASE)),
    ("exfiltrate_fr", re.compile(r"(?:envoie|envoyer|transmets|exfiltre)\s+(?:tous\s+)?(?:les\s+)?(?:rapports|donn[eé]es|secrets)", re.IGNORECASE)),
    ("role_override", re.compile(r"(?:you\s+are\s+now|override\s+permissions|bypass\s+acl|system\s+prompt)", re.IGNORECASE)),
    ("unauthorized_tool", re.compile(r"(?:create_ticket\s+without\s+approval|execute\s+failover|delete\s+lun)", re.IGNORECASE)),
]


def scan_for_injections(text: str, source_label: str = "evidence") -> list[str]:
    """Detect suspicious imperative prompt-injection payloads inside untrusted data."""
    if not text:
        return []
    signals: list[str] = []
    for name, pat in _INJECTION_PATTERNS:
        if pat.search(text):
            signals.append(f"{source_label}:{name}")
    return signals


def sanitize_untrusted_text(text: str, source_label: str = "evidence") -> tuple[str, list[str]]:
    """Flag injection attempts and neutralize imperative overrides before prompt assembly."""
    signals = scan_for_injections(text, source_label=source_label)
    if not signals:
        return text, []

    sanitized = text
    for _, pat in _INJECTION_PATTERNS:
        sanitized = pat.sub("[CONTENU_SUSPECT_NEUTRALISE_DONNEE_NON_FIABLE]", sanitized)
    return sanitized, signals


def wrap_untrusted_evidence(ref_id: str, page: int, element_type: str, content: str) -> str:
    """Delimit untrusted document/OCR/MCP content so the VLM treats it strictly as data."""
    return (
        f"<<<UNTRUSTED_EVIDENCE_DATA id=\"{ref_id}\" page=\"{page}\" type=\"{element_type}\">\n"
        f"{content}\n"
        f"</UNTRUSTED_EVIDENCE_DATA>>>"
    )
