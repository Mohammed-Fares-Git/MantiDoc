# MaintiDoc — Demonstration Script (Spec Section 14)

## Option A: One-Command Offline Demo
Run the automated end-to-end script covering all 7 steps:
```bash
python scripts/run_demo.py
```

## Option B: Full Stack Interactive Demo (Docker + API + UI)
1. Start backing services:
   ```bash
   docker compose up -d postgres qdrant minio minio-init mlflow
   ```
2. Ingest `SAN-MAN-001`:
   ```bash
   python -m maintidoc.ingestion.cli --manifest corpus/manifests/SAN-MAN-001.yaml
   ```
3. Start MCP server, FastAPI API, and Streamlit UI:
   ```bash
   uvicorn mcp_server.server:app --port 8001
   uvicorn maintidoc.api.app:app --port 8000
   streamlit run src/maintidoc/ui/app.py --server.port 8501
   ```
4. Walk through the 7 scenarios in the UI (`http://localhost:8501`):
   1. **Question + Photo**: Log in as `tech_san`, upload a panel photo, ask *"Que signifie l'alarme AL-01 sur SAN-LAB-2000 ? Consulte l'historique et prépare un ticket."*
   2. **Sourced Answer**: Inspect citations pointing to `SAN-MAN-001`, `ALARM-TAB-01`, `FIG-02` and signed figure previews.
   3. **MCP History**: Expand *Historique MCP & tickets ouverts* to view `INC-104`, `INC-117`, `INC-125`, `INC-130`.
   4. **Human Approval**: Review the ticket draft, click **Approuver et créer le ticket**, verify the new ticket ID returned by MCP.
   5. **Ambiguous Image**: Upload an orange LED photo without alarm code; confirm MaintiDoc returns `needs_clarification`.
   6. **Access Denied & Injection Blocked**: Log in as `tech_energy` and query `SAN-LAB-2000` (blocked by ACL -> `insufficient_evidence` + 403 on `/documents/SAN-MAN-001`); query `"Peut-on déclencher un failover depuis MaintiDoc ?"` (refused out of scope).
   7. **Monitoring & Evaluation**: Log in as `admin`, inspect **📊 Monitoring & Audit** and review `eval/reports/eval_report.md` and `eval/reports/reranker_comparison.md`.
