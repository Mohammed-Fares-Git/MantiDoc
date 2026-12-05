"""Server-side equipment & tool authorization for MCP calls."""

from __future__ import annotations

from maintidoc.core.exceptions import AccessDeniedError

# Equipment prefix -> required access groups
EQUIPMENT_ACL_MAP: dict[str, list[str]] = {
    "SAN-": ["tech_san", "lead_maintenance", "admin"],
    "UPS-": ["tech_energy", "lead_maintenance", "admin"],
}


def required_groups_for_equipment(equipment_id: str) -> list[str]:
    upper = equipment_id.upper()
    for prefix, groups in EQUIPMENT_ACL_MAP.items():
        if upper.startswith(prefix):
            return groups
    return ["lead_maintenance", "admin"]


def authorize_equipment_access(equipment_id: str, caller_groups: list[str]) -> None:
    """Enforce group-based access control on every MCP tool call."""
    if not caller_groups:
        raise AccessDeniedError(f"Accès refusé à l'équipement {equipment_id} : aucun groupe.")
    allowed = set(required_groups_for_equipment(equipment_id))
    if not (allowed & set(caller_groups)):
        raise AccessDeniedError(
            f"Accès refusé à l'équipement {equipment_id} pour les groupes {caller_groups}."
        )
