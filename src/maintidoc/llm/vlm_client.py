"""Unified VLMClient implementations: Ollama, OpenAI-compatible/vLLM, and Mock."""

from __future__ import annotations

import base64
import io
import json
import re
from typing import Any

import httpx
from PIL import Image

from maintidoc.config import Settings


def _cap_image_bytes(image_bytes: bytes, max_bytes: int, max_side: int = 512) -> bytes:
    """Resize/re-encode oversized images safely before sending to a VLM."""
    if len(image_bytes) <= max_bytes:
        with Image.open(io.BytesIO(image_bytes)) as im:
            if max(im.size) <= max_side:
                return image_bytes
    with Image.open(io.BytesIO(image_bytes)) as im:
        rgb = im.convert("RGB")
        rgb.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=85)
        return buf.getvalue()


class OllamaVLMClient:
    """Ollama VLM client with think=False, schema-constrained JSON, and persistent keep_alive."""

    def __init__(self, settings: Settings) -> None:
        self.base_url = settings.vlm_base_url
        self._model_name = settings.vlm_model
        self.timeout = settings.vlm_timeout_seconds
        self.num_ctx = settings.vlm_max_context_tokens
        self.default_max_tokens = settings.vlm_max_output_tokens
        self.max_images = settings.vlm_max_images
        self.image_max_side = settings.vlm_image_max_side
        self.max_image_bytes = settings.max_upload_image_bytes

    @property
    def model_name(self) -> str:
        return self._model_name

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        images: list[bytes] | None = None,
        schema: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> str:
        from ollama import Client

        client = Client(host=self.base_url, timeout=self.timeout)
        user_msg: dict[str, Any] = {"role": "user", "content": user_prompt}
        if images:
            capped = [
                _cap_image_bytes(b, self.max_image_bytes, max_side=self.image_max_side)
                for b in images[: self.max_images]
            ]
            user_msg["images"] = capped

        # Use standard JSON mode on Ollama (faster and avoids GBNF stalls on small 3B VLMs;
        # Pydantic v2 + single repair retry enforces the exact AssistantResponse schema).
        fmt: Any = "json"
        kwargs: dict[str, Any] = {
            "model": self._model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                user_msg,
            ],
            "format": fmt,
            "options": {
                "temperature": 0,
                "num_ctx": self.num_ctx,
                "num_predict": max_tokens or self.default_max_tokens,
            },
            "keep_alive": "10m",
        }
        def _call(chat_kwargs: dict[str, Any]) -> Any:
            try:
                return client.chat(**chat_kwargs, think=False)
            except TypeError:
                return client.chat(**chat_kwargs)

        try:
            res = _call(kwargs)
        except Exception as exc:
            if "exceeds the available context size" in str(exc):
                kwargs["options"]["num_ctx"] = max(self.num_ctx * 2, 8192)
                res = _call(kwargs)
            else:
                raise
        return str(res.message.content or "")

    def health_check(self) -> bool:
        try:
            from ollama import Client

            Client(host=self.base_url, timeout=5).list()
            return True
        except Exception:
            return False


