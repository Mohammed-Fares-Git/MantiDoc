"""Table extraction with row-level structured records and parent table ID linking."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import pymupdf

_TABLE_ID_RE = re.compile(r"\b([A-Z]+-TAB-\d+)\b")
_ALARM_CODE_RE = re.compile(r"\b(AL-\d{2,3})\b")
_INCIDENT_ID_RE = re.compile(r"\b(INC-\d+)\b")
_QUESTION_ID_RE = re.compile(r"\b(Q\d{2,3})\b")


@dataclass
class ExtractedTableRow:
    element_id: str
    page: int
    parent_table_id: str
    row_index: int
    headers: list[str]
    row_values: list[str]
    row_dict: dict[str, str]
    text: str
    bbox: list[float] | None = None
    entities: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class ExtractedTable:
    element_id: str
    logical_table_id: str | None
    page: int
    bbox: list[float]
    headers: list[str]
    rows: list[list[str]]
    markdown: str
    row_records: list[ExtractedTableRow] = field(default_factory=list)


def _find_nearby_table_id(page: pymupdf.Page, table_bbox: tuple[float, float, float, float]) -> str | None:
    """Inspect text on the page near or referencing a table to locate IDs like ALARM-TAB-01."""
    page_text = page.get_text("text", sort=True)
    matches = _TABLE_ID_RE.findall(page_text)
    if matches:
        return str(matches[0])
    return None


def _row_to_markdown(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return ""
    sep = ["---"] * len(headers)
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(sep) + " |",
    ]
    for r in rows:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def _extract_clean_rows(page: pymupdf.Page, table: Any) -> list[list[str]]:
    """Use per-cell bbox clipping to preserve word spacing and hyphenated technical IDs."""
    if getattr(table, "rows", None):
        rows_out: list[list[str]] = []
        for row_obj in table.rows:
            cells = getattr(row_obj, "cells", [])
            row_vals: list[str] = []
            for cell_bbox in cells:
                if cell_bbox:
                    txt = page.get_text("text", clip=pymupdf.Rect(cell_bbox), sort=True)
                    row_vals.append(re.sub(r"\s+", " ", txt).strip())
                else:
                    row_vals.append("")
            rows_out.append(row_vals)
        if rows_out:
            return rows_out
    raw_rows = table.extract() or []
    return [
        [re.sub(r"\s+", " ", str(c or "")).strip() for c in (r or [])]
        for r in raw_rows
    ]


def extract_tables_from_pdf(pdf_bytes: bytes) -> list[ExtractedTable]:
    """Extract tables and structured row-level records from all PDF pages."""
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    extracted: list[ExtractedTable] = []

    try:
        for idx in range(len(doc)):
            page = doc[idx]
            page_num = idx + 1
            try:
                found = page.find_tables()
            except Exception:
                continue

            for t_idx, table in enumerate(found.tables, 1):
                raw_rows = _extract_clean_rows(page, table)
                if not raw_rows:
                    continue
                width = max(len(r or []) for r in raw_rows)
                if width == 0:
                    continue
                clean_rows = [
                    r + [""] * (width - len(r))
                    for r in raw_rows
                ]
                # Skip empty or single-header noise tables
                if not any(any(cell for cell in row) for row in clean_rows):
                    continue

                headers = [h if h else f"col_{i + 1}" for i, h in enumerate(clean_rows[0])]
                data_rows = clean_rows[1:] if len(clean_rows) > 1 else []
                eid = f"p{page_num:02d}_table_{t_idx:02d}"
                logical_id = _find_nearby_table_id(page, tuple(table.bbox))
                # Heuristic: only attach logical_id like ALARM-TAB-01 to a table containing AL-xx
                flat_text = " ".join(" ".join(r) for r in clean_rows)
                if logical_id and "ALARM" in logical_id and not _ALARM_CODE_RE.search(flat_text):
                    logical_id = None

                markdown = _row_to_markdown(headers, data_rows or clean_rows)
                row_records: list[ExtractedTableRow] = []

                for r_idx, row in enumerate(data_rows, 1):
                    if not any(row):
                        continue
                    row_dict = {headers[i]: row[i] for i in range(len(headers))}
                    row_text_parts = [f"{k}: {v}" for k, v in row_dict.items() if v]
                    prefix = f"[{logical_id or eid} | page {page_num}] "
                    row_text = prefix + " | ".join(row_text_parts)

                    entities: dict[str, list[str]] = {}
                    alarms = _ALARM_CODE_RE.findall(row_text)
                    incidents = _INCIDENT_ID_RE.findall(row_text)
                    questions = _QUESTION_ID_RE.findall(row_text)
                    if alarms:
                        entities["alarm_codes"] = sorted(set(alarms))
                    if incidents:
                        entities["ticket_ids"] = sorted(set(incidents))
                    if questions:
                        entities["question_ids"] = sorted(set(questions))

                    row_eid = f"{eid}_row_{r_idx:02d}"
                    row_records.append(
                        ExtractedTableRow(
                            element_id=row_eid,
                            page=page_num,
                            parent_table_id=logical_id or eid,
                            row_index=r_idx,
                            headers=headers,
                            row_values=row,
                            row_dict=row_dict,
                            text=row_text,
                            bbox=[float(x) for x in table.bbox],
                            entities=entities,
                        )
                    )

                extracted.append(
                    ExtractedTable(
                        element_id=eid,
                        logical_table_id=logical_id,
                        page=page_num,
                        bbox=[float(x) for x in table.bbox],
                        headers=headers,
                        rows=clean_rows,
                        markdown=markdown,
                        row_records=row_records,
                    )
                )
    finally:
        doc.close()

    return extracted
