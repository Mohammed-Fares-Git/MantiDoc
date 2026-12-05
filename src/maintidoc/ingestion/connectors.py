"""Configurable RAG source connectors (manifest directory, watched folder)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from maintidoc.core.models import DocumentManifest


def load_manifest_file(manifest_path: Path) -> DocumentManifest:
    raw: dict[str, Any] = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    return DocumentManifest.model_validate(raw)


def discover_manifests(manifests_dir: Path) -> list[DocumentManifest]:
    if not manifests_dir.exists():
        return []
    manifests: list[DocumentManifest] = []
    for path in sorted(manifests_dir.glob("*.yaml")) + sorted(manifests_dir.glob("*.yml")):
        manifests.append(load_manifest_file(path))
    return manifests


def discover_dropzone_pdfs(
    dropzone_dir: Path,
    default_family: str,
    default_groups: list[str],
) -> list[tuple[Path, DocumentManifest]]:
    """Allow companies to drop raw PDFs into a configured folder for auto-ingestion."""
    if not dropzone_dir.exists():
        return []
    items: list[tuple[Path, DocumentManifest]] = []
    for pdf_path in sorted(dropzone_dir.glob("*.pdf")):
        doc_id = pdf_path.stem.upper().replace(" ", "-")
        manifest = DocumentManifest(
            document_id=doc_id,
            title=pdf_path.stem,
            file_path=str(pdf_path),
            equipment_family=default_family,
            allowed_groups=list(default_groups),
        )
        items.append((pdf_path, manifest))
    return items
