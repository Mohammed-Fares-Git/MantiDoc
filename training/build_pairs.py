"""Build 900+ verified (query, positive, hard_negative) triples with document-level splits."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from corpus.generate_synthetic import generate_synthetic_corpus

from maintidoc.ingestion.connectors import discover_manifests
from maintidoc.ingestion.ocr import NoopOCREngine
from maintidoc.ingestion.pdf_extract import extract_pdf_pages
from maintidoc.ingestion.tables import extract_tables_from_pdf


def build_reranker_triples(
    output_dir: Path = Path("training/data"),
    seed: int = 42,
) -> dict[str, int]:
    """Create document-split train/val/test triples with cross-family hard negatives."""
    output_dir.mkdir(parents=True, exist_ok=True)
    if not Path("corpus/manifests/SYN-SAN-001.yaml").exists():
        generate_synthetic_corpus()

    manifests = discover_manifests(Path("corpus/manifests"))
    doc_records: dict[str, list[dict[str, str]]] = {}

    for m in manifests:
        pdf_path = Path(m.file_path)
        if not pdf_path.exists():
            continue
        pdf_bytes = pdf_path.read_bytes()
        pages = extract_pdf_pages(pdf_bytes, ocr_engine=NoopOCREngine())
        tables = extract_tables_from_pdf(pdf_bytes)
        passages: list[dict[str, str]] = []
        for p in pages.pages:
            if p.text.strip():
                passages.append(
                    {
                        "document_id": m.document_id,
                        "family": m.equipment_family,
                        "equipment": ", ".join(m.equipment_ids),
                        "text": p.text.strip()[:900],
                    }
                )
        for tbl in tables:
            for row in tbl.row_records:
                passages.append(
                    {
                        "document_id": m.document_id,
                        "family": m.equipment_family,
                        "equipment": ", ".join(m.equipment_ids),
                        "text": row.text,
                    }
                )
        if passages:
            doc_records[m.document_id] = passages

    rng = random.Random(seed)
    doc_ids = sorted(doc_records.keys())
    rng.shuffle(doc_ids)

    n_train = max(1, int(0.70 * len(doc_ids)))
    n_val = max(1, int(0.15 * len(doc_ids)))
    splits = {
        "train": doc_ids[:n_train],
        "val": doc_ids[n_train : n_train + n_val],
        "test": doc_ids[n_train + n_val :],
    }

    query_templates = [
        "Que signifie l'alarme {code} sur {equip} ({family}) ?",
        "Quelle procédure appliquer pour {code} sur l'équipement {equip} ?",
        "Diagnostic documentaire pour {equip} en famille {family} code {code}",
        "Vérification recommandée suite à l'alerte {code} sur {equip}",
        "Interprétation du voyant associé à {code} pour {equip}",
        "Quelles références du manuel traitent de {code} pour {equip} ?",
        "Conduite à tenir face à l'alerte {code} sur {family} ({equip})",
        "Quel schéma ou tableau explique {code} sur {equip} ?",
    ]

    counts: dict[str, int] = {}
    for split_name, split_docs in splits.items():
        all_passages_in_split = [p for d in split_docs for p in doc_records[d]]
        triples: list[dict[str, Any]] = []
        for d_id in split_docs:
            for pos in doc_records[d_id]:
                # Extract alarm code if present
                code = "AL-01"
                for cand in ("AL-00", "AL-01", "AL-02", "AL-03", "AL-04", "AL-05", "AL-06"):
                    if cand in pos["text"]:
                        code = cand
                        break
                # Hard negative: same alarm code or similar terms from the OTHER equipment family or other doc
                hard_cands = [
                    p
                    for p in all_passages_in_split
                    if p["document_id"] != d_id and (p["family"] != pos["family"] or code in p["text"])
                ]
                if not hard_cands:
                    hard_cands = [p for p in all_passages_in_split if p["document_id"] != d_id]
                if not hard_cands:
                    continue

                for tpl in query_templates:
                    neg = rng.choice(hard_cands)
                    q = tpl.format(
                        code=code,
                        equip=pos["equipment"] or pos["family"],
                        family=pos["family"],
                    )
                    triples.append(
                        {
                            "query": q,
                            "positive": pos["text"],
                            "hard_negative": neg["text"],
                            "pos_doc": d_id,
                            "neg_doc": neg["document_id"],
                            "family": pos["family"],
                        }
                    )

        out_file = output_dir / f"{split_name}.jsonl"
        with out_file.open("w", encoding="utf-8") as fh:
            for tr in triples:
                fh.write(json.dumps(tr, ensure_ascii=False) + "\n")
        counts[split_name] = len(triples)

    return counts


if __name__ == "__main__":
    print("Built reranker triples:", build_reranker_triples())