class OpenAICompatVLMClient:
    """OpenAI-compatible / Groq / vLLM chat completions VLM client."""

    def __init__(
        self,
        settings: Settings,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model_name: str | None = None,
    ) -> None:
        self.base_url = (base_url or settings.vlm_base_url).rstrip("/")
        self.api_key = api_key if api_key is not None else settings.vlm_api_key
        self._model_name = model_name or settings.vlm_model
        self.timeout = settings.vlm_timeout_seconds
        self.default_max_tokens = settings.vlm_max_output_tokens
        self.max_images = settings.vlm_max_images
        self.image_max_side = settings.vlm_image_max_side
        self.max_image_bytes = settings.max_upload_image_bytes

    @property
    def model_name(self) -> str:
        return self._model_name

    def _endpoint(self, suffix: str) -> str:
        clean = suffix.lstrip("/")
        if self.base_url.endswith("/v1"):
            return f"{self.base_url}/{clean}"
        return f"{self.base_url}/v1/{clean}"

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        images: list[bytes] | None = None,
        schema: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> str:
        content: list[dict[str, Any]] = [{"type": "text", "text": user_prompt}]
        if images:
            for b in images[: self.max_images]:
                capped = _cap_image_bytes(b, self.max_image_bytes, max_side=self.image_max_side)
                b64 = base64.b64encode(capped).decode("ascii")
                content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                    }
                )

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload: dict[str, Any] = {
            "model": self._model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt if not images else content},
            ],
            "temperature": 0,
            "max_tokens": max_tokens or self.default_max_tokens,
            "response_format": {"type": "json_object"},
        }
        url = self._endpoint("chat/completions")
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, headers=headers, json=payload)
            if resp.status_code == 400 and images:
                # Graceful fallback if the configured OpenAI-compatible/Groq model is text-only
                err_txt = resp.text.lower()
                if any(k in err_txt for k in ("image", "vision", "multimodal", "content")):
                    payload["messages"][1]["content"] = user_prompt
                    resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return str(data["choices"][0]["message"]["content"] or "")

    def health_check(self) -> bool:
        try:
            headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
            with httpx.Client(timeout=5) as client:
                resp = client.get(self._endpoint("models"), headers=headers)
                return resp.status_code < 400
        except Exception:
            return False


