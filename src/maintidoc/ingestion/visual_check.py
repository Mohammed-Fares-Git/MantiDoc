"""Visual bounding-box verification overlay script for extracted tables and figures."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw

from maintidoc.ingestion.figures import extract_figures_from_pdf
from maintidoc.ingestion.ocr import NoopOCREngine
from maintidoc.ingestion.pdf_extract import extract_pdf_pages
from maintidoc.ingestion.tables import extract_tables_from_pdf


def render_bbox_overlay(pdf_bytes: bytes, output_dir: Path, render_dpi: int = 150) -> list[Path]:
    """Draw bounding boxes of figures (blue), cover (red), and tables (green) onto page PNGs."""
    output_dir.mkdir(parents=True, exist_ok=True)
    extracted = extract_pdf_pages(pdf_bytes, ocr_engine=NoopOCREngine(), render_dpi=render_dpi)
    tables = extract_tables_from_pdf(pdf_bytes)
    figures = extract_figures_from_pdf(pdf_bytes, ocr_engine=NoopOCREngine())

    scale = render_dpi / 72.0
    saved: list[Path] = []

    for page in extracted.pages:
        with Image.open(io.BytesIO(page.page_png_bytes)) as im:
            canvas = im.convert("RGB")
        draw = ImageDraw.Draw(canvas)

        for tbl in tables:
            if tbl.page == page.page_number and tbl.bbox:
                x0, y0, x1, y1 = [c * scale for c in tbl.bbox]
                draw.rectangle([x0, y0, x1, y1], outline=(0, 160, 60), width=3)
                label = tbl.logical_table_id or tbl.element_id
                draw.text((x0 + 4, max(0, y0 - 14)), label, fill=(0, 140, 40))

        for fig in figures:
            if fig.page == page.page_number and fig.bbox:
                x0, y0, x1, y1 = [c * scale for c in fig.bbox]
                color = (200, 40, 40) if fig.is_cover else (25, 100, 210)
                label = "COVER (excluded)" if fig.is_cover else (fig.figure_id or fig.element_id)
                draw.rectangle([x0, y0, x1, y1], outline=color, width=3)
                draw.text((x0 + 4, max(0, y0 - 14)), label, fill=color)

        out_path = output_dir / f"page_{page.page_number:02d}_overlay.png"
        canvas.save(out_path, format="PNG")
        saved.append(out_path)

    return saved
