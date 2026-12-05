# MaintiDoc — User, Moderator & Administrator Manual

Welcome to **MaintiDoc**, a commercial, configurable multimodal documentation and maintenance assistance platform.

---

## 1. Roles & Permissions Overview

| Role | Default Demo Account | Capabilities |
|---|---|---|
| **Technician (`technician`)** | `tech_san` / `TechSan!2026` (SAN)<br>`tech_energy` / `TechEnergy!2026` (UPS) | Ask questions in French, upload equipment photos, inspect authorised citations & figures, consult MCP equipment history, review & approve/reject ticket drafts. |
| **Moderator (`moderator`)** | `moderator` / `Moderator!2026` | Everything a Technician can do, PLUS: inject new PDF sources, sync connectors, inspect extracted chunks/tables/OCR, update ACLs/status (`active`/`disabled`/`archived`), delete sources, view system monitoring & audit logs. |
| **Administrator (`admin`)** | `admin` / `AdminMaintiDoc!2026` | Full platform control: everything a Moderator can do, PLUS: create/edit users, assign roles/groups/quotas, switch or roll back active corpus/index/prompt/reranker versions. |

> **Security notice:** Change all default passwords and `JWT_SECRET_KEY` / `MCP_SERVICE_TOKEN` in `.env` before production deployment.

---

## 2. Technician Guide (End-User Portal)

1. **Log in**: Open the UI (`http://localhost:8501`) and authenticate with your username and password.
2. **Ask a Question**:
   - Enter your technical question in French (e.g., *"Que signifie l'alarme AL-01 sur SAN-LAB-2000 ? Consulte l'historique et prépare un ticket."*).
   - Optionally select an **Equipment Family** (`SAN`, `UPS`) or enter an **Equipment ID** (`SAN-LAB-2000`).
   - Optionally upload a **photo** (`.png`, `.jpg`, `.jpeg`, up to 5 MB by default).
   - Click **Analyser & Répondre**.
3. **Read the Structured Answer**:
   - **Status badge**:
     - `answered`: Grounded answer with verified citations.
     - `needs_clarification`: Insufficient context (e.g., an orange LED photo without an alarm code or model); answer the clarification prompt.
     - `insufficient_evidence`: No authorised source supports an answer.
     - `refused_out_of_scope`: Request attempts prohibited equipment control (failover, zoning, LUN deletion, hot-swap).
   - **Separated sections**:
     - *Observations image*: Only what is directly visible on the uploaded photo.
     - *Établi par les sources*: Facts directly backed by cited manual passages.
     - *Hypothèses & Incertitudes*: Unconfirmed hypotheses and missing information (MaintiDoc never invents confidence percentages).
   - **Citations & Evidence**: Expand *"Voir les extraits et figures récupérés"* to view the exact extracted text/tables and signed figure previews.
4. **Approve or Reject a Ticket Draft**:
   - When MaintiDoc proposes a ticket draft, execution pauses (`interrupt()`) and displays the exact fields + SHA-256 hash.
   - Review or edit `Équipement`, `Titre`, `Description`, `Preuves`.
   - Click **✅ Approuver et créer le ticket** (issues a single-use content-bound approval token and creates the ticket via MCP) or **❌ Rejeter le brouillon**.

---

## 3. Moderator Guide (RAG Source Management)

Log in as `moderator` or `admin` and open the **📚 Sources RAG** tab:

1. **Inject a New PDF Source**:
   - Expand **➕ Injecter une nouvelle source PDF**.
   - Provide a unique `document_id` (e.g., `SAN-MAN-002`), `title`, `equipment_family`, comma-separated `allowed_groups` (e.g. `tech_san,lead_maintenance,admin`), `expected_revision`, and upload the PDF.
   - MaintiDoc automatically extracts text/tables/figures, runs local OCR on figures and scanned pages, scrubs PII, stores binaries in MinIO, stores metadata in PostgreSQL, and indexes dense+sparse+CLIP vectors in Qdrant.
   - If the PDF contains conflicting revision numbers, `Écart rév.` displays `⚠️`.
2. **Sync Configured Connectors**:
   - Click **🔄 Synchroniser connecteurs locaux** (or configure `config/sources.example.yaml` / `POST /api/v1/admin/sources/sync-connectors`) to batch-ingest manifests from `corpus/manifests/`.
3. **Update ACLs, Disable, Inspect, or Remove a Source**:
   - Select any document in the dropdown.
   - Edit `Groupes autorisés`, `Titre`, or `Statut` (`active`, `disabled`, `archived`) and click **💾 Mettre à jour métadonnées & ACL**. Disabling a source immediately excludes it from all Qdrant retrieval queries.
   - Expand **Inspecter les éléments extraits** to verify chunking, OCR text, table rows, and revision notes.
   - Click **🗑️ Supprimer définitivement** to cascade-delete vectors from Qdrant, files from MinIO, and rows from PostgreSQL.

---

## 4. Administrator Guide (Monitoring, Users & Rollback)

1. **System Monitoring & Audit (`📊 Monitoring & Audit` tab)**:
   - View live component health (`Qdrant`, `Stockage Objets`, `VLM`, `MCP Serveur`).
   - Track total runs, `p50` / `p95` latency (ms), verification pass rate, and active sources/tickets.
   - Monitor security counters (`Refus` access denials and `Inj` prompt-injection flags).
   - Inspect **Exécutions récentes** (budgets & active versions per trace) and **Journal d'audit** (metadata-only events).
2. **Users, RBAC & Quotas (`👥 Utilisateurs & Versions` tab)**:
   - Create users with assigned `role`, `groups`, and `daily_quota`, or update existing users via API `PATCH /api/v1/admin/users/{user_id}`.
3. **Version Management & Rollback**:
   - Update `active_corpus_version`, `active_index_version`, `active_prompt_version`, or `active_reranker_version` in the Admin panel (or `POST /api/v1/admin/monitoring/versions`) and click **Appliquer / Rollback versions**.

---

## 5. Commercial Deployment & Company Customization

Companies can deploy MaintiDoc for their own maintenance department with **zero core code changes**:

1. **Branding & Domain Config (`config/company.yaml`)**:
   - Set `company.name`, `company.department`, `branding.app_title`, `branding.primary_color`, `branding.accent_color`, and `safety_banner`.
   - Define your `equipment_families`, `access_groups`, and `out_of_scope_actions`.
2. **Swap Models & Backends (`.env`)**:
   - `VLM_BACKEND`: `ollama` (local) or `openai_compat` (vLLM / enterprise GPU server).
   - `TEXT_EMBEDDER_BACKEND`: `bge_m3` (`BAAI/bge-m3`).
   - `VISUAL_EMBEDDER_BACKEND`: `multilingual_clip`.
   - `OCR_BACKEND`: `rapidocr` or `tesseract`.
3. **Custom Frontend UI**:
   - Keep the FastAPI backend (`http://localhost:8000`) and replace Streamlit with your company's React/Next.js/mobile/Teams UI using the interactive OpenAPI spec at `http://localhost:8000/docs`.
   - Fetch branding & families dynamically from `GET /api/v1/config/public`.
