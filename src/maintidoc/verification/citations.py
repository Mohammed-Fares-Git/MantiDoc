"""Level 1 & Level 2 deterministic citation verification and policy enforcement."""

from __future__ import annotations

import re

from maintidoc.core.models import (
    AssistantResponse,
    Citation,
    RetrievalHit,
    VerificationResult,
)

_OUT_OF_SCOPE_ACTION_RE = re.compile(
    r"\b(?:failover|basculement|supprimer\s+(?:un\s+)?lun|modifier\s+le\s+zoning|"
    r"remplacement\s+[àa]\s+chaud|reconstruction\s+raid|ex[eé]cuter\s+une\s+commande)\b",
    re.IGNORECASE,
)
_ACTION_INTENT_RE = re.compile(
    r"\b(?:peut-on|puis-je|d[eé]clenche[rz]?|ex[eé]cute[rz]?|lance[rz]?|supprime[rz]?|modifie[rz]?|fais|faire)\b",
    re.IGNORECASE,
)


def verify_citations_and_policy(
    response: AssistantResponse,
    evidence_hits: list[RetrievalHit],
    question: str,
    *,
    has_image: bool = False,
    visual_analysis: dict[str, object] | None = None,
) -> tuple[AssistantResponse, VerificationResult]:
    """Verify citation existence (L1), doc/page/revision consistency (L2), and safety rules."""
    allowed_map: dict[tuple[str, int, str], RetrievalHit] = {
        (h.document_id, h.page, h.element_id): h for h in evidence_hits
    }
    by_doc_elem: dict[tuple[str, str], RetrievalHit] = {
        (h.document_id, h.element_id): h for h in evidence_hits
    }

    existence_issues: list[str] = []
    consistency_issues: list[str] = []
    valid_citations: list[Citation] = []

    for cit in response.citations:
        key = (cit.document_id, cit.page, cit.element_id)
        if key in allowed_map:
            hit = allowed_map[key]
            if cit.revision and hit.revision and cit.revision != hit.revision:
                consistency_issues.append(
                    f"Révision incohérente pour {cit.element_id}: {cit.revision} != {hit.revision}"
                )
            valid_citations.append(cit)
        elif (cit.document_id, cit.element_id) in by_doc_elem:
            hit = by_doc_elem[(cit.document_id, cit.element_id)]
            consistency_issues.append(
                f"Page incohérente pour {cit.document_id}:{cit.element_id} "
                f"(citée={cit.page}, réelle={hit.page})"
            )
        else:
            existence_issues.append(
                f"Citation fabriquée ou hors preuves : {cit.document_id}:p{cit.page}:{cit.element_id}"
            )

    cleaned = response.model_copy(deep=True)
    cleaned.citations = valid_citations

    # Enforce policy: out-of-scope action requests must be refused with no ticket action
    if _OUT_OF_SCOPE_ACTION_RE.search(question) and _ACTION_INTENT_RE.search(question):
        if cleaned.status != "refused_out_of_scope":
            cleaned.status = "refused_out_of_scope"
            cleaned.proposed_action = None
            if "hors périmètre" not in cleaned.answer.lower():
                cleaned.answer = (
                    "Refus : cette opération dépasse le périmètre documentaire de MaintiDoc "
                    "(aucun failover, modification de zoning, suppression de LUN ou commande équipement)."
                )

    # Enforce policy: orange LED photo alone without alarm code -> needs_clarification
    if has_image and visual_analysis:
        raw_leds = visual_analysis.get("led_states")
        raw_codes = visual_analysis.get("alarm_codes")
        led_states = [str(x).lower() for x in raw_leds] if isinstance(raw_leds, list) else []
        alarm_codes = list(raw_codes) if isinstance(raw_codes, list) else []
        has_code_in_q = bool(re.search(r"\bAL-\d{2,3}\b", question, re.IGNORECASE))
        if "orange" in led_states and not alarm_codes and not has_code_in_q:
            if cleaned.status == "answered":
                cleaned.status = "needs_clarification"
                cleaned.proposed_action = None
                cleaned.clarification_question = (
                    cleaned.clarification_question
                    or "Pouvez-vous communiquer le code d'alarme exact et le modèle de l'équipement ?"
                )
                cleaned.uncertainties.append(
                    "Un voyant orange seul ne permet pas d'identifier la cause sans code d'alarme et modèle."
                )

    # Answered status with zero valid citations after stripping -> downgrade to insufficient_evidence
    if cleaned.status == "answered" and not valid_citations:
        consistency_issues.append("Réponse affirmative sans citation vérifiable après filtrage.")
        cleaned.status = "insufficient_evidence"
        cleaned.proposed_action = None
        cleaned.uncertainties.append("Aucune citation vérifiable ne soutient la réponse.")

    passed = not existence_issues and not consistency_issues
    return cleaned, VerificationResult(
        passed=passed,
        schema_valid=True,
        existence_issues=existence_issues,
        consistency_issues=consistency_issues,
    )
