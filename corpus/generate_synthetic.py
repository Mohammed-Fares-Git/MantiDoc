"""Synthetic corpus generator (36 documents across SAN and UPS families) per Phase 10."""

from __future__ import annotations

import argparse
import io
from pathlib import Path

import pymupdf
import yaml
from PIL import Image, ImageDraw

from maintidoc.core.models import DocumentManifest


def _make_diagram_png(fig_id: str, title: str, boxes: list[str], led_color: str) -> bytes:
    img = Image.new("RGB", (820, 320), color=(248, 250, 252))
    draw = ImageDraw.Draw(img)
    draw.rectangle([15, 15, 805, 305], outline=(30, 64, 100), width=3)
    draw.text((30, 28), f"{fig_id} | {title}", fill=(20, 40, 80))

    x = 40
    for box in boxes[:3]:
        draw.rectangle([x, 95, x + 210, 195], outline=(40, 90, 150), width=2, fill=(235, 243, 252))
        draw.text((x + 15, 130), box, fill=(15, 30, 50))
        x += 250

    rgb_led = {"Orange": (230, 140, 20), "Rouge": (210, 40, 40), "Vert": (40, 160, 70)}.get(
        led_color, (230, 140, 20)
    )
    draw.ellipse([360, 225, 400, 265], fill=rgb_led, outline=(50, 50, 50), width=2)
    draw.text((415, 238), f"Voyant {led_color}", fill=(30, 30, 30))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _create_pdf_bytes(
    *,
    doc_id: str,
    title: str,
    revision: str,
    family: str,
    equipment_id: str,
    alarm_code: str,
    alarm_meaning: str,
    procedure_id: str,
    fig_id: str,
    led_color: str,
    boxes: list[str],
    scanned_only: bool = False,
    contradiction_note: str = "",
) -> bytes:
    doc = pymupdf.open()
    # Page 1: text + table
    p1 = doc.new_page()
    body = (
        f"{doc_id} | Revision {revision} | Document synthetique (synthetic: true)\n\n"
        f"{title}\n"
        f"Famille : {family} | Equipement : {equipment_id}\n"
        f"Procedure associee : {procedure_id}\n\n"
        f"Table des alarmes ({doc_id}-TAB-01) :\n"
        f"Code: {alarm_code} | Etat: {led_color} | Signification: {alarm_meaning}\n"
        f"Action documentaire : Consulter {procedure_id} et {fig_id}. Aucune action destructive.\n"
    )
    if contradiction_note:
        body += f"\nNote de revision : {contradiction_note}\n"

    if scanned_only:
        # Render text into an image with zero PDF text layer to exercise OCR
        scan_img = Image.new("RGB", (800, 520), color=(255, 255, 255))
        draw = ImageDraw.Draw(scan_img)
        y = 30
        for line in body.splitlines():
            draw.text((30, y), line, fill=(10, 10, 10))
            y += 28
        sbuf = io.BytesIO()
        scan_img.save(sbuf, format="PNG")
        p1.insert_image(pymupdf.Rect(30, 30, 560, 420), stream=sbuf.getvalue())
    else:
        p1.insert_text((45, 55), body, fontsize=11)

    # Page 2: embedded diagram with FIG-xxx caption
    p2 = doc.new_page()
    p2.insert_text((45, 45), f"{doc_id} | Revision {revision} | Page 2", fontsize=10)
    p2.insert_text((45, 70), f"{fig_id} : Schema technique {equipment_id} ({procedure_id})", fontsize=11)
    diag_png = _make_diagram_png(fig_id, f"{equipment_id} - {alarm_code}", boxes, led_color)
    p2.insert_image(pymupdf.Rect(45, 100, 550, 310), stream=diag_png)

    out = doc.tobytes()
    doc.close()
    return out


