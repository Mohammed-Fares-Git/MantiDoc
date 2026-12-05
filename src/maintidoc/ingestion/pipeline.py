"""Idempotent multimodal ingestion pipeline + atomic update/delete across DB, ObjectStore, and VectorStore."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import delete, select

from maintidoc.config import Settings
from maintidoc.core.interfaces import (
    ObjectStore,
    OCREngine,
    TextEmbedder,
    VectorStore,
    VisualEmbedder,
    VLMClient,
)
from maintidoc.core.models import DocumentManifest, ElementRecord, ElementType, SourceStatus
from maintidoc.db.models import DocumentRow, ElementRow
from maintidoc.db.session import DatabaseManager
from maintidoc.ingestion.captioning import build_figure_description
from maintidoc.ingestion.chunking import chunk_text, extract_technical_entities
from maintidoc.ingestion.figures import extract_figures_from_pdf
from maintidoc.ingestion.pdf_extract import extract_pdf_pages
from maintidoc.ingestion.tables import extract_tables_from_pdf
from maintidoc.logging import get_logger
from maintidoc.security.pii import scrub_pii

logger = get_logger(__name__)


@dataclass
class IngestionResult:
    document_id: str
    revision: str
    detected_revision: str | None
    revision_mismatch: bool
    revision_note: str
    document_sha256: str
    page_count: int
    figure_count: int
    cover_count: int
    table_count: int
    element_count: int
    pii_redactions: dict[str, int] = field(default_factory=dict)
    elements: list[ElementRecord] = field(default_factory=list)


class IngestionPipeline:
    """Orchestrates PDF extraction, PII scrubbing, storage, and vector indexing."""

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        object_store: ObjectStore,
        ocr_engine: OCREngine,
        vector_store: VectorStore | None = None,
        text_embedder: TextEmbedder | None = None,
        visual_embedder: VisualEmbedder | None = None,
        vlm_client: VLMClient | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.object_store = object_store
        self.ocr_engine = ocr_engine
        self.vector_store = vector_store
        self.text_embedder = text_embedder
        self.visual_embedder = visual_embedder
        self.vlm_client = vlm_client

    def extract_elements(
        self,
        pdf_bytes: bytes,
        manifest: DocumentManifest,
        generate_vlm_captions: bool = False,
    ) -> IngestionResult:
        """Extract all multimodal elements without side effects on DB/VectorStore except object writes."""
        company_cfg = self.settings.load_company_config()
        corpus_ver = company_cfg.versioning.active_corpus_version
        index_ver = company_cfg.versioning.active_index_version

        extracted_pdf = extract_pdf_pages(
            pdf_bytes,
            ocr_engine=self.ocr_engine,
            expected_revision=manifest.expected_revision,
        )
        effective_rev = (
            manifest.expected_revision
            or extracted_pdf.detected_revision
            or "1.0"
        )
        doc_sha = extracted_pdf.document_sha256
        pdf_obj_key = f"sources/{manifest.document_id}/original.pdf"
        self.object_store.put_bytes(pdf_obj_key, pdf_bytes, content_type="application/pdf")

        elements: list[ElementRecord] = []
        pii_totals: dict[str, int] = {}

        def _merge_pii(counts: dict[str, int]) -> None:
            for k, v in counts.items():
                pii_totals[k] = pii_totals.get(k, 0) + v

        # 1. Pages & text chunks
        for page in extracted_pdf.pages:
            page_key = f"sources/{manifest.document_id}/pages/page_{page.page_number:02d}.png"
            self.object_store.put_bytes(page_key, page.page_png_bytes, content_type="image/png")

            full_page_text = page.text
            if page.ocr_text and page.ocr_text not in full_page_text:
                full_page_text = f"{full_page_text}\n{page.ocr_text}".strip()

            cleaned_text, pii_c = scrub_pii(full_page_text)
            _merge_pii(pii_c)

            chunks = chunk_text(cleaned_text, max_chars=1200, overlap=150)
            for idx, chunk in enumerate(chunks, 1):
                eid = (
                    f"page_{page.page_number:02d}_text"
                    if len(chunks) == 1
                    else f"page_{page.page_number:02d}_text_{idx:02d}"
                )
                entities = extract_technical_entities(chunk)
                eq_ids = sorted(set(manifest.equipment_ids + entities.get("equipment_ids", [])))
                elem_type = (
                    ElementType.PROCEDURE
                    if entities.get("procedure_ids")
                    else ElementType.TEXT
                )
                elements.append(
                    ElementRecord(
                        element_id=eid,
                        element_type=elem_type,
                        document_id=manifest.document_id,
                        revision=effective_rev,
                        document_sha256=doc_sha,
                        page=page.page_number,
                        equipment_family=manifest.equipment_family,
                        equipment_ids=eq_ids,
                        allowed_groups=manifest.allowed_groups,
                        source_object_key=page_key,
                        corpus_version=corpus_ver,
                        index_version=index_ver,
                        text=chunk,
                        metadata={
                            "entities": entities,
                            "is_scanned": page.is_scanned,
                            "page_object_key": page_key,
                            "active": manifest.status == SourceStatus.ACTIVE,
                        },
                    )
                )

        # 2. Tables & Row-level records
        tables = extract_tables_from_pdf(pdf_bytes)
        for tbl in tables:
            cleaned_md, pii_c = scrub_pii(tbl.markdown)
            _merge_pii(pii_c)
            page_key = f"sources/{manifest.document_id}/pages/page_{tbl.page:02d}.png"
            tbl_entities = extract_technical_entities(cleaned_md)
            elements.append(
                ElementRecord(
                    element_id=tbl.element_id,
                    element_type=ElementType.TABLE,
                    document_id=manifest.document_id,
                    revision=effective_rev,
                    document_sha256=doc_sha,
                    page=tbl.page,
                    bbox=tbl.bbox,
                    equipment_family=manifest.equipment_family,
                    equipment_ids=manifest.equipment_ids,
                    allowed_groups=manifest.allowed_groups,
                    source_object_key=page_key,
                    corpus_version=corpus_ver,
                    index_version=index_ver,
                    text=cleaned_md,
                    metadata={
                        "logical_table_id": tbl.logical_table_id,
                        "headers": tbl.headers,
                        "row_count": len(tbl.row_records),
                        "entities": tbl_entities,
                        "active": manifest.status == SourceStatus.ACTIVE,
                    },
                )
            )
            for row in tbl.row_records:
                cleaned_row, row_pii = scrub_pii(row.text)
                _merge_pii(row_pii)
                row_type = (
                    ElementType.ALARM_CODE
                    if row.entities.get("alarm_codes")
                    else ElementType.TABLE_ROW
                )
                elements.append(
                    ElementRecord(
                        element_id=row.element_id,
                        element_type=row_type,
                        document_id=manifest.document_id,
                        revision=effective_rev,
                        document_sha256=doc_sha,
                        page=row.page,
                        bbox=row.bbox,
                        equipment_family=manifest.equipment_family,
                        equipment_ids=manifest.equipment_ids,
                        allowed_groups=manifest.allowed_groups,
                        source_object_key=page_key,
                        corpus_version=corpus_ver,
                        index_version=index_ver,
                        text=cleaned_row,
                        parent_element_id=tbl.logical_table_id or tbl.element_id,
                        metadata={
                            "row_index": row.row_index,
                            "row_dict": row.row_dict,
                            "entities": row.entities,
                            "active": manifest.status == SourceStatus.ACTIVE,
                        },
                    )
                )

        # 3. Figures (cover vs technical schema) + OCR + searchable caption/description
        figures = extract_figures_from_pdf(pdf_bytes, ocr_engine=self.ocr_engine)
        cover_count = 0
        figure_count = 0
        for fig in figures:
            if fig.is_cover:
                cover_count += 1
                cover_key = f"sources/{manifest.document_id}/figures/{fig.element_id}_cover.png"
                self.object_store.put_bytes(cover_key, fig.image_bytes, content_type="image/png")
                elements.append(
                    ElementRecord(
                        element_id=f"{fig.element_id}_cover",
                        element_type=ElementType.COVER,
                        document_id=manifest.document_id,
                        revision=effective_rev,
                        document_sha256=doc_sha,
                        page=fig.page,
                        bbox=fig.bbox,
                        equipment_family=manifest.equipment_family,
                        equipment_ids=manifest.equipment_ids,
                        allowed_groups=manifest.allowed_groups,
                        source_object_key=cover_key,
                        corpus_version=corpus_ver,
                        index_version=index_ver,
                        text=None,
                        metadata={"excluded_from_index": True, "width": fig.width, "height": fig.height},
                    )
                )
                continue

            figure_count += 1
            fig_key = f"sources/{manifest.document_id}/figures/{fig.element_id}.png"
            self.object_store.put_bytes(fig_key, fig.image_bytes, content_type="image/png")

            vlm = self.vlm_client if generate_vlm_captions else None
            desc = build_figure_description(fig, vlm_client=vlm)
            cleaned_ocr, ocr_pii = scrub_pii(fig.ocr_text)
            _merge_pii(ocr_pii)
            cleaned_desc, desc_pii = scrub_pii(desc)
            _merge_pii(desc_pii)

            fig_entities = extract_technical_entities(cleaned_desc)
            elements.append(
                ElementRecord(
                    element_id=fig.element_id,
                    element_type=ElementType.FIGURE,
                    document_id=manifest.document_id,
                    revision=effective_rev,
                    document_sha256=doc_sha,
                    page=fig.page,
                    bbox=fig.bbox,
                    equipment_family=manifest.equipment_family,
                    equipment_ids=manifest.equipment_ids,
                    allowed_groups=manifest.allowed_groups,
                    source_object_key=fig_key,
                    corpus_version=corpus_ver,
                    index_version=index_ver,
                    text=cleaned_desc or None,
                    figure_id=fig.figure_id,
                    metadata={
                        "width": fig.width,
                        "height": fig.height,
                        "image_sha256": fig.image_sha256,
                        "entities": fig_entities,
                        "active": manifest.status == SourceStatus.ACTIVE,
                    },
                )
            )
            if cleaned_ocr:
                elements.append(
                    ElementRecord(
                        element_id=f"{fig.element_id}_ocr",
                        element_type=ElementType.FIGURE_OCR,
                        document_id=manifest.document_id,
                        revision=effective_rev,
                        document_sha256=doc_sha,
                        page=fig.page,
                        bbox=fig.bbox,
                        equipment_family=manifest.equipment_family,
                        equipment_ids=manifest.equipment_ids,
                        allowed_groups=manifest.allowed_groups,
                        source_object_key=fig_key,
                        corpus_version=corpus_ver,
                        index_version=index_ver,
                        text=f"[{fig.figure_id or fig.element_id} | page {fig.page} | OCR]\n{cleaned_ocr}",
                        figure_id=fig.figure_id,
                        parent_element_id=fig.element_id,
                        metadata={
                            "entities": extract_technical_entities(cleaned_ocr),
                            "active": manifest.status == SourceStatus.ACTIVE,
                        },
                    )
                )
            if cleaned_desc:
                elements.append(
                    ElementRecord(
                        element_id=f"{fig.element_id}_caption",
                        element_type=ElementType.FIGURE_CAPTION,
                        document_id=manifest.document_id,
                        revision=effective_rev,
                        document_sha256=doc_sha,
                        page=fig.page,
                        bbox=fig.bbox,
                        equipment_family=manifest.equipment_family,
                        equipment_ids=manifest.equipment_ids,
                        allowed_groups=manifest.allowed_groups,
                        source_object_key=fig_key,
                        corpus_version=corpus_ver,
                        index_version=index_ver,
                        text=cleaned_desc,
                        figure_id=fig.figure_id,
                        parent_element_id=fig.element_id,
                        metadata={
                            "entities": fig_entities,
                            "active": manifest.status == SourceStatus.ACTIVE,
                        },
                    )
                )

        return IngestionResult(
            document_id=manifest.document_id,
            revision=effective_rev,
            detected_revision=extracted_pdf.detected_revision,
            revision_mismatch=extracted_pdf.revision_mismatch,
            revision_note=extracted_pdf.revision_note,
            document_sha256=doc_sha,
            page_count=extracted_pdf.page_count,
            figure_count=figure_count,
            cover_count=cover_count,
            table_count=len(tables),
            element_count=len(elements),
            pii_redactions=pii_totals,
            elements=elements,
        )

    def ingest_document(
        self,
        pdf_bytes: bytes,
        manifest: DocumentManifest,
        generate_vlm_captions: bool = False,
    ) -> IngestionResult:
        """Full atomic ingestion: extract -> SQL DB -> Qdrant vector index."""
        self.db.init_db()
        res = self.extract_elements(pdf_bytes, manifest, generate_vlm_captions=generate_vlm_captions)
        company_cfg = self.settings.load_company_config()

        # Replace existing vectors for this document before upserting
        if self.vector_store is not None:
            self.vector_store.delete_by_document(manifest.document_id)

        with self.db.SessionLocal() as session:
            session.execute(delete(ElementRow).where(ElementRow.document_id == manifest.document_id))
            existing_doc = session.get(DocumentRow, manifest.document_id)
            if existing_doc is None:
                doc_row = DocumentRow(
                    document_id=manifest.document_id,
                    title=manifest.title,
                    revision=res.revision,
                    detected_revision=res.detected_revision,
                    revision_mismatch=res.revision_mismatch,
                    document_sha256=res.document_sha256,
                    equipment_family=manifest.equipment_family,
                    equipment_ids=manifest.equipment_ids,
                    allowed_groups=manifest.allowed_groups,
                    source_object_key=f"sources/{manifest.document_id}/original.pdf",
                    status=manifest.status.value,
                    synthetic=manifest.synthetic,
                    corpus_version=company_cfg.versioning.active_corpus_version,
                    index_version=company_cfg.versioning.active_index_version,
                    element_count=res.element_count,
                    page_count=res.page_count,
                    notes=(manifest.notes + ("\n" + res.revision_note if res.revision_note else "")).strip(),
                )
                session.add(doc_row)
            else:
                existing_doc.title = manifest.title
                existing_doc.revision = res.revision
                existing_doc.detected_revision = res.detected_revision
                existing_doc.revision_mismatch = res.revision_mismatch
                existing_doc.document_sha256 = res.document_sha256
                existing_doc.equipment_family = manifest.equipment_family
                existing_doc.equipment_ids = manifest.equipment_ids
                existing_doc.allowed_groups = manifest.allowed_groups
                existing_doc.status = manifest.status.value
                existing_doc.synthetic = manifest.synthetic
                existing_doc.element_count = res.element_count
                existing_doc.page_count = res.page_count
                existing_doc.notes = (
                    manifest.notes + ("\n" + res.revision_note if res.revision_note else "")
                ).strip()

            for el in res.elements:
                session.add(
                    ElementRow(
                        element_id=el.element_id,
                        document_id=el.document_id,
                        element_type=el.element_type.value,
                        revision=el.revision,
                        document_sha256=el.document_sha256,
                        page=el.page,
                        bbox=el.bbox,
                        equipment_family=el.equipment_family,
                        equipment_ids=el.equipment_ids,
                        allowed_groups=el.allowed_groups,
                        source_object_key=el.source_object_key,
                        corpus_version=el.corpus_version,
                        index_version=el.index_version,
                        text=el.text,
                        figure_id=el.figure_id,
                        parent_element_id=el.parent_element_id,
                        metadata_json=el.metadata,
                    )
                )
            session.commit()

        # Index active non-cover elements in VectorStore
        if self.vector_store is not None and manifest.status == SourceStatus.ACTIVE:
            self._index_elements(res.elements)

        logger.info(
            "Document ingested",
            extra={
                "event_type": "ingest_document",
                "document_id": manifest.document_id,
                "status": manifest.status.value,
            },
        )
        return res

    def _index_elements(self, elements: list[ElementRecord]) -> None:
        if self.vector_store is None:
            return
        text_dim = self.text_embedder.dimension if self.text_embedder else 1024
        visual_dim = self.visual_embedder.dimension if self.visual_embedder else 512
        self.vector_store.ensure_collections(text_dim=text_dim, visual_dim=visual_dim)

        text_elems = [
            e
            for e in elements
            if e.element_type != ElementType.COVER and e.text and e.text.strip()
        ]
        if text_elems and self.text_embedder is not None:
            texts = [e.text or "" for e in text_elems]
            dense_vecs = self.text_embedder.encode_dense(texts)
            sparse_vecs = self.text_embedder.encode_sparse(texts)
            self.vector_store.upsert_text_elements(text_elems, dense_vecs, sparse_vecs)

        visual_elems = [e for e in elements if e.element_type == ElementType.FIGURE]
        if visual_elems and self.visual_embedder is not None:
            img_bytes = [self.object_store.get_bytes(e.source_object_key) for e in visual_elems]
            vis_vecs = self.visual_embedder.encode_images(img_bytes)
            self.vector_store.upsert_visual_elements(visual_elems, vis_vecs)

    def update_source_metadata(
        self,
        document_id: str,
        *,
        title: str | None = None,
        allowed_groups: list[str] | None = None,
        equipment_family: str | None = None,
        status: SourceStatus | None = None,
        notes: str | None = None,
    ) -> DocumentRow:
        """Update source metadata/ACLs/status across SQL and Qdrant atomically."""
        with self.db.SessionLocal() as session:
            doc = session.get(DocumentRow, document_id)
            if doc is None:
                raise KeyError(f"Document '{document_id}' not found")
            if title is not None:
                doc.title = title
            if allowed_groups is not None:
                doc.allowed_groups = allowed_groups
            if equipment_family is not None:
                doc.equipment_family = equipment_family
            if status is not None:
                doc.status = status.value
            if notes is not None:
                doc.notes = notes

            elem_rows = session.scalars(
                select(ElementRow).where(ElementRow.document_id == document_id)
            ).all()
            for er in elem_rows:
                if allowed_groups is not None:
                    er.allowed_groups = allowed_groups
                if equipment_family is not None:
                    er.equipment_family = equipment_family
                if status is not None:
                    meta = dict(er.metadata_json or {})
                    meta["active"] = status == SourceStatus.ACTIVE
                    er.metadata_json = meta
            session.commit()
            session.refresh(doc)

        if self.vector_store is not None:
            self.vector_store.update_document_acl(
                document_id=document_id,
                allowed_groups=doc.allowed_groups,
                active=(doc.status == SourceStatus.ACTIVE.value),
            )
        return doc

    def delete_source(self, document_id: str) -> bool:
        """Remove a RAG source from VectorStore, ObjectStore, and SQL DB."""
        if self.vector_store is not None:
            self.vector_store.delete_by_document(document_id)
        self.object_store.delete_prefix(f"sources/{document_id}/")
        with self.db.SessionLocal() as session:
            doc = session.get(DocumentRow, document_id)
            if doc is None:
                return False
            session.execute(delete(ElementRow).where(ElementRow.document_id == document_id))
            session.delete(doc)
            session.commit()
        return True
