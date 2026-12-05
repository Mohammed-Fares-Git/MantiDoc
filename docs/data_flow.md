# MaintiDoc — Data Flows

## 1. Ingestion & Source Lifecycle Flow

```mermaid
flowchart LR
    PDF["PDF + Manifest / Upload"] --> Extract["PyMuPDF Text + Page PNGs"]
    Extract --> ScanCheck{"Text < 40 chars?"}
    ScanCheck -- Yes --> PageOCR["RapidOCR on Page PNG"]
    ScanCheck -- No --> PII["PII Scrubber"]
    PageOCR --> PII
    Extract --> Tables["Table Detector -> Table + Row JSON + Alarm/Incident Tags"]
    Extract --> Figures["Figure Extractor -> Cover vs FIG-xx Classifier"]
    Figures -- "Technical Figure" --> FigOCR["RapidOCR + Caption Synthesis"]
    Figures -- "Cover Photo" --> Exclude["Classified COVER (Excluded from Index)"]
    PII --> Store["Store PDF/PNGs in MinIO + Metadata in PostgreSQL + Vectors in Qdrant"]
    Tables --> Store
    FigOCR --> Store
```

## 2. Agentic Q&A and Human-Approved Ticket Flow

```mermaid
flowchart TD
    Req["Technician Question + Optional Photo"] --> Access["check_access (JWT, Active, Groups, Quotas)"]
    Access --> Analyse["analyse_request (IDs + Optional Visual Analysis)"]
    Analyse --> Retrieve["MultimodalRetriever (Pre-retrieval ACL Filter + Exact-ID + Dense + Sparse + CLIP + RRF + Reranker)"]
    Retrieve --> Guard["InjectionGuard (Scan & Wrap as UNTRUSTED_EVIDENCE_DATA)"]
    Guard --> MCP{"History/Ticket needed & Budget OK?"}
    MCP -- Yes --> CallMCP["MCP get_equipment_history / get_open_tickets"]
    MCP -- No --> Gen["VLMClient generate_with_repair (answer_v1)"]
    CallMCP --> Gen
    Gen --> Verify["3-Level Verifier (Existence, Consistency/Policy, Evidence Support)"]
    Verify --> Route{"Ticket Draft Proposed & Answered?"}
    Route -- No --> Respond["Return Sourced Answer / Clarification / Refusal"]
    Route -- Yes --> Interrupt["draft_ticket -> LangGraph interrupt()"]
    Interrupt --> Human{"Human Approves Exact Content?"}
    Human -- "Rejected or Edited without Re-approval" --> Respond
    Human -- "Approved (SHA-256 Token + Idempotency Key)" --> Create["MCP create_ticket -> Respond"]
```
