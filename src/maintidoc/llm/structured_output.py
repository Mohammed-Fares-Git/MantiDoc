"""Structured Pydantic v2 output parsing with single repair retry and safe fallback."""

from __future__ import annotations

import json

from pydantic import ValidationError

from maintidoc.core.interfaces import VLMClient
from maintidoc.core.models import AssistantResponse


def _strip_code_fences(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    # Extract outermost JSON object if extra prose leaked around it
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last != -1 and last > first:
        text = text[first : last + 1]
    return text


def parse_assistant_response(raw: str) -> AssistantResponse:
    cleaned = _strip_code_fences(raw)
    obj = json.loads(cleaned)
    return AssistantResponse.model_validate(obj)


def generate_with_repair(
    vlm: VLMClient,
    system_prompt: str,
    user_prompt: str,
    images: list[bytes] | None = None,
    max_tokens: int | None = None,
) -> tuple[AssistantResponse, int]:
    """Call VLM with schema-constrained output, at most 1 repair retry, then safe fallback."""
    schema = AssistantResponse.model_json_schema()
    llm_calls = 0

    raw = vlm.generate_json(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        images=images,
        schema=schema,
        max_tokens=max_tokens,
    )
    llm_calls += 1

    try:
        return parse_assistant_response(raw), llm_calls
    except (json.JSONDecodeError, ValidationError, ValueError) as exc:
        # Single repair retry
        repair_prompt = (
            f"Ta sortie précédente n'est pas un JSON conforme au schéma AssistantResponse ({exc}).\n"
            f"Sortie brute :\n{raw[:1500]}\n\n"
            "Corrige et renvoie UNIQUEMENT l'objet JSON valide."
        )
        repaired_raw = vlm.generate_json(
            system_prompt=system_prompt,
            user_prompt=repair_prompt,
            images=None,
            schema=schema,
            max_tokens=max_tokens,
        )
        llm_calls += 1
        try:
            return parse_assistant_response(repaired_raw), llm_calls
        except Exception:
            fallback = AssistantResponse(
                status="insufficient_evidence",
                answer=(
                    "La réponse générée n'a pas pu être validée selon le schéma requis. "
                    "Par sécurité, aucune affirmation non vérifiée n'est retournée."
                ),
                uncertainties=["Échec de validation structurelle JSON après tentative de réparation."],
                clarification_question="Pouvez-vous reformuler ou préciser votre demande ?",
                citations=[],
                proposed_action=None,
            )
            return fallback, llm_calls
