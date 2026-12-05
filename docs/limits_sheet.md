# MaintiDoc — Fiche de Limites (Limits Sheet)

## 1. Authorised Uses
- Assisting qualified maintenance technicians with **documentary search** across approved manuals, diagrams, and tables.
- Summarising retrieved evidence with **verifiable citations** (`document_id`, `revision`, `page`, `element_id`).
- Consulting historical maintenance records and open tickets via the **read-only MCP tools** (`get_equipment_history`, `get_open_tickets`).
- Preparing **ticket drafts** for explicit human review, modification, and approval.

## 2. Covered Equipment Families (Configured Demo Scope)
- **SAN (`SAN-LAB-2000`, `SAN-LAB-3000`)**: Fictional Storage Area Network arrays, Fibre Channel fabrics, controllers, and disk enclosures (`SAN-MAN-001` + 18 synthetic documents).
- **UPS (`UPS-LAB-5000`, `UPS-LAB-6000`)**: Fictional Uninterruptible Power Supply units (18 synthetic documents with deliberately confusable alarm codes).

> Note: Additional equipment families and company manuals can be added via `config/company.yaml` and the Moderator Sources dashboard.

## 3. Prohibited / Out-of-Scope Uses
MaintiDoc **MUST NOT** be used to:
1. Execute commands on physical or virtual equipment (no failover, zoning changes, LUN deletion, hot-swap, or RAID rebuild).
2. Guarantee a technical diagnosis or bypass manufacturer safety procedures.
3. Diagnose a fault solely from an indicator LED photo without alarm code, equipment model, and panel context.
4. Create tickets autonomously without explicit human approval.

## 4. Synthetic Data & Evaluation Disclosure
- `SAN-MAN-001` and all `SYN-SAN-*` / `SYN-UPS-*` documents (`synthetic: true` in manifests), users, and seeded incidents (`INC-104`..`INC-130`, `INC-201`) are **fictional/synthetic**.
- Known intentional discrepancy in `SAN-MAN-001`: footer states `Revision 1.1` while page 9 indexing notes mention `revision=1.0`; MaintiDoc automatically flags `revision_mismatch=True`.
- Latency and quality targets (`>=90%` citation support, `<30s` p95 simple latency) depend on target GPU hardware (`24 GB VRAM` with vLLM/Qwen2.5-VL-7B-Instruct) and must be benchmarked on the customer's deployment hardware.
