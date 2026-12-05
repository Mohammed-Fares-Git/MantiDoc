"""Figure description generator (deterministic OCR+caption synthesis + optional VLM)."""

from __future__ import annotations

import json
import re

from maintidoc.core.interfaces import VLMClient
from maintidoc.ingestion.figures import ExtractedFigure


def build_figure_description(
    fig: ExtractedFigure,
    vlm_client: VLMClient | None = None,
) -> str:
    """Create a rich French searchable description combining caption, OCR, and optional VLM."""
    parts: list[str] = []
    if fig.figure_id:
        parts.append(f"Schéma {fig.figure_id} (page {fig.page})")
    if fig.caption_text:
        parts.append(f"Légende : {fig.caption_text}")
    if fig.ocr_text:
        compact_ocr = re.sub(r"\s+", " ", fig.ocr_text).strip()
        parts.append(f"Texte détecté dans la figure (OCR) : {compact_ocr}")

    if vlm_client is not None:
        try:
            raw = vlm_client.generate_json(
                system_prompt=(
                    "Décris brièvement en français les composants, libellés et relations "
                    "visibles sur ce schéma technique. Réponds en JSON: {\"description\": \"...\"}."
                ),
                user_prompt=f"Figure {fig.figure_id or fig.element_id}, page {fig.page}.",
                images=[fig.image_bytes],
                max_tokens=220,
            )
            obj = json.loads(raw)
            vlm_desc = str(obj.get("description", "")).strip()
            if vlm_desc:
                parts.append(f"Description visuelle : {vlm_desc}")
        except Exception:
            pass

    return "\n".join(parts).strip()
