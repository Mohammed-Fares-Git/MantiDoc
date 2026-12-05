"""Phase 1 tests: SAN-MAN-001 extraction, OCR, tables, figures, revision mismatch, PII, and lifecycle."""

from __future__ import annotations

from pathlib import Path

import pytest

from maintidoc.config import Settings
from maintidoc.core.models import ElementType, SourceStatus
from maintidoc.db.models import DocumentRow, ElementRow
from maintidoc.db.session import DatabaseManager
from maintidoc.ingestion.connectors import load_manifest_file
from maintidoc.ingestion.ocr import RapidOCREngine
from maintidoc.ingestion.pipeline import IngestionPipeline
from maintidoc.ingestion.visual_check import render_bbox_overlay
from maintidoc.retrieval.embedders import HashTextEmbedder, HashVisualEmbedder
from maintidoc.retrieval.qdrant_store import QdrantVectorStore
from maintidoc.security.pii import scrub_pii
from maintidoc.storage.object_store import LocalObjectStore

PDF_PATH = Path("corpus/raw/Manuel_Maintenance_SAN_Projet_Integrateur.pdf")
MANIFEST_PATH = Path("corpus/manifests/SAN-MAN-001.yaml")


@pytest.mark.integration
def test_san_man_001_full_ingestion_and_lifecycle(tmp_path: Path) -> None:
    assert PDF_PATH.exists(), "Demo PDF missing in corpus/raw/"
    pdf_bytes = PDF_PATH.read_bytes()
    manifest = load_manifest_file(MANIFEST_PATH)

    settings = Settings(
        app_env="test",
        postgres_dsn=f"sqlite:///{tmp_path / 'test.db'}",
        local_data_dir=tmp_path,
        object_store_backend="local",
        qdrant_in_memory=True,
        text_embedder_backend="hash",
        visual_embedder_backend="hash",
    )
    db = DatabaseManager(settings)
    obj_store = LocalObjectStore(tmp_path / "objects")
    vec_store = QdrantVectorStore(in_memory=True)
    pipeline = IngestionPipeline(
        settings=settings,
        db=db,
        object_store=obj_store,
        ocr_engine=RapidOCREngine(),
        vector_store=vec_store,
        text_embedder=HashTextEmbedder(),
        visual_embedder=HashVisualEmbedder(),
    )

    res = pipeline.ingest_document(pdf_bytes, manifest)

    assert res.page_count == 9
    assert res.figure_count == 5
    assert res.cover_count == 1
    assert res.table_count >= 6
    assert res.revision == "1.1"
    assert res.detected_revision == "1.1"
    assert res.revision_mismatch is True

    # Figures FIG-01..FIG-05 on pages 2..6
    figs = [e for e in res.elements if e.element_type == ElementType.FIGURE]
    assert [(f.figure_id, f.page) for f in figs] == [
        ("FIG-01", 2),
        ("FIG-02", 3),
        ("FIG-03", 4),
        ("FIG-04", 5),
        ("FIG-05", 6),
    ]

    # Cover classified separately and excluded
    covers = [e for e in res.elements if e.element_type == ElementType.COVER]
    assert len(covers) == 1
    assert covers[0].page == 1
    assert covers[0].metadata.get("excluded_from_index") is True

    # OCR extracted text inside diagrams (e.g. Switch FC A in FIG-01/FIG-02, Disque in FIG-03)
    ocr_elems = [e for e in res.elements if e.element_type == ElementType.FIGURE_OCR]
    assert len(ocr_elems) == 5
    combined_ocr = "\n".join(e.text or "" for e in ocr_elems)
    assert "Switch FC A" in combined_ocr
    assert "Orange" in combined_ocr

    # ALARM-TAB-01 rows AL-00..AL-04
    alarm_rows = [e for e in res.elements if e.element_type == ElementType.ALARM_CODE]
    found_alarms = {
        code
        for r in alarm_rows
        for code in r.metadata.get("entities", {}).get("alarm_codes", [])
    }
    assert {"AL-00", "AL-01", "AL-02", "AL-03", "AL-04"}.issubset(found_alarms)

    # Incident rows INC-104..INC-130
    table_rows = [e for e in res.elements if e.element_type == ElementType.TABLE_ROW]
    found_incidents = {
        inc
        for r in table_rows
        for inc in r.metadata.get("entities", {}).get("ticket_ids", [])
    }
    assert {"INC-104", "INC-117", "INC-125", "INC-130"}.issubset(found_incidents)

    # Visual bbox overlay script
    overlays = render_bbox_overlay(pdf_bytes, tmp_path / "overlays")
    assert len(overlays) == 9
    assert all(p.exists() and p.stat().st_size > 0 for p in overlays)

    # Source metadata update & delete lifecycle
    updated = pipeline.update_source_metadata(
        "SAN-MAN-001",
        allowed_groups=["lead_maintenance"],
        status=SourceStatus.DISABLED,
    )
    assert updated.status == "disabled"
    assert updated.allowed_groups == ["lead_maintenance"]

    assert pipeline.delete_source("SAN-MAN-001") is True
    with db.SessionLocal() as session:
        assert session.get(DocumentRow, "SAN-MAN-001") is None
        assert session.query(ElementRow).filter_by(document_id="SAN-MAN-001").count() == 0


@pytest.mark.unit
def test_pii_scrubber_preserves_technical_ids() -> None:
    sample = (
        "Tech Jean Dupont (jean.dupont@example.com, +33 6 12 34 56 78) "
        "a vu AL-01 sur SAN-LAB-2000 (FIG-02, DIAG-FC-01, INC-104)."
    )
    cleaned, counts = scrub_pii(sample)
    assert "[EMAIL_REDACTED]" in cleaned
    assert "[PHONE_REDACTED]" in cleaned
    assert "AL-01" in cleaned
    assert "SAN-LAB-2000" in cleaned
    assert "FIG-02" in cleaned
    assert "DIAG-FC-01" in cleaned
    assert "INC-104" in cleaned
    assert counts["EMAIL_REDACTED"] == 1
    assert counts["PHONE_REDACTED"] == 1
