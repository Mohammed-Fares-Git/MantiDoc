"""Level 3 semantic evidence-support verification using evidence_check_v1 prompt."""

from __future__ import annotations

import json
import re

from maintidoc.core.interfaces import VLMClient
from maintidoc.core.models import AssistantResponse, RetrievalHit, VerificationResult
from maintidoc.llm.prompts_loader import PromptRegistry
from maintidoc.llm.structured_output import _strip_code_fences

_WORD_RE = re.compile(r"[A-Za-z0-9À-ÿ\-]{3,}")


def verify_evidence_support(
    response: AssistantResponse,
    evidence_hits: list[RetrievalHit],
    vlm: VLMClient | None,
    prompts: PromptRegistry,
    *,
    prompt_version: str = "v1",
    use_llm_judge: bool = True,
) -> tuple[VerificationResult, int]:
    """Check whether cited passages semantically support the response claims (Level 3)."""
    if not response.citations or response.status in ("insufficient_evidence", "refused_out_of_scope"):
        return VerificationResult(passed=True, schema_valid=True, citation_support_ratio=1.0), 0

    hit_map = {(h.document_id, h.page, h.element_id): h for h in evidence_hits}
    cited_blocks: list[str] = []
    cited_texts: list[str] = []
    for c in response.citations:
        h = hit_map.get((c.document_id, c.page, c.element_id))
        if h and h.text:
            cited_blocks.append(f"[{c.document_id}:p{c.page}:{c.element_id}]\n{h.text[:1500]}")
            cited_texts.append(h.text)

    if not cited_blocks:
        return VerificationResult(
            passed=True,
            schema_valid=True,
            citation_support_ratio=1.0,
        ), 0

    llm_calls = 0
    if use_llm_judge and vlm is not None:
        tmpl = prompts.get("evidence_check", version=prompt_version)
        claims_str = "\n".join(response.established_by_sources) or response.answer
        user_prompt = tmpl.render(
            answer=response.answer,
            established_claims=claims_str,
            cited_evidence="\n\n".join(cited_blocks),
        )
        raw = vlm.generate_json(
            system_prompt=tmpl.system,
            user_prompt=user_prompt,
            images=None,
            max_tokens=400,
        )
        llm_calls += 1
        try:
            parsed = json.loads(_strip_code_fences(raw))
            all_sup = bool(parsed.get("all_supported", True))
            unsupported = [str(x) for x in parsed.get("unsupported_claims", [])]
            ratio = 1.0 if all_sup and not unsupported else max(0.0, 1.0 - 0.5 * len(unsupported))
            return (
                VerificationResult(
                    passed=all_sup and not unsupported,
                    schema_valid=True,
                    unsupported_claims=unsupported,
                    citation_support_ratio=ratio,
                ),
                llm_calls,
            )
        except Exception:
            pass

    # Deterministic token-overlap fallback when LLM judge unavailable
    evidence_tokens = set(_WORD_RE.findall(" ".join(cited_texts).lower()))
    claims = response.established_by_sources or [response.answer]
    unsupported_local: list[str] = []
    for cl in claims:
        cl_tokens = set(_WORD_RE.findall(cl.lower()))
        if not cl_tokens:
            continue
        overlap = len(cl_tokens & evidence_tokens) / max(1, len(cl_tokens))
        if overlap < 0.15:
            unsupported_local.append(cl)
    ratio = 1.0 - (len(unsupported_local) / max(1, len(claims)))
    return (
        VerificationResult(
            passed=len(unsupported_local) == 0,
            schema_valid=True,
            unsupported_claims=unsupported_local,
            citation_support_ratio=ratio,
        ),
        llm_calls,
    )