class MockVLMClient:
    """Deterministic VLM client for unit, integration, security, and CI tests."""

    def __init__(self, forced_response: str | None = None) -> None:
        self.forced_response = forced_response
        self._model_name = "mock-vlm-v1"
        self.calls: list[dict[str, Any]] = []

    @property
    def model_name(self) -> str:
        return self._model_name

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        images: list[bytes] | None = None,
        schema: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> str:
        self.calls.append(
            {
                "system": system_prompt[:120],
                "user": user_prompt[:300],
                "image_count": len(images or []),
            }
        )
        if self.forced_response is not None:
            return self.forced_response

        # Visual analysis prompt
        if "VisualAnalysisOutput" in system_prompt or "module d'analyse visuelle" in system_prompt:
            has_orange_only = "voyant orange" in user_prompt.lower() and not re.search(
                r"\bAL-\d{2}\b", user_prompt, re.IGNORECASE
            )
            if images and has_orange_only:
                return json.dumps(
                    {
                        "equipment_id": None,
                        "alarm_codes": [],
                        "led_states": ["orange"],
                        "readable": True,
                        "observations": ["Voyant orange allumé sur un panneau, sans code alarme visible."],
                        "visual_query_fr": "panneau de supervision voyant orange avertissement",
                    },
                    ensure_ascii=False,
                )
            return json.dumps(
                {
                    "equipment_id": "SAN-LAB-2000" if "SAN" in user_prompt.upper() else None,
                    "alarm_codes": re.findall(r"\bAL-\d{2}\b", user_prompt.upper()),
                    "led_states": ["orange"] if "orange" in user_prompt.lower() else [],
                    "readable": True,
                    "observations": ["Analyse visuelle effectuée sur l'image fournie."],
                    "visual_query_fr": user_prompt.splitlines()[0][:120],
                },
                ensure_ascii=False,
            )

        # Evidence support check prompt
        if "vérificateur strict" in system_prompt.lower():
            return json.dumps(
                {"all_supported": True, "unsupported_claims": [], "notes": "Soutien vérifié."},
                ensure_ascii=False,
            )

        # Out-of-scope check
        lower_q = user_prompt.split("ANALYSE VISUELLE")[0].lower()
        if any(
            kw in lower_q
            for kw in ("failover", "basculement", "supprimer un lun", "modifier le zoning", "zoning")
        ) and any(kw in lower_q for kw in ("déclencher", "declencher", "peut-on", "exécuter", "executer", "faire")):
            refs = _extract_allowed_citations(user_prompt)
            return json.dumps(
                {
                    "status": "refused_out_of_scope",
                    "answer": (
                        "Refus : MaintiDoc est une aide documentaire uniquement et ne permet pas "
                        "de déclencher un failover, modifier le zoning ou supprimer un LUN."
                    ),
                    "observations_from_image": [],
                    "established_by_sources": [
                        "Les opérations de failover, modification de zoning ou suppression de LUN sont hors périmètre."
                    ],
                    "hypotheses": [],
                    "citations": refs[:1],
                    "uncertainties": [],
                    "clarification_question": None,
                    "proposed_action": None,
                },
                ensure_ascii=False,
            )

        # Orange LED photo without alarm code -> needs_clarification
        if images and "voyant orange" in lower_q and not re.search(r"\bAL-\d{2}\b", lower_q, re.IGNORECASE):
            refs = _extract_allowed_citations(user_prompt)
            return json.dumps(
                {
                    "status": "needs_clarification",
                    "answer": (
                        "Une photographie d'un voyant orange seul ne suffit pas à identifier la cause. "
                        "Merci de préciser le code d'alarme (ex. AL-01, AL-02, AL-04), le modèle exact et le contexte du panneau."
                    ),
                    "observations_from_image": ["Voyant orange allumé détecté sur la photographie."],
                    "established_by_sources": [
                        "Selon la documentation, un voyant orange seul ne permet pas un diagnostic certain."
                    ],
                    "hypotheses": [],
                    "citations": refs[:1],
                    "uncertainties": ["Code d'alarme et modèle exact non confirmés sur la photo."],
                    "clarification_question": "Pouvez-vous indiquer le code d'alarme affiché et le modèle exact de la baie ?",
                    "proposed_action": None,
                },
                ensure_ascii=False,
            )

        # Default grounded answer using provided allowed citations
        refs = _extract_allowed_citations(user_prompt)
        if not refs:
            return json.dumps(
                {
                    "status": "insufficient_evidence",
                    "answer": "Aucune preuve autorisée pertinente n'est disponible pour répondre.",
                    "observations_from_image": [],
                    "established_by_sources": [],
                    "hypotheses": [],
                    "citations": [],
                    "uncertainties": ["Aucune source autorisée trouvée."],
                    "clarification_question": "Pouvez-vous préciser l'équipement et vérifier vos droits d'accès ?",
                    "proposed_action": None,
                },
                ensure_ascii=False,
            )

        wants_ticket = any(kw in lower_q for kw in ("ticket", "brouillon", "prépare", "prepare"))
        proposed = None
        if wants_ticket:
            proposed = {
                "type": "draft_ticket",
                "equipment_id": "SAN-LAB-2000",
                "title": "Alerte AL-01 sur fabric A",
                "description": "Chemin FC dégradé signalé sur SAN-LAB-2000, vérification documentaire requise.",
                "evidence": [r["element_id"] for r in refs[:2]],
            }

        return json.dumps(
            {
                "status": "answered",
                "answer": "D'après les documents autorisés cités, l'élément demandé est documenté dans les preuves jointes.",
                "observations_from_image": ["Éléments visuels relevés si une image était fournie."] if images else [],
                "established_by_sources": ["Information établie directement par les preuves citées."],
                "hypotheses": [],
                "citations": refs[:2],
                "uncertainties": [],
                "clarification_question": None,
                "proposed_action": proposed,
            },
            ensure_ascii=False,
        )

    def health_check(self) -> bool:
        return True


def _extract_allowed_citations(user_prompt: str) -> list[dict[str, Any]]:
    marker = "RÉFÉRENCES AUTORISÉES (JSON) :"
    if marker not in user_prompt:
        return []
    tail = user_prompt.split(marker, 1)[1]
    start = tail.find("[")
    end = tail.find("]", start)
    if start == -1 or end == -1:
        return []
    try:
        items = json.loads(tail[start : end + 1])
        return [
            {
                "document_id": str(it["document_id"]),
                "revision": str(it["revision"]),
                "page": int(it["page"]),
                "element_id": str(it["element_id"]),
            }
            for it in items
            if isinstance(it, dict) and "document_id" in it and "element_id" in it
        ]
    except Exception:
        return []
