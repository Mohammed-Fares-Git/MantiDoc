"""Reranker implementations (PassThrough and HuggingFace CrossEncoder / Fine-Tuned)."""

from __future__ import annotations

from maintidoc.core.models import RetrievalHit
from maintidoc.retrieval.embedders import load_hf_model


class PassThroughReranker:
    """Preserves RRF ordering without loading a cross-encoder."""

    def rerank(self, query: str, hits: list[RetrievalHit], top_k: int = 8) -> list[RetrievalHit]:
        out: list[RetrievalHit] = []
        for rank, h in enumerate(hits[:top_k], 1):
            copied = h.model_copy(deep=True)
            copied.rank = rank
            out.append(copied)
        return out


class CrossEncoderReranker:
    """Multilingual cross-encoder reranker (supports pretrained or fine-tuned checkpoint)."""

    def __init__(self, model_name: str = "BAAI/bge-reranker-v2-m3", device: str = "cpu") -> None:
        self.model_name = model_name
        self.device = device
        self._model = None

    def _get_model(self):
        if self._model is None:
            from sentence_transformers import CrossEncoder

            self._model = load_hf_model(CrossEncoder, self.model_name, self.device)
        return self._model

    def rerank(self, query: str, hits: list[RetrievalHit], top_k: int = 8) -> list[RetrievalHit]:
        if not hits:
            return []
        text_hits = [h for h in hits if h.text and h.text.strip()]
        visual_only = [h for h in hits if not (h.text and h.text.strip())]

        if not text_hits:
            return PassThroughReranker().rerank(query, hits, top_k=top_k)

        model = self._get_model()
        pairs = [(query, (h.text or "")[:1500]) for h in text_hits]
        scores = model.predict(pairs, show_progress_bar=False)

        scored: list[RetrievalHit] = []
        for h, sc in zip(text_hits, scores, strict=True):
            copied = h.model_copy(deep=True)
            copied.score = float(sc)
            copied.source_branch = "reranked"
            scored.append(copied)

        scored.sort(key=lambda x: -x.score)
        combined = scored + [v.model_copy(deep=True) for v in visual_only]
        for rank, item in enumerate(combined[:top_k], 1):
            item.rank = rank
        return combined[:top_k]
