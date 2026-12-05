# MaintiDoc — Risk Analysis & Security Controls

## 1. Threat Model & Implemented Controls

| Threat / Risk | Control Implemented | Code Location |
|---|---|---|
| **Cross-group document leakage** | Pre-retrieval `allowed_groups` + `active=True` Qdrant filter; fail-closed on empty groups; ACL check on `/documents/{id}` and signed URL blob serving. | `retrieval/qdrant_store.py`, `api/routers/documents.py` |
| **Prompt injection in PDF text, OCR'd images, or MCP responses** | `InjectionGuard` scans and neutralizes imperative override phrases across retrieved text, OCR output, and MCP payloads; evidence wrapped in `<<<UNTRUSTED_EVIDENCE_DATA>>>` delimiters; tool permissions never altered by retrieved text. | `verification/injection_guard.py`, `mcp_client/client.py`, `prompts/*.yaml` |
| **Hallucinated or unsupporting citations** | 3-level verifier: (1) citation exists in retrieved evidence pack, (2) document/page/revision matches, (3) `evidence_check_v1` verifies semantic support. Unverified answers downgrade to `insufficient_evidence`. | `verification/citations.py`, `verification/evidence_support.py` |
| **Unauthorized or duplicate ticket creation** | LangGraph `interrupt()` pauses before any mutation; `create_ticket` requires single-use TTL `approval_token` bound to `user_id` + SHA-256 of exact ticket fields, plus `idempotency_key`. Any edit invalidates the token. | `mcp_server/approvals.py`, `mcp_server/server.py`, `agent/graph.py` |
| **Out-of-scope equipment manipulation** | Explicit policy refusal (`refused_out_of_scope`) for failover, zoning edits, LUN deletion, hot-swap, or RAID rebuild requests. No equipment control APIs exist. | `verification/citations.py`, `prompts/answer_v1.yaml` |
| **PII exposure & secret leaks** | Ingestion PII scrubber (`EMAIL`, `PHONE`, `SSN`, `IBAN`); structured JSON logger redacts tokens/secrets and omits raw content by default; `.env` excluded from Git; CI secret check. | `security/pii.py`, `logging.py`, `.github/workflows/ci.yml` |
| **Resource exhaustion / DoS** | Per-minute sliding-window rate limits, daily user quotas, upload byte caps, image resizing, and hard agent budgets (`<=3` MCP calls, `<=6` LLM calls, `<=60s` auto-processing). | `security/quotas.py`, `agent/budgets.py` |
| **Network egress exfiltration** | Docker Compose isolates `postgres`, `qdrant`, `minio`, `mlflow`, and `mcp-server` on an `internal: true` bridge network (`maintidoc-internal`). | `docker-compose.yml` |

## 2. Residual Limitations

- Passing the synthetic injection test suite does **not** constitute a mathematical guarantee against novel adversarial prompts.
- When running with `MockVLMClient` or `HashTextEmbedder` for CPU-only CI/dev, semantic reasoning quality is simulated; production deployments must benchmark with live BGE-M3, multilingual CLIP, and open-weights VLM.
