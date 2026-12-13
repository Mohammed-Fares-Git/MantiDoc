"""General figure detector, cover classifier, caption regex extractor, and diagram OCR."""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field

import pymupdf
from PIL import Image

from maintidoc.core.interfaces import OCREngine

_CAPTION_ID_RE = re.compile(r"\b(FIG-\d{1,3})\b", re.IGNORECASE)
_GENERIC_FIG_RE = re.compile(r"\b(?:figure|sch[eé]ma|diagramme)\s+([A-Z0-9\-]{1,12})\b", re.IGNORECASE)
_COVER_MARKERS_RE = re.compile(
    r"\b(manuel\s+de\s+maintenance|projet\s+integrateur|avertissement|cover|sommaire)\b",
    re.IGNORECASE,
)


@dataclass
class ExtractedFigure:
    element_id: str
    figure_id: str | None
    is_cover: bool
    page: int
    bbox: list[float] | None
    image_bytes: bytes
    image_sha256: str
    ext: str
    width: int
    height: int
    caption_text: str = ""
    ocr_text: str = ""
    description: str = ""
    metadata: dict[str, object] = field(default_factory=dict)


def _extract_caption_for_image(
    page: pymupdf.Page,
    img_bbox: pymupdf.Rect | None,
    ocr_text: str,
) -> tuple[str | None, str]:
    """Detect figure ID (e.g. FIG-01) and caption text from OCR + nearby PDF text blocks."""
    blocks = page.get_text("blocks")
    candidate_lines: list[str] = []

    if img_bbox is not None:
        # Check text blocks inside, immediately above, or immediately below the image bbox
        search_rect = pymupdf.Rect(
            img_bbox.x0 - 20,
            img_bbox.y0 - 60,
            img_bbox.x1 + 20,
            img_bbox.y1 + 90,
        )
        for b in blocks:
            b_rect = pymupdf.Rect(b[:4])
            txt = str(b[4]).strip()
            if txt and b_rect.intersects(search_rect):
                candidate_lines.append(txt)

    # Also check OCR text inside the figure (e.g. "FIG-01 | Architecture logique du SAN")
    combined_search = "\n".join([ocr_text, *candidate_lines])
    fig_match = _CAPTION_ID_RE.search(combined_search)
    figure_id = fig_match.group(1).upper() if fig_match else None

    if not figure_id:
        # Fallback: inspect full page text if only one figure exists on the page
        page_text = page.get_text("text", sort=True)
        m = _CAPTION_ID_RE.search(page_text)
        if m:
            figure_id = m.group(1).upper()
        else:
            gm = _GENERIC_FIG_RE.search(combined_search)
            if gm:
                figure_id = f"FIG-{gm.group(1).upper()}"

    caption_lines: list[str] = []
    for line in combined_search.splitlines():
        clean = re.sub(r"\s+", " ", line).strip()
        if not clean:
            continue
        if (figure_id and figure_id in clean.upper()) or _GENERIC_FIG_RE.search(clean):
            if clean not in caption_lines:
                caption_lines.append(clean)

    return figure_id, " | ".join(caption_lines[:3])


def _classify_is_cover(
    page_num: int,
    page_text: str,
    figure_id: str | None,
    ocr_text: str,
    width: int,
    height: int,
) -> bool:
    """Classify cover illustrations vs technical figures without relying on size hacks."""
    if figure_id is not None:
        return False
    # Page 1 without a figure caption and with cover markers or sparse OCR technical text
    if page_num == 1:
        if _COVER_MARKERS_RE.search(page_text):
            return True
        if len(ocr_text.strip()) < 25:
            return True
    # Tiny icons/logos (< 80x60) are decorative, not technical figures
    if width < 80 or height < 60:
        return True
    return False