def generate_synthetic_corpus(
    synthetic_dir: Path = Path("corpus/synthetic"),
    manifests_dir: Path = Path("corpus/manifests"),
    docs_per_family: int = 18,
) -> list[DocumentManifest]:
    """Generate 36 synthetic manuals/procedures across SAN and UPS with confusable codes."""
    synthetic_dir.mkdir(parents=True, exist_ok=True)
    manifests_dir.mkdir(parents=True, exist_ok=True)

    san_topics = [
        ("AL-01", "Orange", "Chemin FC degrade sur port HBA", ["HBA1", "Switch FC A", "Ctrl A"]),
        ("AL-02", "Orange", "Disque en pre-alerte SMART", ["Enceinte", "Disque B03", "Ctrl B"]),
        ("AL-03", "Rouge", "Volume LUN indisponible", ["Hotes", "Fabric B", "LUN-DB"]),
        ("AL-04", "Orange", "Capacite libre faible sur pool", ["Pool-01", "Volume", "Supervision"]),
        ("AL-05", "Orange", "Synchronisation cache controleur", ["Ctrl A", "Cache", "Ctrl B"]),
        ("AL-06", "Rouge", "Perte redondance alimentation baie", ["PSU-1", "PSU-2", "Chassis"]),
    ]
    ups_topics = [
        ("AL-01", "Orange", "Surcharge onduleur et passage bypass", ["Entree AC", "Onduleur", "Bypass"]),
        ("AL-02", "Orange", "Temperature batterie elevee", ["Module B1", "Sonde Temp", "Ventilation"]),
        ("AL-03", "Rouge", "Defaut onduleur critique perte sortie", ["Redresseur", "Onduleur", "Sortie"]),
        ("AL-04", "Orange", "Autonomie batterie inferieure au seuil", ["Batterie", "Chargeur", "Supervision"]),
        ("AL-05", "Orange", "Desequilibre tension phase L2", ["Phase L1", "Phase L2", "Phase L3"]),
        ("AL-06", "Rouge", "Arret urgence EPO declenche", ["Bouton EPO", "Relais", "Distribution"]),
    ]

    manifests: list[DocumentManifest] = []
    for family, topics, eq_list, base_groups in [
        ("SAN", san_topics, ["SAN-LAB-2000", "SAN-LAB-3000"], ["tech_san", "lead_maintenance", "admin"]),
        ("UPS", ups_topics, ["UPS-LAB-5000", "UPS-LAB-6000"], ["tech_energy", "lead_maintenance", "admin"]),
    ]:
        for i in range(1, docs_per_family + 1):
            code, led, meaning, boxes = topics[(i - 1) % len(topics)]
            eq_id = eq_list[(i - 1) % len(eq_list)]
            doc_id = f"SYN-{family}-{i:03d}"
            fig_id = f"FIG-{100 + i}"
            proc_id = f"PROC-{family}-{i:02d}"
            scanned = (i % 6 == 0)
            contradiction = (
                "Seuil avertissement fixe a 75% dans cette note (contredit seuil 85% de rev 1.0)."
                if i % 9 == 0
                else ""
            )
            groups = ["all", "lead_maintenance", "admin"] if i % 5 == 0 else list(base_groups)
            rev = "1.2" if i % 4 == 0 else "1.0"

            pdf_bytes = _create_pdf_bytes(
                doc_id=doc_id,
                title=f"Fiche maintenance {family} #{i:02d} — {code} ({eq_id})",
                revision=rev,
                family=family,
                equipment_id=eq_id,
                alarm_code=code,
                alarm_meaning=meaning,
                procedure_id=proc_id,
                fig_id=fig_id,
                led_color=led,
                boxes=boxes,
                scanned_only=scanned,
                contradiction_note=contradiction,
            )
            pdf_path = synthetic_dir / f"{doc_id}.pdf"
            pdf_path.write_bytes(pdf_bytes)

            manifest = DocumentManifest(
                document_id=doc_id,
                title=f"[Synthétique] {family} Manuel #{i:02d} ({code})",
                file_path=pdf_path.as_posix(),
                expected_revision=rev,
                equipment_family=family,
                equipment_ids=[eq_id],
                allowed_groups=groups,
                synthetic=True,
                language="fr",
                notes=(
                    f"Document synthétique généré ({'OCR-only scan' if scanned else 'texte+schéma'}). "
                    + contradiction
                ).strip(),
            )
            manifest_path = manifests_dir / f"{doc_id}.yaml"
            manifest_path.write_text(
                yaml.safe_dump(manifest.model_dump(mode="json"), sort_keys=False, allow_unicode=True),
                encoding="utf-8",
            )
            manifests.append(manifest)

    return manifests


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate MaintiDoc synthetic corpus")
    parser.add_argument("--docs-per-family", type=int, default=18)
    args = parser.parse_args()
    created = generate_synthetic_corpus(docs_per_family=args.docs_per_family)
    print(f"Generated {len(created)} synthetic documents and manifests (synthetic=True).")


if __name__ == "__main__":
    main()
