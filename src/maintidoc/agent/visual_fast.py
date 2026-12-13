"""Fast CPU-friendly visual analyzer using local OCR and bright-LED color detection."""

from __future__ import annotations

import io
import re
from typing import Any

import numpy as np
from PIL import Image

from maintidoc.core.interfaces import OCREngine

_EQUIP_RE = re.compile(r"\b((?:SAN|UPS)-[A-Z0-9\-]{2,})\b", re.IGNORECASE)
_ALARM_RE = re.compile(r"\b(AL-\d{2,3}|ERR-[A-Z0-9\-]+)\b", re.IGNORECASE)


def detect_lit_led_colors(image_bytes: bytes) -> list[str]:
    """Detect lit orange, red, or green indicator regions by bright pixel ratios."""
    with Image.open(io.BytesIO(image_bytes)) as im:
        rgb = im.convert("RGB")
        rgb.thumbnail((256, 256))
        arr = np.asarray(rgb, dtype=np.uint8)

    r = arr[:, :, 0].astype(np.int16)
    g = arr[:, :, 1].astype(np.int16)
    b = arr[:, :, 2].astype(np.int16)
    total = float(arr.shape[0] * arr.shape[1]) or 1.0

    # Lit orange LED: high red, medium green, low blue
    orange_mask = (r > 200) & (g >= 95) & (g <= 195) & (b < 90)
    # Lit red LED: high red, low green and blue
    red_mask = (r > 200) & (g < 80) & (b < 80)
    # Lit green LED: high green, lower red and blue
    green_mask = (g > 170) & (r < 120) & (b < 130)

    leds: list[str] = []
    if float(np.sum(orange_mask)) / total > 0.005:
        leds.append("orange")
    if float(np.sum(red_mask)) / total > 0.005:
        leds.append("rouge")
    if float(np.sum(green_mask)) / total > 0.005:
        leds.append("vert")
    return leds


def analyse_image_fast(
    image_bytes: bytes,
    ocr_engine: OCREngine,
    question: str,
) -> dict[str, Any]:
    """Extract equipment ID, alarm codes, lit LEDs, and observations without VLM latency."""
    ocr_text = ocr_engine.extract_text(image_bytes).strip()
    leds = detect_lit_led_colors(image_bytes)

    equip_matches = _EQUIP_RE.findall(ocr_text)
    alarm_matches = _ALARM_RE.findall(ocr_text)

    observations: list[str] = []
    if leds:
        observations.append(f"Voyant(s) allumé(s) détecté(s) : {', '.join(leds)}.")
    if alarm_matches:
        observations.append(f"Code(s) d'alarme lisible(s) par OCR : {', '.join(sorted(set(alarm_matches)))}.")
    if equip_matches:
        observations.append(f"Équipement identifié par OCR : {equip_matches[0].upper()}.")
    if ocr_text:
        observations.append(f"Texte panneau OCR : {ocr_text[:180].replace(chr(10), ' | ')}")
    elif not observations:
        observations.append("Aucun texte lisible détecté sur la photographie.")

    visual_query = " ".join(
        filter(None, [question[:80], " ".join(equip_matches), " ".join(alarm_matches), " ".join(leds)])
    ).strip()

    return {
        "equipment_id": equip_matches[0].upper() if equip_matches else None,
        "alarm_codes": sorted({a.upper() for a in alarm_matches}),
        "led_states": leds,
        "readable": bool(ocr_text or leds),
        "observations": observations,
        "visual_query_fr": visual_query,
    }
