# MaintiDoc — Multimodal Agentic Maintenance Assistant

**MaintiDoc** is a modular, commercial-ready multimodal RAG and agentic assistant for industrial maintenance departments. Technicians query manuals, diagrams, and maintenance history in French (with optional photos), receive verifiable citations, and approve ticket drafts before creation via MCP. Moderators and Administrators manage RAG sources, ACLs, monitoring, audit trails, and version rollbacks.

> **Disclaimer:** Documentation aid only. MaintiDoc never controls physical equipment, never guarantees a diagnosis, and never replaces qualified personnel or safety procedures. All demo manuals, users, and incidents (`SAN-LAB-2000`, `UPS-LAB-5000`) are fictional/synthetic.

---

## Key Features

- **Modular Protocol-Based Core**: Clean interfaces (`VectorStore`, `TextEmbedder`, `VisualEmbedder`, `Reranker`, `OCREngine`, `ObjectStore`, `VLMClient`) wired via `src/maintidoc/core/container.py`.
- **Multimodal Ingestion & Source Lifecycle**: PyMuPDF text/table/figure extraction, cover vs. diagram classification, `FIG-xx` caption regex, RapidOCR on diagrams & scanned pages, row-level table indexing, revision mismatch detection, PII scrubbing, and atomic create/update/delete across PostgreSQL, MinIO, and Qdrant.
- **Hybrid ACL-Filtered Retrieval**: Exact technical-ID lookup (`AL-01`, `FIG-02`, `DIAG-FC-01`), BGE-M3 dense + lexical sparse search, multilingual CLIP visual search, element-level RRF, and cross-encoder reranking—all pre-filtered by user groups inside Qdrant.
- **3-Level Verification & Injection Defense**: JSON schema validation with single repair retry, citation existence & page/revision checks, `evidence_check_v1` semantic support verification, untrusted-data framing, and imperative injection neutralization across PDF text, OCR, and MCP payloads.
- **LangGraph Agent + MCP + Human-in-the-Loop**: Enforces budgets (`<=3` MCP calls, `<=6` LLM calls, `<=60s`), pauses via `interrupt()` before `create_ticket`, and validates single-use SHA-256 content-bound approval tokens + idempotency keys in `mcp_server/`.
- **Commercial Multi-Role Platform**: White-label `config/company.yaml`, decoupled FastAPI OpenAPI backend (`/api/v1/*`), and role-aware Streamlit portal (Technician Q&A, Moderator RAG Source Manager, Admin Monitoring/RBAC/Version Rollback).

---

## Quick Start

### 1. Environment Setup
```bash
cp .env.example .env
# Using uv (recommended)
uv venv --system-site-packages .venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"
```

### 2. Start Backing Infrastructure (Docker Compose)
```bash
docker compose up -d postgres qdrant minio minio-init mlflow
```

### 3. Ingest Demo Corpus & Run One-Command Demo
```bash
python -m maintidoc.ingestion.cli --manifest corpus/manifests/SAN-MAN-001.yaml
python scripts/run_demo.py
```

### 4. Run API & Multi-Role Dashboard
```bash
uvicorn mcp_server.server:app --port 8001
uvicorn maintidoc.api.app:app --port 8000
streamlit run src/maintidoc/ui/app.py --server.port 8501
```

### 5. Run Tests, Synthetic Generator, Evaluation & Reranker Comparison
```bash
pytest tests/unit tests/integration tests/security -v
ruff check src mcp_server eval training tests
mypy src mcp_server
python -m corpus.generate_synthetic
python -m eval.run_eval
python -m training.compare
```

---

## Documentation Index

- [Architecture & Rollback Guide](docs/architecture.md)
- [Data Flows](docs/data_flow.md)
- [User, Moderator & Admin Flowcharts](docs/user_and_admin_flowcharts.md)
- [Risk Analysis & Security Controls](docs/risk_analysis.md)
- [Limits Sheet (Fiche de Limites)](docs/limits_sheet.md)
- [User, Moderator & Administrator Manual](docs/admin_and_user_manual.md)
- [Live Demo Script](docs/demo_script.md)
