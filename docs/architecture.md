# MaintiDoc — System Architecture

## 1. Design Philosophy: Modular, Commercial, API-First

MaintiDoc is structured around **clean Python `Protocol` interfaces** (`src/maintidoc/core/interfaces.py`) and a **configuration-driven dependency container** (`src/maintidoc/core/container.py`). Every core capability can be swapped or extended without rewriting orchestration or API code:

| Component | Interface (`Protocol`) | Default Backend | Swappable Alternatives |
|---|---|---|---|
| **Vector Store** | `VectorStore` | `QdrantVectorStore` (Qdrant server or `:memory:`) | PGVector adapter |
| **Text Embedder** | `TextEmbedder` | `BGEM3TextEmbedder` (`BAAI/bge-m3` dense + lexical sparse) | `HashTextEmbedder` (offline CI) |
| **Visual Embedder** | `VisualEmbedder` | `MultilingualCLIPVisualEmbedder` (`clip-ViT-B-32-multilingual-v1`) | `HashVisualEmbedder`, SigLIP / Jina-CLIP |
| **Reranker** | `Reranker` | `CrossEncoderReranker` (`BAAI/bge-reranker-v2-m3` or fine-tuned) | `PassThroughReranker` |
| **OCR Engine** | `OCREngine` | `RapidOCREngine` (`rapidocr-onnxruntime`) | `TesseractOCREngine`, `NoopOCREngine` |
| **Object Store** | `ObjectStore` | `MinioObjectStore` (presigned URLs) | `LocalObjectStore` (HMAC signed URLs) |
| **VLM Client** | `VLMClient` | `OllamaVLMClient` (`qwen2.5vl:3b` / `qwen3.8:27b`) | `OpenAICompatVLMClient` (vLLM), `MockVLMClient` |

## 2. High-Level Topology

```mermaid
flowchart TB
    subgraph Frontends["Decoupled UIs (White-Label / Custom)"]
        UI["Streamlit Reference Portal (Technician / Moderator / Admin)"]
        Custom["Company Custom UI via OpenAPI (/docs)"]
    end

    subgraph API["FastAPI Gateway (/api/v1)"]
        Auth["JWT AuthN + Argon2 + RBAC + Quotas"]
        Ask["/ask & /approvals/{trace_id}/decide"]
        AdminSrc["/admin/sources (Inject / Update / Remove / Sync)"]
        AdminMon["/admin/monitoring & /admin/users"]
        Docs["/documents/{id} (ACL-checked Signed URLs)"]
    end

    subgraph Engine["Agent & Multimodal RAG Core"]
        Graph["LangGraph StateGraph (Budgets + Postgres/Memory Checkpointer + interrupt())"]
        Ret["MultimodalRetriever (Exact-ID + Dense + Sparse + CLIP + RRF + Reranker)"]
        Verify["3-Level Verifier + InjectionGuard"]
        Ingest["IngestionPipeline (PyMuPDF + OCR + Tables + Figures + PII Scrub)"]
    end

    subgraph Storage["Persistence & Services"]
        PG[("PostgreSQL (Users, Groups, Docs, Elements, Audit, Approvals, Tickets, Runs)")]
        Qdrant[("Qdrant (text_elements, visual_elements)")]
        MinIO[("MinIO (PDFs, Page PNGs, Figure PNGs)")]
        MCP["MCP Maintenance Server (mcp_server/server.py)"]
        MLflow["MLflow Tracking"]
    end

    Frontends --> API
    Ask --> Graph
    AdminSrc --> Ingest
    AdminMon --> PG
    Docs --> MinIO
    Graph --> Ret
    Graph --> Verify
    Graph --> MCP
    Ingest --> PG
    Ingest --> Qdrant
    Ingest --> MinIO
    Ret --> Qdrant
    Auth --> PG
```

## 3. Data Model Summary

- **PostgreSQL (`src/maintidoc/db/models.py`)**:
  - Auth & RBAC: `users`, `groups`, `user_groups`.
  - Knowledge Registry: `documents` (revision, mismatch flag, SHA-256, equipment family, ACL groups, status `active|disabled|archived`) and `elements` (every text chunk, table, row, figure, OCR text, caption, cover).
  - Governance & Workflows: `audit_events` (metadata-only), `ticket_drafts`, `approvals` (user-bound + SHA-256 content-bound, single-use, TTL), `tickets`, `idempotency_keys`, `runs` (latency, budget counts, model/prompt/reranker/index versions).
- **Qdrant (`src/maintidoc/retrieval/qdrant_store.py`)**:
  - `text_elements`: named `"dense"` + `"sparse"` vectors, payload indexed on `allowed_groups`, `document_id`, `equipment_family`, `exact_ids`, `active`.
  - `visual_elements`: CLIP vectors for non-cover technical figures, with the same ACL payload indexes.

## 4. Rollback Procedure

1. Identify regression in `/api/v1/admin/monitoring/runs` or MLflow UI (`http://localhost:5000`).
2. Use the Admin UI (**Utilisateurs & Versions**) or `POST /api/v1/admin/monitoring/versions` to switch `active_corpus_version`, `active_index_version`, `active_prompt_version`, or `active_reranker_version` back to the prior known-good tag.
3. For prompt rollback, `git checkout <tag> -- prompts/` and reload; for index rollback, re-run ingestion from the tagged manifest/corpus snapshot or switch `QDRANT_TEXT_COLLECTION` / `QDRANT_VISUAL_COLLECTION` in `.env` and restart `api`.