def extract_figures_from_pdf(
    pdf_bytes: bytes,
    ocr_engine: OCREngine | None = None,
) -> list[ExtractedFigure]:
    """Extract embedded figures (and vector diagrams if needed), classify cover vs schema, and OCR."""
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    figures: list[ExtractedFigure] = []
    ocr_cache: dict[str, str] = {}

    try:
        for idx in range(len(doc)):
            page = doc[idx]
            page_num = idx + 1
            page_text = page.get_text("text", sort=True)
            seen_xrefs: set[int] = set()
            img_infos = page.get_images(full=True)

            for k, info in enumerate(img_infos, 1):
                xref = info[0]
                if xref in seen_xrefs:
                    continue
                seen_xrefs.add(xref)
                payload = doc.extract_image(xref)
                if not payload or not payload.get("image"):
                    continue

                raw_bytes = payload["image"]
                with Image.open(io.BytesIO(raw_bytes)) as im:
                    rgb = im.convert("RGB")
                    width, height = rgb.size
                    buf = io.BytesIO()
                    rgb.save(buf, format="PNG")
                    png_bytes = buf.getvalue()

                img_sha = hashlib.sha256(png_bytes).hexdigest()
                rects = page.get_image_rects(xref)
                bbox = [float(x) for x in rects[0]] if rects else None
                img_rect = rects[0] if rects else None

                # Fast cover / tiny-icon pre-check: skip expensive OCR on cover photos & decorative icons
                is_tiny_icon = width < 80 or height < 60
                pre_is_cover = (
                    page_num == 1
                    and bool(_COVER_MARKERS_RE.search(page_text))
                    and not _CAPTION_ID_RE.search(page_text)
                )
                if ocr_engine is not None and not pre_is_cover and not is_tiny_icon:
                    if img_sha not in ocr_cache:
                        ocr_cache[img_sha] = ocr_engine.extract_text(png_bytes).strip()
                    ocr_text = ocr_cache[img_sha]
                else:
                    ocr_text = ""

                figure_id, caption_text = _extract_caption_for_image(page, img_rect, ocr_text)
                is_cover = pre_is_cover or _classify_is_cover(
                    page_num, page_text, figure_id, ocr_text, width, height
                )

                eid = figure_id if figure_id else f"p{page_num:02d}_image_{k:02d}"
                figures.append(
                    ExtractedFigure(
                        element_id=eid,
                        figure_id=None if is_cover else figure_id,
                        is_cover=is_cover,
                        page=page_num,
                        bbox=bbox,
                        image_bytes=png_bytes,
                        image_sha256=img_sha,
                        ext="png",
                        width=width,
                        height=height,
                        caption_text=caption_text,
                        ocr_text=ocr_text,
                        metadata={"xref": xref, "original_ext": payload.get("ext", "png")},
                    )
                )

            # Handle vector-only diagrams: only if page has vector drawings (>8 shapes),
            # a dedicated figure caption line, and that figure_id wasn't already extracted.
            if not img_infos and len(page.get_drawings()) > 8:
                extracted_fig_ids = {f.figure_id for f in figures if f.figure_id}
                caption_line_re = re.compile(r"^\s*(FIG-\d{1,3})\s*[|:]", re.MULTILINE)
                fig_matches = caption_line_re.findall(page_text)
                for fig_id in sorted(set(m.upper() for m in fig_matches)):
                    if fig_id in extracted_fig_ids:
                        continue
                    pix = page.get_pixmap(dpi=150)
                    png_bytes = pix.tobytes("png")
                    ocr_text = ocr_engine.extract_text(png_bytes).strip() if ocr_engine else ""
                    _, caption_text = _extract_caption_for_image(page, None, ocr_text)
                    figures.append(
                        ExtractedFigure(
                            element_id=fig_id,
                            figure_id=fig_id,
                            is_cover=False,
                            page=page_num,
                            bbox=[0.0, 0.0, float(page.rect.width), float(page.rect.height)],
                            image_bytes=png_bytes,
                            image_sha256=hashlib.sha256(png_bytes).hexdigest(),
                            ext="png",
                            width=pix.width,
                            height=pix.height,
                            caption_text=caption_text,
                            ocr_text=ocr_text,
                            metadata={"vector_fallback": True},
                        )
                    )
    finally:
        doc.close()

    return figures
