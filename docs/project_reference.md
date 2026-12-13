# MaintiDoc — Comprehensive Architecture, Models, Conventions & Component Reference

> **Purpose of this document:** Complete technical reference covering the MaintiDoc architecture, every AI/ML model (why it was chosen and how it operates), domain & UI conventions (such as `SAN`, `UPS`, IDs, ACL groups, and statuses), and an inventory of all project components.

---

## 1. What the Equipment Family Dropdown Means (`""` vs `SAN` vs `UPS`)

In the Technician Portal (**`Famille d'équipement (optionnel)`**) and Moderator upload form, the options come directly from [config/company.yaml](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/config/company.yaml#L16-L25):

| Dropdown Option | Internal Value | Meaning | Who Has Access by Default | Associated Demo Assets |
|---|---|---|---|---|
| ***(blank top row)*** / `Choose an option` | `""` (`None`) | **No family filter.** Searches across *all* equipment families that the signed-in user's ACL groups permit. | Any authenticated user (still bounded by Qdrant ACL filtering) | All authorized documents |
| **`SAN`** | `"SAN"` | **Storage Area Network** (`Baies de stockage SAN`): Fibre Channel storage arrays, controllers, FC switches, and disk enclosures. | `tech_san`, `lead_maintenance`, `admin` | Document `SAN-MAN-001`, asset `SAN-LAB-2000` |
| **`UPS`** | `"UPS"` | **Uninterruptible Power Supply** (`Onduleurs & Énergie`): backup power / electrical inverter systems (used as the secondary demo family to prove cross-department ACL isolation). | `tech_energy`, `lead_maintenance`, `admin` | Asset `UPS-LAB-5000` (and `SYN-UPS-*` eval docs) |

**How it works in retrieval:** Passing `SAN` or `UPS` adds an optional Qdrant metadata filter (`equipment_family == ...`) *on top of* mandatory ACL group filtering (`allowed_groups`). Leaving the dropdown blank lets the retriever search across all families your account can access. Companies customize or add new families (e.g., `HVAC`, `CNC`, `ROBOTICS`) by editing `equipment_families` in `config/company.yaml` — no Python code changes are required.

---

## 2. High-Level System Architecture

MaintiDoc is built as a **decoupled, commercial, API-first platform** using clean `Protocol` interfaces ([src/maintidoc/core/interfaces.py](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/src/maintidoc/core/interfaces.py)) wired by a central dependency container ([src/maintidoc/core/container.py](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/src/maintidoc/core/container.py)).

```mermaid
flowchart TB
    subgraph Frontends["1. Decoupled Presentation Layer"]
        UI["Streamlit Multi-Role Portal (:8501)\nsrc/maintidoc/ui/app.py"]
        CustomUI["Customer Custom Web/Mobile UI\nvia OpenAPI (:8000/docs)"]
    end

    subgraph APIGateway["2. FastAPI Backend Gateway (:8000)"]
        AuthN["AuthN / AuthZ\nArgon2id + HS256 JWT + RBAC + Quotas"]
        AskAPI["/api/v1/ask & /approvals/{trace_id}/decide"]
        AdminSrc["/api/v1/admin/sources\n(Inject / Update / Delete / Sync)"]
        AdminMon["/api/v1/admin/monitoring & /admin/users"]
        DocsAPI["/api/v1/documents/{id} (ACL-checked Signed URLs)"]
    end

    subgraph Core["3. Multimodal RAG, Verification & Agent Core"]
        Ingest["IngestionPipeline\nPyMuPDF + RapidOCR + Tables + Figures + PII Scrub"]
        Ret["MultimodalRetriever\nExact-ID + BGE-M3 Dense + Sparse + CLIP + RRF + Reranker"]
        Graph["LangGraph MaintiDocAgent\nBudgets + Checkpointer + interrupt()"]
        Verify["3-Level Verifier & InjectionGuard\nJSON Repair + Citation Check + Evidence Judge"]
    end

    subgraph ToolsAndLLM["4. Inference & Tool Execution"]
        Ollama["Ollama / OpenAI-compat VLM\n(qwen2.5vl:3b default)"]
        OCR["RapidOCR / Visual Fast Analyzer\n(OCR + LED color detection)"]
        MCP["MCP Maintenance Server (:8001)\nAuthZ + Single-Use Approval Token + Idempotency"]
    end

    subgraph Infra["5. Persistent Infrastructure (Docker Compose)"]
        PG[("PostgreSQL (:5432)\nUsers, Groups, Docs, Elements,\nTickets, Approvals, Audit, Runs")]
        Qdrant[("Qdrant (:6333)\ntext_elements (dense+sparse)\nvisual_elements (CLIP 512d)")]
        MinIO[("MinIO / Silo S3 (:9000)\nOriginal PDFs, Page PNGs, Figure PNGs")]
        MLflow[("MLflow (:5000)\nEval Metrics & Experiments")]
    end

    UI --> APIGateway
    CustomUI --> APIGateway
    APIGateway --> AuthN
    AskAPI --> Graph
    AdminSrc --> Ingest
    AdminMon --> PG
    DocsAPI --> MinIO

    Graph --> Ret
    Graph --> Verify
    Graph --> Ollama
    Graph --> OCR
    Graph --> MCP

    Ingest --> PG
    Ingest --> Qdrant
    Ingest --> MinIO
    Ret --> Qdrant
    MCP --> PG
    AuthN --> PG
```

### Runtime Services & Ports

| Service | Entrypoint | Port | Role |
|---|---|---|---|
| **Streamlit Portal** | `streamlit run src/maintidoc/ui/app.py --server.port 8501` | `8501` | Multi-role UI (Technician Q&A, Moderator Sources, Admin Monitoring/RBAC) |
| **FastAPI API** | `uvicorn maintidoc.api.app:app --port 8000` | `8000` | REST gateway, Swagger docs (`/docs`), auth, RAG agent, admin endpoints |
| **MCP Maintenance Server** | `uvicorn mcp_server.server:app --port 8001` | `8001` | Isolated tool service (`get_equipment_history`, `get_open_tickets`, `create_ticket`) |
| **PostgreSQL 16** | Docker `maintidoc-postgres` | `5432` | Relational source of truth (RBAC, doc/element metadata, tickets, approvals, audit, runs) |
| **Qdrant 1.13.4** | Docker `maintidoc-qdrant` | `6333` / `6334` | Hybrid vector database (`text_elements` & `visual_elements`) with pre-search ACL filters |
| **MinIO / pgsty Silo** | Docker `maintidoc-minio` | `9000` / `9001` | S3-compatible object storage for raw PDFs, page renders, and extracted figures |
| **MLflow 2.21** | Docker `maintidoc-mlflow` | `5000` | Evaluation experiment tracking and comparison artifacts |
| **Ollama** | Host service | `11434` | Local VLM inference runtime (`qwen2.5vl:3b`) |

*(Note: All Docker services bind to `127.0.0.1` and store persistent state in named Docker volumes `postgres_data`, `qdrant_data`, `minio_data`, and `mlflow_data`.)*

---

## 3. All AI / ML Models Used (Why & How)

MaintiDoc uses a **multi-stage specialized model stack** rather than relying on a single monolithic model, so every retrieval, vision, OCR, and verification step can run locally on CPU or scale up to GPU (`vLLM` / larger VLMs) via `.env`.

| Model / Engine | Adapter Class & File | Dimension / Format | Why We Use It | How It Is Used in MaintiDoc |
|---|---|---|---|---|
| **`BAAI/bge-m3`** | `BGEM3TextEmbedder` ([embedders.py](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/src/maintidoc/retrieval/embedders.py#L64-L108)) | `1024`-dim Cosine float vector | Strong multilingual (French + English) dense semantic retrieval for technical maintenance prose, tables, and OCR text. | Loaded lazily via `load_hf_model()` (local HF cache first, online fallback). Encodes text chunks during ingestion and user queries at search time into the `"dense"` named vector of Qdrant's `text_elements` collection. |
| **Deterministic Lexical Sparse Encoder (BLAKE2b TF)** | `compute_lexical_sparse_vector` ([embedders.py](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/src/maintidoc/retrieval/embedders.py#L28-L43)) | Sparse `2,000,000`-dim index map | Dense embeddings blur exact equipment/alarm codes (`AL-01` vs `AL-04`). Token-hashed sparse vectors guarantee exact lexical recall. | Tokenizes `[A-Za-z0-9À-ÿ]+(?:-[A-Za-z0-9À-ÿ]+)*`, applies `2.5x` weight boost to hyphenated codes containing digits (`al-01`, `fig-02`, `diag-fc-01`), L2-normalizes, and indexes into Qdrant's `"sparse"` vector. |
| **`sentence-transformers/clip-ViT-B-32-multilingual-v1`** (text) + **`sentence-transformers/clip-ViT-B-32`** (image) | `MultilingualCLIPVisualEmbedder` ([embedders.py](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/src/maintidoc/retrieval/embedders.py#L140-L199)) | `512`-dim shared image-text space | Enables cross-modal retrieval: French technician text queries *and* uploaded hardware photos can retrieve technical PDF diagrams inside `visual_elements`. | `clip-ViT-B-32` encodes extracted non-cover PDF figures at ingestion and uploaded photos at query time; `clip-ViT-B-32-multilingual-v1` maps French text queries into the same 512-d space. |
| **`RapidOCR` (`rapidocr-onnxruntime`)** | `RapidOCREngine` ([ocr.py](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/src/maintidoc/ingestion/ocr.py#L15-L39)) | Pure-Python ONNX | Lightweight, zero-system-dependency local OCR capable of reading panel labels and diagram annotations on CPU without needing Tesseract installed. | 1) **Ingestion**: extracts text from technical figures (`figure_ocr`) and scanned PDF pages.<br>2) **Query time (`VISUAL_ANALYSIS_MODE=ocr_fast`)**: paired with HSV/RGB pixel heuristics in `detect_lit_led_colors()` ([visual_fast.py](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/src/maintidoc/agent/visual_fast.py#L18-L82)) to extract `equipment_id`, `alarm_codes`, and lit LEDs (`orange`, `rouge`, `vert`) in <1s without invoking the VLM twice on CPU. |
| **`TesseractOCREngine`** / **`NoopOCREngine`** | [ocr.py](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/src/maintidoc/ingestion/ocr.py#L41-L66) | CLI / No-op | Swappable OCR backend when system Tesseract (`fra+eng`) is preferred, or instant no-op for unit tests. | Configured via `OCR_BACKEND=rapidocr | tesseract | noop`. |
| **`BAAI/bge-reranker-v2-m3`** *(optional / GPU or offline eval)* | `CrossEncoderReranker` ([reranker.py](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/src/maintidoc/retrieval/reranker.py#L20-L60)) | Cross-encoder pairwise logit | High-precision multilingual reranking over the top fused candidates (and supports fine-tuned checkpoints from `training/train_reranker.py`). | Re-scores `(query, chunk_text)` pairs after Reciprocal Rank Fusion (RRF). On CPU laptops, `.env` sets `RERANKER_BACKEND=passthrough` (`PassThroughReranker`) to avoid slow CPU cross-encoder latency while preserving RRF ranking. |
| **`qwen2.5vl:3b`** (via Ollama) | `OllamaVLMClient` ([vlm_client.py](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/src/maintidoc/llm/vlm_client.py#L31-L108)) | Multimodal Vision-Language Model | Runs locally on CPU/GPU via Ollama (`~2.8–3.2 GB` in RAM), reads French maintenance text and resized panel photos, and outputs JSON. | Selected when `VLM_BACKEND=ollama`. Called in `_node_generate` (and `_node_analyse_request` when `VISUAL_ANALYSIS_MODE=vlm`, plus Level-3 verifier when `USE_LLM_EVIDENCE_JUDGE=true`). Uses `format="json"`, `temperature=0`, `think=False`, `keep_alive="10m"`, resized image side (`VLM_IMAGE_MAX_SIDE`), and auto-retries with expanded `num_ctx` on context errors. |
| **`qwen/qwen3.8-27b`** (via **Groq API**) / OpenAI-compat / vLLM | `OpenAICompatVLMClient` ([vlm_client.py](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/src/maintidoc/llm/vlm_client.py#L110-L202)) | Cloud / vLLM Multimodal VLM (`https://api.groq.com/openai/v1`) | Ultra-fast LPU cloud inference on free-tier Groq models (or GPU vLLM servers) without overloading local CPU/RAM. Switchable via `.env` (`VLM_BACKEND=groq` vs `ollama`). | Selected via `VLM_BACKEND=groq` (`GROQ_API_KEY`, `GROQ_MODEL=qwen/qwen3.8-27b`) or `VLM_BACKEND=openai_compat`. Sends `response_format={"type": "json_object"}` and falls back to text-only if a text-only model is configured with an image. |
| **Offline Deterministic Test Models** | `HashTextEmbedder`, `HashVisualEmbedder`, `MockVLMClient` | Deterministic hash / rule-based | Allows full CI, `pytest`, `scripts/run_demo.py`, and 150-scenario eval suites to run in seconds with zero network or GPU dependencies. | Activated via `TEXT_EMBEDDER_BACKEND=hash`, `VISUAL_EMBEDDER_BACKEND=hash`, `VLM_BACKEND=mock`. |

---

## 4. Conventions Used Across the Project

### 4.1 Domain & Equipment Conventions (`config/company.yaml`)
- **White-label Domain Config**: Company name, UI colors (`#1B4F72` primary, `#D97706` accent), mandatory safety disclaimer banner, equipment families, access groups, and out-of-scope actions live in [config/company.yaml](file:///C:/Users/user/OneDrive/Documents/MaintiDoc/config/company.yaml).
- **Equipment IDs**: Regex-matched uppercase prefixes `(?:SAN|UPS)-[A-Z0-9\-]{2,}` (e.g., `SAN-LAB-2000`, `UPS-LAB-5000`).
- **Technical Reference IDs**: Hyphenated codes preserved during PII scrubbing and boosted 2.5x in sparse retrieval:
  - Alarms / Diagnostics / Disks: `AL-01`, `AL-04`, `ERR-*`, `DIAG-FC-01`, `DISC-02`, `ALARM-TAB-01`
  - Figures & Tickets: `FIG-02`, `FIG-03`, `INC-104`, `INC-117`, `INC-125`, `INC-130`, `INC-201`
- **Out-of-Scope Actions** (`out_of_scope_actions`): Modifying Fibre Channel zoning, deleting/modifying LUNs, triggering failover, hot-swap/RAID rebuild, or executing direct commands on hardware. Any action request matching these is deterministically refused (`status="refused_out_of_scope"`).

### 4.2 Document, Element & Revision Conventions (`src/maintidoc/core/models.py`)
- **Document IDs**: `<FAMILY>-MAN-NNN` for real manuals (e.g. `SAN-MAN-001`) and `SYN-<FAMILY>-NNN` for synthetic evaluation docs (e.g. `SYN-SAN-001`, `SYN-UPS-001`).
- **Source Status (`SourceStatus`)**: `active` (indexed & searchable), `disabled` (hidden from retrieval via Qdrant ACL update without deleting history), `archived`.
- **Revision Mismatch Detection**: Every manifest specifies `expected_revision` (e.g. `1.0`). The extractor scans the PDF for `detected_revision` (e.g. `1.1`). Discrepancies set `revision_mismatch=True` and record a `revision_note` surfaced to Moderators/Admins.
- **Element Types (`ElementType`)**:
  - `text`: Chunked narrative paragraphs/sections
  - `procedure`: Step-by-step maintenance procedures
  - `alarm_code`: Structured alarm descriptions
  - `table` & `table_row`: Full markdown table plus individual row records for pinpoint citation
  - `figure`, `figure_ocr`, `figure_caption`: Extracted non-cover diagrams (`FIG-xx`), their OCR text, and matched captions
  - `cover`: Cover/branding pages stored in SQL/MinIO for auditability but **excluded** from `visual_elements` vector search so cover logos don't pollute diagram retrieval.
- **Element ID Format**: Deterministic per-page IDs such as `p07_table_03`, `p07_table_03_row_02`, `p03_fig_01`, `p02_text_01`. Every citation returned by the assistant must match `(document_id, revision, page, element_id)` in the retrieved evidence.

### 4.3 Security, RBAC & Access Group Conventions
- **3 Roles (`UserRole`)**:
  - `technician`: Q&A, image upload, view signed document/figure links, approve/reject/edit own ticket drafts.
  - `moderator`: Everything in `technician` + `📚 Sources RAG` (inject/update/delete/sync/inspect sources) + `📊 Monitoring & Audit`.
  - `admin`: Everything in `moderator` + `👥 Utilisateurs & Versions` (create/manage users, toggle active status, update `versioning` rollback pointers).
- **ACL Intersection Rule (`rbac.py`)**: Access to a document or Qdrant vector requires `bool(set(user.groups) & set(resource.allowed_groups))` (except `admin` with group `"admin"`). Demo groups: `all`, `tech_san`, `tech_energy`, `lead_maintenance`, `admin`.
- **Seeded Demo Accounts**:
  - `tech_san` / `TechSan!2026` (`technician`, groups `["all", "tech_san"]`)
  - `tech_energy` / `TechEnergy!2026` (`technician`, groups `["all", "tech_energy"]`)
  - `moderator` / `Moderator!2026` (`moderator`, groups `["all", "tech_san", "tech_energy", "lead_maintenance"]`)
  - `admin` / `AdminMaintiDoc!2026` (`admin`, groups `["all", "tech_san", "tech_energy", "lead_maintenance", "admin"]`)
- **Audit Logging Privacy**: `LOG_RAW_CONTENT=false` ensures `audit_events` stores metadata (IDs, outcomes, signals, latencies), never raw user prompts or PII.

### 4.4 Response Statuses & Human-in-the-Loop Ticket Conventions
- **`AssistantResponse.status`**:
  - `answered`: Grounded response with verified citations (`observations_from_image`, `established_by_sources`, `hypotheses`, `citations`, optional `proposed_action`).
  - `needs_clarification`: Triggered when photo/question lacks identifiable equipment/alarm code (e.g., orange LED only without visible code or equipment ID).
  - `insufficient_evidence`: Triggered when no authorized documents match (e.g., ACL denial / `tech_energy` querying `SAN`) or budget/verification rejects unsupported claims.
  - `refused_out_of_scope`: Triggered for prohibited hardware-control actions.
- **Human-in-the-Loop Ticket Approval**:
  1. Agent proposes `proposed_action` (`draft_ticket`) -> persists `TicketDraftRow` -> pauses via LangGraph `interrupt()`.
  2. User reviews/edits draft in UI and clicks **Approuver et créer le ticket**.
  3. API issues a single-use, TTL-bound (`600s`), SHA-256 `content_sha256`-bound `approval_token` tied to `(draft_id, user_id, equipment_id, title, description, evidence)`.
  4. Agent resumes -> calls MCP `create_ticket` with `approval_token` + `idempotency_key`. Any post-approval tampering invalidates the hash and sets `requires_reapproval=True`.

### 4.5 Versioned Prompt & Config Conventions
- **Prompts (`prompts/*_v1.yaml`)**: Externalized YAML files loaded by `PromptRegistry` according to `company.yaml -> versioning.active_prompt_version`:
  - `answer_v1.yaml`: Grounded answer + strict JSON blueprint + citation rules
  - `visual_analysis_v1.yaml`: Panel/LED extraction prompt when `VISUAL_ANALYSIS_MODE=vlm`
  - `evidence_check_v1.yaml`: Level-3 semantic claim-support judge prompt
  - `ticket_draft_v1.yaml`: Structured maintenance ticket drafting guidelines
- **Network Binding on Windows**: All local `.env` / `.env.example` service URLs use `127.0.0.1` instead of `localhost` to avoid Windows IPv6 (`::1`) Docker Desktop resolution stalls (`~130s` -> `0.14s`).

---

## 5. Complete Component Inventory

### 5.1 Core Configuration & Abstractions
- `src/maintidoc/config.py`: `Settings` (`pydantic-settings`), `CompanyConfig`, `BrandingConfig`, `EquipmentFamilyConfig`, `VersioningConfig`; propagates `HF_HUB_OFFLINE` / `TRANSFORMERS_OFFLINE` when configured.
- `src/maintidoc/logging.py`: Structured JSON logging (`configure_logging`, `get_logger`).
- `src/maintidoc/core/interfaces.py`: Python `Protocol` contracts (`TextEmbedder`, `VisualEmbedder`, `VectorStore`, `Reranker`, `OCREngine`, `ObjectStore`, `VLMClient`).
- `src/maintidoc/core/models.py`: Domain Pydantic v2 models (`ElementType`, `UserRole`, `SourceStatus`, `UserPrincipal`, `DocumentManifest`, `ElementRecord`, `RetrievalHit`, `Citation`, `ProposedAction`, `AssistantResponse`, `VerificationResult`, `IngestionResult`).
- `src/maintidoc/core/exceptions.py`: Typed domain exceptions (`AccessDeniedError`, `QuotaExceededError`, `ApprovalInvalidError`, etc.).
- `src/maintidoc/core/container.py`: `AppContainer` and factories (`build_container`, `build_ingestion_pipeline`, `build_object_store`, `build_ocr_engine`, `build_text_embedder`, `build_visual_embedder`, `build_reranker`, `build_vector_store`).

### 5.2 Persistence & Object Storage
- `src/maintidoc/db/session.py`: `DatabaseManager` & SQLAlchemy engine/session factory supporting PostgreSQL (`psycopg`) and SQLite (tests).
- `src/maintidoc/db/models.py`: ORM schema — `UserRow`, `GroupRow`, `UserGroupRow`, `DocumentRow`, `ElementRow`, `AuditEventRow`, `TicketDraftRow`, `ApprovalRow`, `TicketRow`, `IdempotencyKeyRow`, `RunRow`, `SystemConfigRow`.
- `src/maintidoc/storage/object_store.py`: `MinioObjectStore` (presigned S3 URLs) and `LocalObjectStore` (HMAC-SHA256 signed local asset URLs).

### 5.3 Multimodal Ingestion Pipeline (`src/maintidoc/ingestion/`)
- `pipeline.py`: `IngestionPipeline` orchestrating atomic PDF extraction, PII scrubbing, SQL persistence, MinIO upload, and Qdrant replacement/upserting.
- `pdf_extract.py`: PyMuPDF (`fitz`) page rendering, text block extraction, entity extraction, and PDF revision detection.
- `tables.py`: Table detection & extraction creating both full `TABLE` elements and granular `TABLE_ROW` elements.
- `figures.py`: Embedded raster/diagram extraction (`FIG-xx`), cover-page classification (`COVER` vs technical diagram), and diagram OCR dispatch.
- `captioning.py`: Regex matching of French/English figure captions (`FIG-02`, etc.) linking captions to figures.
- `visual_check.py`: Post-extraction visual quality/cover filtering helpers.
- `chunking.py`: Layout-aware text chunking into `TEXT`, `PROCEDURE`, and `ALARM_CODE` elements.
- `ocr.py`: `RapidOCREngine`, `TesseractOCREngine`, `NoopOCREngine`.
- `connectors.py`: YAML manifest discovery (`discover_manifests`, `load_manifest_file`) for folder/connector sync.
- `cli.py`: `python -m maintidoc.ingestion.cli` batch/single-manifest CLI entrypoint.

### 5.4 Hybrid Multimodal Retrieval (`src/maintidoc/retrieval/`)
- `service.py`: `MultimodalRetriever` returning `RetrievalBundle` (hits, top attached figure/page objects for VLM/UI, branch counts, modes used).
- `qdrant_store.py`: `QdrantVectorStore` implementing ACL-filtered queries (`Filter` on `active == True`, `allowed_groups`, optional `equipment_family`) across `text_elements` (named `"dense"` + `"sparse"` vectors) and `visual_elements`.
- `embedders.py`: `load_hf_model`, `BGEM3TextEmbedder`, `compute_lexical_sparse_vector`, `MultilingualCLIPVisualEmbedder`, `HashTextEmbedder`, `HashVisualEmbedder`.
- `exact_match.py`: `exact_id_lookup` extracting technical identifiers (`AL-01`, `FIG-02`, `DIAG-FC-01`, `INC-104`) for exact keyword match in Qdrant.
- `rrf.py`: `rrf_fuse` Reciprocal Rank Fusion merging exact-ID, dense, sparse, and visual branches at element level.
- `reranker.py`: `CrossEncoderReranker` and `PassThroughReranker`.

### 5.5 LLM / VLM, Verification & Security
- `src/maintidoc/llm/vlm_client.py`: `OllamaVLMClient`, `OpenAICompatVLMClient`, `MockVLMClient`, and `_cap_image_bytes`.
- `src/maintidoc/llm/prompts_loader.py`: `PromptRegistry` loading versioned YAML templates from `prompts/`.
- `src/maintidoc/llm/structured_output.py`: `parse_assistant_response` and `generate_with_repair` (Pydantic v2 validation, 1 JSON repair attempt, safe `insufficient_evidence` fallback).
- `src/maintidoc/verification/injection_guard.py`: `scan_for_injections`, `sanitize_untrusted_text`, and `wrap_untrusted_evidence` (`<<<UNTRUSTED_EVIDENCE_DATA ...>>>`).
- `src/maintidoc/verification/citations.py`: Level-1 & Level-2 checks (`verify_citations_and_policy`) rejecting fabricated citations, checking page/revision consistency, enforcing clarification on ambiguous LED-only photos, and catching out-of-scope actions.
- `src/maintidoc/verification/evidence_support.py`: Level-3 verification (`verify_evidence_support`) checking semantic support & `citation_support_ratio` via `evidence_check_v1` or lexical overlap.
- `src/maintidoc/security/auth.py`: Argon2 password hashing, JWT creation/decoding, demo user/group seeding.
- `src/maintidoc/security/rbac.py`: `require_roles`, `can_access_groups`, `assert_document_access`.
- `src/maintidoc/security/quotas.py`: `QuotaManager` enforcing per-minute rate limits (`RATE_LIMIT_PER_MINUTE`) and daily per-user quotas (`DAILY_USER_QUOTA`).
- `src/maintidoc/security/pii.py`: `scrub_pii` redacting emails, phones, NIR, and IBANs while keeping technical IDs intact.
- `src/maintidoc/security/audit.py`: `AuditLogger` persisting non-PII security/workflow events to `audit_events`.

### 5.6 Agent Orchestration & MCP Tool Microservice
- `src/maintidoc/agent/state.py`: `AgentState` and `BudgetDict` TypedDicts.
- `src/maintidoc/agent/budgets.py`: Budget counters (`BUDGET_MAX_MCP_CALLS=3`, `BUDGET_MAX_LLM_CALLS=6`, `BUDGET_MAX_AUTO_SECONDS`).
- `src/maintidoc/agent/visual_fast.py`: `analyse_image_fast` & `detect_lit_led_colors` for fast CPU photo analysis (`VISUAL_ANALYSIS_MODE=ocr_fast`).
- `src/maintidoc/agent/graph.py`: `MaintiDocAgent` compiling the LangGraph workflow (`check_access` -> `analyse_request` -> `retrieve` -> `maybe_call_mcp` -> `generate` -> `verify` -> conditional `draft_ticket` `interrupt()` -> `create_ticket` -> `finalize`), recording `RunRow` metrics.
- `src/maintidoc/mcp_client/client.py`: `MaintiDocMCPClient` supporting both `http` and `inprocess` transports, `X-MCP-Service-Token` auth, and injection sanitization of MCP records.
- `mcp_server/server.py`: `MaintenanceMCPService`, official `MCPServer` SDK bindings, and FastAPI HTTP bridge (`create_mcp_http_app` with eager startup initialization).
- `mcp_server/authz.py`: Equipment-to-group authorization enforcement inside MCP.
- `mcp_server/approvals.py`: `compute_ticket_content_hash`, `issue_approval_token`, `validate_and_consume_approval_token`.
- `mcp_server/seed_data.py`: Fictional maintenance history seed (`INC-104`, `INC-117`, `INC-125`, `INC-130`, `INC-201`).

### 5.7 FastAPI Gateway, Streamlit Portal, MLOps & Benchmarking
- `src/maintidoc/api/app.py`, `deps.py`, `schemas.py`: FastAPI app factory, CORS, threadpool execution for CPU-heavy routes, Bearer auth dependency injection.
- `src/maintidoc/api/routers/`:
  - `health.py`: `/api/v1/health`, `/api/v1/config/public`
  - `auth.py`: `/api/v1/auth/login`, `/api/v1/auth/me`
  - `ask.py`: `/api/v1/ask`, `/api/v1/approvals/{trace_id}/decide`
  - `documents.py`: `/api/v1/documents/{doc_id}`, signed asset URLs, `/api/v1/history/{equipment_id}`
  - `admin_sources.py`: `/api/v1/admin/sources` CRUD, PDF upload `/inject` + non-blocking `/inject-async` & `/jobs/{job_id}`, `/sync-connectors`, element inspection
  - `admin_monitoring.py`: `/api/v1/admin/monitoring/overview`, `/runs`, `/audit`, `/versions`
  - `admin_users.py`: `/api/v1/admin/users` RBAC management
- `src/maintidoc/ui/`: `app.py` (role-aware portal), `api_client.py` (REST client with `300s` `/ask` timeout), `theme.py` (dynamic company branding CSS).
- `src/maintidoc/mlops/mlflow_tracking.py`: Safe MLflow parameter/metric/artifact logger.
- `corpus/generate_synthetic.py`: Generates 36 synthetic SAN/UPS manuals + manifests (`SYN-SAN-001..018`, `SYN-UPS-001..018`).
- `eval/`: `build_dataset.py`, `metrics.py` (`Recall@K`, `nDCG@K`, `MRR@K`), `run_eval.py` (150-scenario offline multimodal vs text-only evaluation producing `eval/reports/eval_report.{html,md}` & `eval_summary.json`).
- `training/`: `build_pairs.py` (1,040 training/test triples), `train_reranker.py`, `compare.py` (3-way comparison: No Reranker vs Base Cross-Encoder vs Fine-Tuned Reranker).
- `scripts/run_demo.py`: Self-contained offline 6-scenario verification script.
- `tests/`: Automated `unit`, `integration`, and `security` test suites (`pytest`).

---

## 6. Key Runtime Modes (Groq Cloud vs Local Ollama CPU vs Production GPU vs CI)

| Setting (`.env`) | Groq Cloud API (Fast Free-Tier) | Local Ollama CPU Laptop | Production GPU (vLLM) | Offline Unit / CI Tests |
|---|---|---|---|---|
| `VLM_BACKEND` / Model | `groq` / `qwen/qwen3.8-27b` (`GROQ_MODEL`) | `ollama` / `qwen2.5vl:3b` (`VLM_MODEL`) | `openai_compat` / `Qwen2.5-VL-7B+` | `mock` |
| `VISUAL_ANALYSIS_MODE` | `ocr_fast` (or `vlm`) | `ocr_fast` (1 VLM call per photo) | `vlm` | `vlm` |
| `VLM_IMAGE_MAX_SIDE` | `512` | `384` | `512`–`1024` | `512` |
| `USE_LLM_EVIDENCE_JUDGE` | `false` (or `true`) | `false` (lexical L3 check) | `true` | `true` (with `MockVLMClient`) |
| `RERANKER_BACKEND` | `passthrough` (CPU embedders) | `passthrough` | `cross_encoder` (`BAAI/bge-reranker-v2-m3`) | `passthrough` |
| `TEXT_EMBEDDER_BACKEND` / `VISUAL_EMBEDDER_BACKEND` | `bge_m3` / `multilingual_clip` | `bge_m3` / `multilingual_clip` | `bge_m3` / `multilingual_clip` | `hash` / `hash` |
| `HF_HUB_OFFLINE` | `1` (skip Hub checks) | `1` (skip Hub checks) | `0` (or `1` once cached) | `1` |
| `VLM_TIMEOUT_SECONDS` / `BUDGET_MAX_AUTO_SECONDS` | `300` / `300` | `300` / `300` | `60`–`120` | `60` |
