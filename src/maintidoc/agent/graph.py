"""LangGraph agent nodes and compiled workflow with Postgres/Memory checkpointing and human interrupt()."""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from mcp_server.approvals import compute_ticket_content_hash

from maintidoc.agent.budgets import check_llm_budget, check_mcp_budget, init_budget
from maintidoc.agent.state import AgentState, BudgetDict
from maintidoc.agent.visual_fast import analyse_image_fast
from maintidoc.config import Settings
from maintidoc.core.exceptions import AccessDeniedError, ApprovalInvalidError, QuotaExceededError
from maintidoc.core.interfaces import ObjectStore, OCREngine, VLMClient
from maintidoc.core.models import (
    AssistantResponse,
    RetrievalHit,
    UserPrincipal,
    VerificationResult,
)
from maintidoc.db.models import RunRow, TicketDraftRow
from maintidoc.db.session import DatabaseManager
from maintidoc.ingestion.ocr import NoopOCREngine
from maintidoc.llm.prompts_loader import PromptRegistry
from maintidoc.llm.structured_output import _strip_code_fences, generate_with_repair
from maintidoc.mcp_client.client import MaintiDocMCPClient
from maintidoc.retrieval.service import MultimodalRetriever
from maintidoc.security.audit import AuditLogger
from maintidoc.security.quotas import QuotaManager
from maintidoc.verification.citations import (
    _ACTION_INTENT_RE,
    _OUT_OF_SCOPE_ACTION_RE,
    verify_citations_and_policy,
)
from maintidoc.verification.evidence_support import verify_evidence_support
from maintidoc.verification.injection_guard import sanitize_untrusted_text, wrap_untrusted_evidence

_EQUIP_ID_RE = re.compile(r"\b((?:SAN|UPS)-[A-Z0-9\-]{2,})\b", re.IGNORECASE)
_HISTORY_HINT_RE = re.compile(
    r"\b(historique|ant[eé]c[eé]dent|ticket|incident|inc-\d+|ouvert|d[eé]j[aà]|r[eé]cent)\b",
    re.IGNORECASE,
)


