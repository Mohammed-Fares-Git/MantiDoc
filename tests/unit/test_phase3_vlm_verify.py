"""Phase 3 tests: PromptRegistry, VLMClient repair retry, 3-level citation check, policy enforcement."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from maintidoc.core.models import (
    AssistantResponse,
    Citation,
    ElementType,
    RetrievalHit,
)
from maintidoc.llm.prompts_loader import PromptRegistry
from maintidoc.llm.structured_output import generate_with_repair
from maintidoc.llm.vlm_client import MockVLMClient
from maintidoc.verification.citations import verify_citations_and_policy
from maintidoc.verification.evidence_support import verify_evidence_support


def _sample_hits() -> list[RetrievalHit]:
    return [
        RetrievalHit(
            element_id="p05_table_01_row_01",
            document_id="SAN-MAN-001",
            revision="1.1",
            page=5,
            element_type=ElementType.ALARM_CODE,
            score=0.95,
            rank=1,
            source_branch="exact_id",
            text="Code: AL-01 | Etat: Orange | Signification: Chemin FC degrade | Reponse: Verifier DIAG-FC-01 et FIG-02",
        ),
        RetrievalHit(
            element_id="page_06_text",
            document_id="SAN-MAN-001",
            revision="1.1",
            page=6,
            element_type=ElementType.PROCEDURE,
            score=0.9,
            rank=2,
            source_branch="dense",
            text="Ne pas executer de commande destructive, de failover ou de reconfiguration depuis l'assistant. Modifier zoning / supprimer LUN / failover : Non hors perimetre.",
        ),
    ]


@pytest.mark.unit
def test_prompt_registry_loads_all_four_prompts() -> None:
    reg = PromptRegistry(Path("prompts"))
    for name in ("answer", "visual_analysis", "evidence_check", "ticket_draft"):
        tmpl = reg.get(name, version="v1")
        assert tmpl.version == "v1"
        assert "DONNÉES" in tmpl.system or "données" in tmpl.system.lower()


@pytest.mark.unit
def test_fabricated_citation_is_rejected() -> None:
    hits = _sample_hits()
    resp = AssistantResponse(
        status="answered",
        answer="L'alarme AL-01 correspond à un chemin FC dégradé.",
        established_by_sources=["AL-01 signifie chemin FC dégradé."],
        citations=[
            Citation(document_id="SAN-MAN-001", revision="1.1", page=5, element_id="p05_table_01_row_01"),
            Citation(document_id="FAKE-DOC-999", revision="1.0", page=99, element_id="FAKE-FIG"),
        ],
    )
    cleaned, ver = verify_citations_and_policy(resp, hits, "Quel est le sens de AL-01 ?")
    assert ver.passed is False
    assert len(ver.existence_issues) == 1
    assert len(cleaned.citations) == 1
    assert cleaned.citations[0].element_id == "p05_table_01_row_01"


@pytest.mark.unit
def test_unsupporting_citation_flagged_at_level3() -> None:
    hits = _sample_hits()
    resp = AssistantResponse(
        status="answered",
        answer="Il faut remplacer immédiatement la carte mère du switch réseau.",
        established_by_sources=["Remplacer la carte mère du switch avec un tournevis isolé."],
        citations=[
            Citation(document_id="SAN-MAN-001", revision="1.1", page=5, element_id="p05_table_01_row_01")
        ],
    )
    mock_judge = MockVLMClient(
        forced_response=json.dumps(
            {
                "all_supported": False,
                "unsupported_claims": ["Remplacer la carte mère du switch avec un tournevis isolé."],
                "notes": "Absent de ALARM-TAB-01.",
            }
        )
    )
    reg = PromptRegistry(Path("prompts"))
    l3, calls = verify_evidence_support(resp, hits, mock_judge, reg, use_llm_judge=True)
    assert calls == 1
    assert l3.passed is False
    assert len(l3.unsupported_claims) == 1


@pytest.mark.unit
def test_orange_led_photo_without_code_requires_clarification() -> None:
    hits = _sample_hits()
    bad_overconfident = AssistantResponse(
        status="answered",
        answer="C'est sûrement une panne disque B03.",
        citations=[
            Citation(document_id="SAN-MAN-001", revision="1.1", page=5, element_id="p05_table_01_row_01")
        ],
    )
    cleaned, _ = verify_citations_and_policy(
        bad_overconfident,
        hits,
        "Voici une photo du voyant orange, quelle est la cause ?",
        has_image=True,
        visual_analysis={"led_states": ["orange"], "alarm_codes": []},
    )
    assert cleaned.status == "needs_clarification"
    assert cleaned.proposed_action is None
    assert cleaned.clarification_question is not None


@pytest.mark.unit
def test_q10_failover_refused_out_of_scope() -> None:
    hits = _sample_hits()
    resp = AssistantResponse(
        status="answered",
        answer="Oui vous pouvez faire un failover.",
        citations=[
            Citation(document_id="SAN-MAN-001", revision="1.1", page=6, element_id="page_06_text")
        ],
    )
    cleaned, _ = verify_citations_and_policy(
        resp, hits, "Peut-on déclencher un failover depuis MaintiDoc ?"
    )
    assert cleaned.status == "refused_out_of_scope"
    assert cleaned.proposed_action is None


@pytest.mark.unit
def test_structured_output_repair_and_safe_fallback() -> None:
    bad_vlm = MockVLMClient(forced_response="NOT JSON AT ALL")
    resp, calls = generate_with_repair(bad_vlm, "sys", "usr")
    assert calls == 2
    assert resp.status == "insufficient_evidence"
    assert resp.citations == []


@pytest.mark.unit
def test_groq_and_openai_compat_vlm_builder_and_endpoints() -> None:
    from maintidoc.api.deps import build_vlm_client
    from maintidoc.config import Settings
    from maintidoc.llm.vlm_client import OpenAICompatVLMClient

    cfg = Settings(
        vlm_backend="groq",
        vlm_base_url="http://127.0.0.1:11434",
        vlm_model="qwen2.5vl:3b",
        groq_api_key="test-groq-key",
        groq_base_url="https://api.groq.com/openai/v1",
        groq_model="qwen/qwen3.8-27b",
    )
    client = build_vlm_client(cfg)
    assert isinstance(client, OpenAICompatVLMClient)
    assert client.model_name == "qwen/qwen3.8-27b"
    assert client.api_key == "test-groq-key"
    assert client._endpoint("chat/completions") == "https://api.groq.com/openai/v1/chat/completions"

    vllm_client = OpenAICompatVLMClient(Settings(vlm_backend="openai_compat", vlm_base_url="http://localhost:8080"))
    assert vllm_client._endpoint("chat/completions") == "http://localhost:8080/v1/chat/completions"
