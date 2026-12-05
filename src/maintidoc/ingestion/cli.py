"""CLI entrypoint for ingesting documents via manifest or folder."""

from __future__ import annotations

import argparse
from pathlib import Path

from maintidoc.config import get_settings
from maintidoc.core.container import build_ingestion_pipeline
from maintidoc.ingestion.connectors import discover_manifests, load_manifest_file


def main() -> None:
    parser = argparse.ArgumentParser(description="MaintiDoc Ingestion CLI")
    parser.add_argument("--manifest", type=Path, help="Single manifest YAML to ingest")
    parser.add_argument("--manifests-dir", type=Path, help="Directory of manifest YAMLs")
    parser.add_argument("--vlm-captions", action="store_true", help="Generate VLM figure captions")
    args = parser.parse_args()

    settings = get_settings()
    pipeline = build_ingestion_pipeline(settings)

    manifests = []
    if args.manifest:
        manifests.append(load_manifest_file(args.manifest))
    elif args.manifests_dir:
        manifests.extend(discover_manifests(args.manifests_dir))
    else:
        manifests.extend(discover_manifests(Path("corpus/manifests")))

    for m in manifests:
        pdf_path = Path(m.file_path)
        if not pdf_path.exists():
            print(f"[SKIP] Missing PDF for {m.document_id}: {pdf_path}")
            continue
        res = pipeline.ingest_document(
            pdf_path.read_bytes(),
            m,
            generate_vlm_captions=args.vlm_captions,
        )
        print(
            f"[OK] {res.document_id} rev={res.revision} (detected={res.detected_revision}, "
            f"mismatch={res.revision_mismatch}) pages={res.page_count} "
            f"figures={res.figure_count} covers={res.cover_count} "
            f"tables={res.table_count} elements={res.element_count}"
        )


if __name__ == "__main__":
    main()
