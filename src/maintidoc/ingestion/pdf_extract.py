"""PyMuPDF PDF page extraction, revision detection, and scanned-page OCR fallback."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

import pymupdf

from maintidoc.core.interfaces import OCREngine

_REVISION_RE = re.compile(
    r"(?:r[eé]vision|rev\.?)\s*[:=]?\s*([0-9]+(?:\.[0-9]+)*)",
    re.IGNORECASE,
)


@dataclass
class ExtractedPage:
    page_number: int
    text: str
    ocr_text: str
    page_png_bytes: bytes
    width: float
    height: float
    is_scanned: bool = False


@dataclass
class ExtractedPDF:
    document_sha256: str
    page_count: int
    pages: list[ExtractedPage] = field(default_factory=list)
    detected_revision: str | None = None
    all_revisions_found: list[str] = field(default_factory=list)
    revision_mismatch: bool = False
    revision_note: str = ""


def detect_revisions(
    pages_text: list[str], expected_revision: str | None = None
) -> tuple[str | None, list[str], bool, str]:
    """Read revision markers from document pages and flag mismatches."""
    found: list[str] = []
    for text in pages_text:
        for match in _REVISION_RE.finditer(text):
            rev = match.group(1)
            if rev not in found:
                found.append(rev)

    detected = found[0] if found else None
    notes: list[str] = []
    mismatch = False

    if len(found) > 1:
        mismatch = True
        notes.append(f"Multiple conflicting revisions found inside PDF: {found}")
    if expected_revision and detected and detected != expected_revision:
        mismatch = True
        notes.append(f"Detected revision '{detected}' differs from manifest '{expected_revision}'")
    elif expected_revision and not detected:
        notes.append(f"No revision marker found in PDF; using manifest '{expected_revision}'")

    return detected, found, mismatch, "; ".join(notes)


def extract_pdf_pages(
    pdf_bytes: bytes,
    ocr_engine: OCREngine | None = None,
    expected_revision: str | None = None,
    render_dpi: int = 150,
    min_text_chars_before_ocr: int = 40,
) -> ExtractedPDF:
    """Extract per-page text, rendered PNGs, and revision info from PDF bytes."""
    sha256_hex = hashlib.sha256(pdf_bytes).hexdigest()
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    pages: list[ExtractedPage] = []
    page_texts: list[str] = []

    try:
        for idx in range(len(doc)):
            page = doc[idx]
            page_num = idx + 1
            raw_text = page.get_text("text", sort=True).strip()
            pix = page.get_pixmap(dpi=render_dpi)
            png_bytes = pix.tobytes("png")
            ocr_text = ""
            is_scanned = False

            # Trigger OCR only when text layer is absent/sparse AND page has non-white content
            if len(raw_text) < min_text_chars_before_ocr and ocr_engine is not None:
                has_ink = any(b < 245 for b in pix.samples[::16])
                if has_ink:
                    ocr_text = ocr_engine.extract_text(png_bytes).strip()
                    if ocr_text:
                        is_scanned = True

            combined_text = raw_text
            if ocr_text and ocr_text not in raw_text:
                combined_text = f"{raw_text}\n[OCR_PAGE]\n{ocr_text}".strip()

            page_texts.append(combined_text)
            pages.append(
                ExtractedPage(
                    page_number=page_num,
                    text=raw_text,
                    ocr_text=ocr_text,
                    page_png_bytes=png_bytes,
                    width=float(page.rect.width),
                    height=float(page.rect.height),
                    is_scanned=is_scanned,
                )
            )
    finally:
        doc.close()

    detected, all_revs, mismatch, rev_note = detect_revisions(page_texts, expected_revision)
    return ExtractedPDF(
        document_sha256=sha256_hex,
        page_count=len(pages),
        pages=pages,
        detected_revision=detected,
        all_revisions_found=all_revs,
        revision_mismatch=mismatch,
        revision_note=rev_note,
    )