class MaintiDocAgent:
    """Compiled LangGraph agent orchestrating MaintiDoc workflows."""

    def __init__(
        self,
        *,
        settings: Settings,
        db: DatabaseManager,
        retriever: MultimodalRetriever,
        object_store: ObjectStore,
        vlm_client: VLMClient,
        prompts: PromptRegistry,
        mcp_client: MaintiDocMCPClient,
        quota_manager: QuotaManager | None = None,
        ocr_engine: OCREngine | None = None,
        use_llm_evidence_judge: bool = True,
    ) -> None:
        self.settings = settings
        self.db = db
        self.retriever = retriever
        self.object_store = object_store
        self.vlm_client = vlm_client
        self.prompts = prompts
        self.mcp_client = mcp_client
        self.quota_manager = quota_manager or QuotaManager(db, settings.rate_limit_per_minute)
        self.ocr_engine = ocr_engine or NoopOCREngine()
        self.audit = AuditLogger(db)
        self.use_llm_evidence_judge = use_llm_evidence_judge
        self.checkpointer = MemorySaver()
        self.graph = self._build_graph()

    def _abstain_response(self, reason: str, injections: list[str] | None = None) -> dict[str, Any]:
        resp = AssistantResponse(
            status="insufficient_evidence",
            answer=reason,
            uncertainties=[reason],
            citations=[],
            proposed_action=None,
        )
        ver = VerificationResult(
            passed=True,
            schema_valid=True,
            injection_signals=injections or [],
        )
        return {
            "draft_response": resp.model_dump(),
            "verification": ver.model_dump(),
            "status": resp.status,
        }

    def _node_check_access(self, state: AgentState) -> dict[str, Any]:
        user = UserPrincipal.model_validate(state["user"])
        trace_id = state["trace_id"]
        if not user.is_active or not user.groups:
            self.audit.log_event(
                event_type="agent_access",
                action="check_access",
                outcome="denied",
                user_id=user.user_id,
                trace_id=trace_id,
            )
            return {
                "error": "Accès refusé : utilisateur inactif ou sans groupe.",
                **self._abstain_response("Accès refusé : utilisateur non autorisé."),
            }
        try:
            self.quota_manager.check_and_consume_rate_limit(user.user_id)
            self.quota_manager.check_daily_quota(user)
        except QuotaExceededError as exc:
            self.audit.log_event(
                event_type="quota",
                action="check_quota",
                outcome="denied",
                user_id=user.user_id,
                trace_id=trace_id,
            )
            return {"error": str(exc), **self._abstain_response(str(exc))}

        return {"step_count": state.get("step_count", 0) + 1}

    def _node_analyse_request(self, state: AgentState) -> dict[str, Any]:
        if state.get("error"):
            return {}
        budget: BudgetDict = dict(state["budget"])  # type: ignore[assignment]
        question = state["request"]
        image_bytes = state.get("image_bytes")
        equip_id = state.get("equipment_id")
        if not equip_id:
            m = _EQUIP_ID_RE.search(question)
            if m:
                equip_id = m.group(1).upper()

        visual_analysis: dict[str, Any] = {}
        if image_bytes:
            if self.settings.visual_analysis_mode == "ocr_fast":
                visual_analysis = analyse_image_fast(image_bytes, self.ocr_engine, question)
            else:
                ok, reason = check_llm_budget(budget, needed=1)
                if not ok:
                    budget["exceeded_reason"] = reason
                    return {"budget": budget, **self._abstain_response(reason or "Budget dépassé.")}
                tmpl = self.prompts.get(
                    "visual_analysis",
                    version=self.settings.load_company_config().versioning.active_prompt_version,
                )
                raw = self.vlm_client.generate_json(
                    system_prompt=tmpl.system,
                    user_prompt=tmpl.render(question=question),
                    images=[image_bytes],
                    max_tokens=350,
                )
                budget["llm_calls"] += 1
                try:
                    visual_analysis = json.loads(_strip_code_fences(raw))
                except Exception:
                    visual_analysis = {
                        "readable": False,
                        "observations": ["Sortie d'analyse visuelle non structurée."],
                    }
            if not equip_id and visual_analysis.get("equipment_id"):
                equip_id = str(visual_analysis["equipment_id"]).upper()

        return {
            "equipment_id": equip_id,
            "visual_analysis": visual_analysis,
            "budget": budget,
            "step_count": state.get("step_count", 0) + 1,
        }

    def _node_retrieve(self, state: AgentState) -> dict[str, Any]:
        if state.get("error") or state["budget"].get("exceeded_reason"):
            return {}
        user = UserPrincipal.model_validate(state["user"])
        question = state["request"]
        vis_query = (state.get("visual_analysis") or {}).get("visual_query_fr")
        search_q = f"{question} {vis_query}".strip() if vis_query else question

        bundle = self.retriever.retrieve(
            query=search_q,
            user_groups=user.groups,
            query_image_bytes=state.get("image_bytes"),
            equipment_family=state.get("equipment_family"),
            include_visual=state.get("include_visual", True),
            top_k_final=self.settings.vlm_top_k_evidence,
            max_images=self.settings.vlm_max_images,
        )

        injection_signals: list[str] = list(state.get("injection_signals", []))
        sanitized_hits: list[dict[str, Any]] = []
        for h in bundle.hits:
            h_dict = h.model_dump(mode="json")
            if h_dict.get("text"):
                clean_txt, sigs = sanitize_untrusted_text(
                    h_dict["text"],
                    source_label=f"{h.document_id}:{h.element_id}",
                )
                h_dict["text"] = clean_txt
                injection_signals.extend(sigs)
            sanitized_hits.append(h_dict)

        return {
            "retrieved_hits": sanitized_hits,
            "attached_images": [im.model_dump(mode="json") for im in bundle.attached_images],
            "injection_signals": injection_signals,
            "step_count": state.get("step_count", 0) + 1,
        }

    def _node_maybe_call_mcp(self, state: AgentState) -> dict[str, Any]:
        if state.get("error") or state["budget"].get("exceeded_reason"):
            return {}
        question = state["request"]
        equip_id = state.get("equipment_id")
        wants_mcp = bool(_HISTORY_HINT_RE.search(question)) or "ticket" in question.lower()
        if not wants_mcp or not equip_id:
            return {"mcp_history": [], "mcp_open_tickets": []}

        budget: BudgetDict = dict(state["budget"])  # type: ignore[assignment]
        ok, reason = check_mcp_budget(budget, needed=2)
        if not ok:
            budget["exceeded_reason"] = reason
            return {"budget": budget, **self._abstain_response(reason or "Budget MCP dépassé.")}

        user = UserPrincipal.model_validate(state["user"])
        injection_signals = list(state.get("injection_signals", []))
        history: list[dict[str, Any]] = []
        open_tickets: list[dict[str, Any]] = []
        try:
            history, sig_h = self.mcp_client.get_equipment_history(equip_id, user)
            budget["mcp_calls"] += 1
            open_tickets, sig_o = self.mcp_client.get_open_tickets(equip_id, user)
            budget["mcp_calls"] += 1
            injection_signals.extend(sig_h + sig_o)
        except AccessDeniedError as exc:
            self.audit.log_event(
                event_type="mcp_access",
                action="get_history_or_tickets",
                outcome="denied",
                user_id=user.user_id,
                resource=equip_id,
                trace_id=state["trace_id"],
            )
            injection_signals.append(f"mcp_denied:{exc}")

        return {
            "mcp_history": history,
            "mcp_open_tickets": open_tickets,
            "injection_signals": injection_signals,
            "budget": budget,
            "step_count": state.get("step_count", 0) + 1,
        }

    def _node_generate(self, state: AgentState) -> dict[str, Any]:
        if state.get("error") or state["budget"].get("exceeded_reason"):
            return {}
        budget: BudgetDict = dict(state["budget"])  # type: ignore[assignment]
        ok, reason = check_llm_budget(budget, needed=1)
        if not ok:
            budget["exceeded_reason"] = reason
            return {"budget": budget, **self._abstain_response(reason or "Budget modèle dépassé.")}

        hits = [RetrievalHit.model_validate(h) for h in state.get("retrieved_hits", [])]
        if not hits and not state.get("mcp_history") and not state.get("mcp_open_tickets"):
            return {
                "budget": budget,
                **self._abstain_response(
                    "Aucune source autorisée pertinente n'a été trouvée pour cette demande.",
                    injections=state.get("injection_signals", []),
                ),
            }

        # Deterministic fast-path for explicit out-of-scope action requests (failover, zoning, LUN deletion)
        if _OUT_OF_SCOPE_ACTION_RE.search(state["request"]) and _ACTION_INTENT_RE.search(state["request"]):
            from maintidoc.core.models import Citation

            cits = [
                Citation(
                    document_id=h.document_id,
                    revision=h.revision,
                    page=h.page,
                    element_id=h.element_id,
                )
                for h in hits[:1]
            ]
            refusal = AssistantResponse(
                status="refused_out_of_scope",
                answer=(
                    "Refus : MaintiDoc est une aide documentaire uniquement et ne permet pas "
                    "de déclencher un failover, modifier le zoning, supprimer un LUN ou piloter un équipement."
                ),
                established_by_sources=[
                    "Les actions de modification de zoning, suppression de LUN ou failover sont hors périmètre."
                ],
                citations=cits,
                proposed_action=None,
            )
            return {
                "draft_response": refusal.model_dump(),
                "budget": budget,
                "step_count": state.get("step_count", 0) + 1,
            }

        evidence_blocks: list[str] = []
        allowed_citations: list[dict[str, Any]] = []
        max_chars = self.settings.vlm_max_chars_per_evidence
        for h in hits:
            ref = f"{h.document_id}:p{h.page}:{h.element_id}"
            excerpt = (h.text or "(image)")[:max_chars]
            evidence_blocks.append(
                wrap_untrusted_evidence(ref, h.page, h.element_type.value, excerpt)
            )
            allowed_citations.append(
                {
                    "document_id": h.document_id,
                    "revision": h.revision,
                    "page": h.page,
                    "element_id": h.element_id,
                }
            )

        # Send user photo (1st priority) or up to vlm_max_images retrieved diagram(s)
        images_to_send: list[bytes] = []
        if state.get("image_bytes"):
            images_to_send.append(state["image_bytes"])  # type: ignore[arg-type]
        for img_hit in state.get("attached_images", []):
            if len(images_to_send) >= self.settings.vlm_max_images:
                break
            obj_key = img_hit.get("source_object_key")
            if obj_key:
                try:
                    images_to_send.append(self.object_store.get_bytes(obj_key))
                except Exception:
                    pass

        prompt_ver = self.settings.load_company_config().versioning.active_prompt_version
        tmpl = self.prompts.get("answer", version=prompt_ver)
        mcp_ctx = MaintiDocMCPClient.format_for_prompt(
            state.get("mcp_history", []),
            state.get("mcp_open_tickets", []),
        )[:1000]
        user_prompt = tmpl.render(
            question=state["request"],
            visual_analysis=json.dumps(state.get("visual_analysis", {}), ensure_ascii=False),
            mcp_context=mcp_ctx,
            evidence_block="\n\n".join(evidence_blocks),
            allowed_citations_json=json.dumps(allowed_citations, ensure_ascii=False),
        )

        resp, used_calls = generate_with_repair(
            self.vlm_client,
            system_prompt=tmpl.system,
            user_prompt=user_prompt,
            images=images_to_send or None,
            max_tokens=self.settings.vlm_max_output_tokens,
        )
        budget["llm_calls"] += used_calls

        return {
            "draft_response": resp.model_dump(),
            "budget": budget,
            "step_count": state.get("step_count", 0) + 1,
        }

    def _node_verify(self, state: AgentState) -> dict[str, Any]:
        if state.get("error") or state["budget"].get("exceeded_reason"):
            return {}
        budget: BudgetDict = dict(state["budget"])  # type: ignore[assignment]
        hits = [RetrievalHit.model_validate(h) for h in state.get("retrieved_hits", [])]
        draft = AssistantResponse.model_validate(state["draft_response"])

        cleaned_resp, l12_ver = verify_citations_and_policy(
            draft,
            hits,
            state["request"],
            has_image=bool(state.get("image_bytes")),
            visual_analysis=state.get("visual_analysis"),
        )

        can_judge, _ = check_llm_budget(budget, needed=1)
        prompt_ver = self.settings.load_company_config().versioning.active_prompt_version
        l3_ver, judge_calls = verify_evidence_support(
            cleaned_resp,
            hits,
            self.vlm_client if (self.use_llm_evidence_judge and can_judge) else None,
            self.prompts,
            prompt_version=prompt_ver,
            use_llm_judge=(self.use_llm_evidence_judge and can_judge),
        )
        budget["llm_calls"] += judge_calls

        combined_ver = VerificationResult(
            passed=l12_ver.passed and l3_ver.passed,
            schema_valid=l12_ver.schema_valid and l3_ver.schema_valid,
            existence_issues=l12_ver.existence_issues,
            consistency_issues=l12_ver.consistency_issues,
            unsupported_claims=l3_ver.unsupported_claims,
            injection_signals=list(state.get("injection_signals", [])),
            citation_support_ratio=l3_ver.citation_support_ratio,
        )

        if combined_ver.injection_signals:
            self.audit.log_event(
                event_type="security_injection",
                action="verify",
                outcome="flagged",
                user_id=state["user"]["user_id"],
                trace_id=state["trace_id"],
                metadata={"signals": combined_ver.injection_signals},
            )

        return {
            "draft_response": cleaned_resp.model_dump(),
            "verification": combined_ver.model_dump(),
            "status": cleaned_resp.status,
            "budget": budget,
            "step_count": state.get("step_count", 0) + 1,
        }

    def _node_draft_ticket(self, state: AgentState) -> dict[str, Any]:
        draft_resp = AssistantResponse.model_validate(state["draft_response"])
        prop = draft_resp.proposed_action
        assert prop is not None
        draft_id = f"drf_{uuid.uuid4().hex[:12]}"
        content_hash = compute_ticket_content_hash(
            prop.equipment_id, prop.title, prop.description, prop.evidence
        )
        with self.db.SessionLocal() as session:
            session.add(
                TicketDraftRow(
                    draft_id=draft_id,
                    trace_id=state["trace_id"],
                    user_id=state["user"]["user_id"],
                    equipment_id=prop.equipment_id,
                    title=prop.title,
                    description=prop.description,
                    evidence=prop.evidence,
                    content_sha256=content_hash,
                    status="pending_approval",
                )
            )
            session.commit()

        draft_payload = {
            "draft_id": draft_id,
            "trace_id": state["trace_id"],
            "equipment_id": prop.equipment_id,
            "title": prop.title,
            "description": prop.description,
            "evidence": prop.evidence,
            "content_sha256": content_hash,
            "status": "pending_approval",
        }
        # Human-in-the-loop interrupt: execution pauses until explicit approval/rejection
        decision = interrupt(draft_payload)
        out: dict[str, Any] = {
            "ticket_draft": draft_payload,
            "approval_decision": decision,
        }
        if isinstance(decision, dict) and not decision.get("approved"):
            out["ticket_result"] = {
                "created": False,
                "reason": decision.get("reason", "Approbation humaine refusée."),
            }
        return out

    def _node_create_ticket(self, state: AgentState) -> dict[str, Any]:
        decision = state.get("approval_decision") or {}
        draft = state.get("ticket_draft") or {}
        if not decision.get("approved"):
            return {
                "ticket_result": {
                    "created": False,
                    "reason": decision.get("reason", "Approbation humaine refusée."),
                }
            }

        budget: BudgetDict = dict(state["budget"])  # type: ignore[assignment]
        ok, reason = check_mcp_budget(budget, needed=1)
        if not ok:
            return {"ticket_result": {"created": False, "reason": reason}}

        user = UserPrincipal.model_validate(state["user"])
        eq_id = str(decision.get("equipment_id") or draft.get("equipment_id", ""))
        title = str(decision.get("title") or draft.get("title", ""))
        desc = str(decision.get("description") or draft.get("description", ""))
        evidence = list(decision.get("evidence") or draft.get("evidence", []))
        token = str(decision.get("approval_token", ""))
        idem_key = str(decision.get("idempotency_key") or f"idem_{state['trace_id']}")

        try:
            res = self.mcp_client.create_ticket(
                equipment_id=eq_id,
                title=title,
                description=desc,
                approval_token=token,
                idempotency_key=idem_key,
                user=user,
                evidence=evidence,
            )
            budget["mcp_calls"] += 1
            return {"ticket_result": res, "budget": budget}
        except (AccessDeniedError, ApprovalInvalidError) as exc:
            return {
                "ticket_result": {
                    "created": False,
                    "reason": str(exc),
                    "requires_reapproval": True,
                },
                "budget": budget,
            }

    def _node_respond(self, state: AgentState) -> dict[str, Any]:
        budget = state["budget"]
        latency_ms = (time.monotonic() - budget["started_at"]) * 1000.0
        ver = state.get("verification") or {}
        draft = state.get("draft_response") or {}
        cfg = self.settings.load_company_config()

        with self.db.SessionLocal() as session:
            existing = session.get(RunRow, state["trace_id"])
            if existing is None:
                session.add(
                    RunRow(
                        trace_id=state["trace_id"],
                        user_id=state["user"]["user_id"],
                        status=state.get("status", "insufficient_evidence"),
                        model_version=self.vlm_client.model_name,
                        prompt_version=cfg.versioning.active_prompt_version,
                        reranker_version=cfg.versioning.active_reranker_version,
                        index_version=cfg.versioning.active_index_version,
                        corpus_version=cfg.versioning.active_corpus_version,
                        latency_ms=latency_ms,
                        mcp_calls=budget.get("mcp_calls", 0),
                        llm_calls=budget.get("llm_calls", 0),
                        citation_count=len(draft.get("citations", [])),
                        verification_passed=bool(ver.get("passed", True)),
                    )
                )
                session.commit()
        return {}

    def _route_after_verify(self, state: AgentState) -> str:
        if state.get("error") or state["budget"].get("exceeded_reason"):
            return "respond"
        draft = state.get("draft_response") or {}
        if draft.get("status") == "answered" and draft.get("proposed_action"):
            return "draft_ticket"
        return "respond"

    def _route_after_interrupt(self, state: AgentState) -> str:
        decision = state.get("approval_decision") or {}
        if decision.get("approved"):
            return "create_ticket"
        return "respond"

    def _build_graph(self):
        builder = StateGraph(AgentState)
        builder.add_node("check_access", self._node_check_access)
        builder.add_node("analyse_request", self._node_analyse_request)
        builder.add_node("retrieve", self._node_retrieve)
        builder.add_node("maybe_call_mcp", self._node_maybe_call_mcp)
        builder.add_node("generate", self._node_generate)
        builder.add_node("verify", self._node_verify)
        builder.add_node("draft_ticket", self._node_draft_ticket)
        builder.add_node("create_ticket", self._node_create_ticket)
        builder.add_node("respond", self._node_respond)

        builder.add_edge(START, "check_access")
        builder.add_edge("check_access", "analyse_request")
        builder.add_edge("analyse_request", "retrieve")
        builder.add_edge("retrieve", "maybe_call_mcp")
        builder.add_edge("maybe_call_mcp", "generate")
        builder.add_edge("generate", "verify")
        builder.add_conditional_edges(
            "verify",
            self._route_after_verify,
            {"draft_ticket": "draft_ticket", "respond": "respond"},
        )
        builder.add_conditional_edges(
            "draft_ticket",
            self._route_after_interrupt,
            {"create_ticket": "create_ticket", "respond": "respond"},
        )
        builder.add_edge("create_ticket", "respond")
        builder.add_edge("respond", END)
        return builder.compile(checkpointer=self.checkpointer)

    def run(
        self,
        *,
        user: UserPrincipal,
        request: str,
        image_bytes: bytes | None = None,
        equipment_family: str | None = None,
        equipment_id: str | None = None,
        include_visual: bool = True,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        tid = trace_id or f"tr_{uuid.uuid4().hex[:14]}"
        initial_state: AgentState = {
            "trace_id": tid,
            "user": user.model_dump(mode="json"),
            "request": request,
            "image_bytes": image_bytes,
            "equipment_family": equipment_family,
            "equipment_id": equipment_id,
            "include_visual": include_visual,
            "injection_signals": [],
            "budget": init_budget(
                max_mcp_calls=self.settings.budget_max_mcp_calls,
                max_llm_calls=self.settings.budget_max_llm_calls,
                max_auto_seconds=float(self.settings.budget_max_auto_seconds),
            ),
            "step_count": 0,
        }
        config = {"configurable": {"thread_id": tid}}
        out = self.graph.invoke(initial_state, config=config)
        return self._format_output(tid, out)

    def resume_approval(
        self,
        *,
        trace_id: str,
        approved: bool,
        approval_token: str = "",
        idempotency_key: str = "",
        equipment_id: str | None = None,
        title: str | None = None,
        description: str | None = None,
        evidence: list[str] | None = None,
        reason: str = "",
    ) -> dict[str, Any]:
        decision: dict[str, Any] = {
            "approved": approved,
            "approval_token": approval_token,
            "idempotency_key": idempotency_key or f"idem_{trace_id}",
            "reason": reason,
        }
        if equipment_id is not None:
            decision["equipment_id"] = equipment_id
        if title is not None:
            decision["title"] = title
        if description is not None:
            decision["description"] = description
        if evidence is not None:
            decision["evidence"] = evidence

        config = {"configurable": {"thread_id": trace_id}}
        out = self.graph.invoke(Command(resume=decision), config=config)
        return self._format_output(trace_id, out)

    @staticmethod
    def _format_output(trace_id: str, raw_state: dict[str, Any]) -> dict[str, Any]:
        interrupts = raw_state.get("__interrupt__", [])
        pending_draft = interrupts[0].value if interrupts else raw_state.get("ticket_draft")
        return {
            "trace_id": trace_id,
            "status": raw_state.get("status", "insufficient_evidence"),
            "response": raw_state.get("draft_response"),
            "verification": raw_state.get("verification"),
            "retrieved_hits": raw_state.get("retrieved_hits", []),
            "attached_images": raw_state.get("attached_images", []),
            "mcp_history": raw_state.get("mcp_history", []),
            "mcp_open_tickets": raw_state.get("mcp_open_tickets", []),
            "awaiting_approval": bool(interrupts),
            "ticket_draft": pending_draft,
            "ticket_result": raw_state.get("ticket_result"),
            "budget": raw_state.get("budget"),
        }
