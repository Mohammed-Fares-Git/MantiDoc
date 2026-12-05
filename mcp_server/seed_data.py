"""Seed fictional maintenance history and open tickets from SAN-MAN-001 (section 6)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from maintidoc.db.models import TicketRow

SEED_TICKETS = [
    {
        "ticket_id": "INC-104",
        "equipment_id": "SAN-LAB-2000",
        "title": "Fabric A — Perte temporaire de chemin HBA1",
        "description": "Perte temporaire de chemin HBA1 sur Fabric A ; surveillance demandée (DIAG-FC-01).",
        "status": "closed",
        "created_by": "system_seed",
        "approved_by": "lead_maint",
        "incident_date": "2026-09-18",
        "evidence": ["FIG-02", "DIAG-FC-01"],
    },
    {
        "ticket_id": "INC-117",
        "equipment_id": "SAN-LAB-2000",
        "title": "Disque B03 — Pré-alerte",
        "description": "Pré-alerte sur disque B03 ; examen du groupe de protection (DISC-02).",
        "status": "open",
        "created_by": "system_seed",
        "approved_by": "lead_maint",
        "incident_date": "2026-10-02",
        "evidence": ["FIG-03", "DISC-02", "ALARM-TAB-01"],
    },
    {
        "ticket_id": "INC-125",
        "equipment_id": "SAN-LAB-2000",
        "title": "Volume VOL-DB — Capacité à 88 %",
        "description": "Capacité libre faible sur VOL-DB (88 %) ; analyse de tendance (AL-04).",
        "status": "open",
        "created_by": "system_seed",
        "approved_by": "lead_maint",
        "incident_date": "2026-10-20",
        "evidence": ["ALARM-TAB-01", "AL-04"],
    },
    {
        "ticket_id": "INC-130",
        "equipment_id": "SAN-LAB-2000",
        "title": "Contrôleur B — Événement non reproductible",
        "description": "Événement transitoire sur Contrôleur B ; suivi documentaire maintenu.",
        "status": "closed",
        "created_by": "system_seed",
        "approved_by": "lead_maint",
        "incident_date": "2026-10-25",
        "evidence": ["FIG-03"],
    },
    {
        "ticket_id": "INC-201",
        "equipment_id": "UPS-LAB-5000",
        "title": "Onduleur UPS-LAB-5000 — Test batterie mensuel",
        "description": "Alarme préventive batterie sur module B2 lors du test périodique.",
        "status": "open",
        "created_by": "system_seed",
        "approved_by": "lead_maint",
        "incident_date": "2026-10-28",
        "evidence": ["UPS-MAN-001"],
    },
]


def seed_maintenance_tickets(session: Session) -> int:
    inserted = 0
    for item in SEED_TICKETS:
        if session.get(TicketRow, item["ticket_id"]) is None:
            session.add(TicketRow(**item))
            inserted += 1
    if inserted:
        session.commit()
    return inserted
