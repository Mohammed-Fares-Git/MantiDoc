# MaintiDoc — User, Moderator & Administrator Flowcharts

This document illustrates how MaintiDoc works from three operational perspectives:
1. **End User (Technician)** — asking questions, uploading photos, verifying citations, and approving ticket drafts.
2. **Moderator** — managing RAG knowledge sources (inject, inspect, update ACLs/status, remove) and reviewing audit/monitoring telemetry.
3. **Administrator** — full system monitoring, RBAC user/group/quota management, and version switching/rollback.

---

## 1. End-User (Technician) Perspective

```mermaid
flowchart TD
    U_Start(["Technician opens UI or Custom Client"]) --> U_Login["POST /api/v1/auth/login (JWT + User Groups)"]
    U_Login --> U_Ask["Submit Question + Optional Photo + Family/Equipment ID"]
    U_Ask --> API_Ask["POST /api/v1/ask"]

    API_Ask --> N_Access["1. check_access (Active, Groups, Rate Limit, Daily Quota)"]
    N_Access -- "Denied / Quota Exceeded" --> Out_Abstain["Status: insufficient_evidence (Logged to audit_events)"]

    N_Access -- "Allowed" --> N_Analyse["2. analyse_request (Extract IDs + Optional visual_analysis_v1)"]
    N_Analyse --> N_Retrieve["3. retrieve (Pre-filtered by allowed_groups & active=True in Qdrant)"]
    N_Retrieve --> R_Branches["Exact-ID + BGE-M3 Dense + Sparse + Multilingual CLIP -> Element RRF -> Reranker"]
    R_Branches --> Guard["InjectionGuard: Sanitize & Wrap as UNTRUSTED_EVIDENCE_DATA"]

    Guard --> N_MCP{"4. History / Tickets needed & MCP Budget <= 3?"}
    N_MCP -- Yes --> Call_MCP["MCP get_equipment_history / get_open_tickets (ACL Checked)"]
    N_MCP -- No --> N_Gen["5. generate (VLMClient answer_v1 + Single Repair Retry)"]
    Call_MCP --> N_Gen

    N_Gen --> N_Verify["6. verify (L1 Existence, L2 Page/Policy, L3 evidence_check_v1)"]
    N_Verify --> Branch{"Outcome Status?"}

    Branch -- "Out-of-scope action (failover, zoning, LUN)" --> Out_Refuse["Status: refused_out_of_scope (No Ticket Proposed)"]
    Branch -- "Orange LED alone / unreadable photo" --> Out_Clarify["Status: needs_clarification (Ask for Alarm Code & Model)"]
    Branch -- "No authorised / supporting evidence" --> Out_NoEv["Status: insufficient_evidence"]
    Branch -- "Grounded answer, no ticket needed" --> Out_Ans["Display Answer + Verified Citations + Signed Previews"]

    Branch -- "Grounded answer + draft_ticket proposed" --> Interrupt["7. draft_ticket -> LangGraph interrupt() Saves Pending Draft"]
    Interrupt --> UI_Review["Technician Reviews Exact Draft Fields & SHA-256 Hash"]

    UI_Review --> Decision{"POST /api/v1/approvals/{trace_id}/decide"}
    Decision -- "Rejected" --> End_Rej["Ticket Not Created (Draft Marked Rejected)"]
    Decision -- "Approved" --> IssueTok["Issue Single-Use Content-Bound SHA-256 Token"]
    IssueTok --> MCP_Create["8. MCP create_ticket (Validates User + SHA-256 + Idempotency Key)"]
    MCP_Create -- "Token Invalid / Content Mismatch" --> End_Err["Rejected: Re-approval Required"]
    MCP_Create -- "Valid" --> End_OK["Ticket Created in DB + Audit Logged"]
```

---

## 2. Moderator Perspective (RAG Source & Content Lifecycle)

```mermaid
flowchart TD
    M_Start(["Moderator Logs In (role: moderator or admin)"]) --> M_Tab["Open RAG Sources Dashboard (/api/v1/admin/sources)"]

    M_Tab --> M_Action{"Choose Source Operation"}

    M_Action -- "Inject New PDF" --> Inj_Form["Upload PDF + document_id, title, family, revision, allowed_groups"]
    Inj_Form --> Inj_API["POST /api/v1/admin/sources/inject"]
    Inj_API --> Pipe_Ext["PyMuPDF Text/Tables/Figures + Cover Filter + RapidOCR"]
    Pipe_Ext --> Pipe_Rev["Check Revision Mismatch & Scrub PII"]
    Pipe_Rev --> Pipe_Store["Atomic Save: MinIO (PDF/PNG) + PostgreSQL (Metadata) + Qdrant (Dense/Sparse/CLIP)"]
    Pipe_Store --> M_Done["Source Active & Searchable Immediately"]

    M_Action -- "Sync Connectors" --> Sync_API["POST /api/v1/admin/sources/sync-connectors"]
    Sync_API --> Pipe_Store

    M_Action -- "Inspect Extracted Content" --> Insp_API["GET /api/v1/admin/sources/{id}/elements"]
    Insp_API --> Insp_View["Review Chunks, Table Rows, FIG-xx OCR Text & Revision Notes"]

    M_Action -- "Update ACLs / Disable / Archive" --> Upd_Form["Edit allowed_groups, title, or status (active | disabled | archived)"]
    Upd_Form --> Upd_API["PATCH /api/v1/admin/sources/{id}"]
    Upd_API --> Upd_Sync["Update PostgreSQL + Qdrant Payloads (Disabled = Excluded from Search)"]

    M_Action -- "Remove Source Permanently" --> Del_API["DELETE /api/v1/admin/sources/{id}"]
    Del_API --> Del_Cascade["Cascade Delete: Qdrant Vectors + MinIO Objects + PostgreSQL Rows"]

    M_Tab --> Mon_Tab["View Monitoring & Audit (/api/v1/admin/monitoring/overview, /runs, /audit)"]
    Mon_Tab --> Mon_View["Check Service Health, Latency, Runs & Security Injection/Denial Flags"]
```

---

## 3. Administrator Perspective (Governance, RBAC & Version Rollback)

```mermaid
flowchart TD
    A_Start(["Administrator Logs In (role: admin)"]) --> A_Dash{"Select Admin Area"}

    A_Dash -- "System & Security Monitoring" --> A_Mon["GET /api/v1/admin/monitoring/overview"]
    A_Mon --> A_Health["Inspect Component Health (PostgreSQL, Qdrant, MinIO, VLM, MCP)"]
    A_Mon --> A_Perf["Review p50/p95 Latency, Budget Usage & Verification Pass Rate"]
    A_Mon --> A_Sec["Audit Access Denials (403) & Prompt Injection Flags (/audit)"]

    A_Dash -- "Users, Roles & Quotas" --> A_Users["GET /api/v1/admin/users"]
    A_Users --> U_Create["POST /api/v1/admin/users (Create technician / moderator / admin)"]
    A_Users --> U_Patch["PATCH /api/v1/admin/users/{user_id} (Edit Groups, Daily Quota, Active Flag)"]

    A_Dash -- "Version Control & Rollback" --> A_Ver["Review Active Versions (corpus, index, prompt, reranker, VLM)"]
    A_Ver --> Ver_Switch["POST /api/v1/admin/monitoring/versions"]
    Ver_Switch --> Ver_Save["Persist Active Version Bundle in config/company.yaml + Log Audit Event"]
    Ver_Save --> Rollback_OK["New Requests Immediately Use Rolled-Back Prompt/Index/Reranker Version"]
```
