"""Text (BGE-M3 + lexical sparse) and Visual (Multilingual CLIP) embedders with offline hash fallbacks."""

from __future__ import annotations

import hashlib
import io
import math
import os
import re
from collections import Counter
from typing import Any

import numpy as np
from PIL import Image


def load_hf_model(model_cls: Any, model_name: str, device: str) -> Any:
    """Load SentenceTransformer/CrossEncoder from local cache first to avoid HF Hub network stalls."""
    try:
        return model_cls(model_name, device=device, local_files_only=True)
    except Exception:
        if os.environ.get("HF_HUB_OFFLINE", "").lower() in {"1", "true", "yes"}:
            raise
        return model_cls(model_name, device=device)

_TOKEN_RE = re.compile(r"[A-Za-z0-9À-ÿ]+(?:-[A-Za-z0-9À-ÿ]+)*")


def compute_lexical_sparse_vector(text: str, vocab_space: int = 2_000_000) -> dict[int, float]:
    """Deterministic TF-weighted sparse vector preserving technical IDs like AL-01 and FIG-02."""
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        return {}
    counts = Counter(tokens)
    vec: dict[int, float] = {}
    for tok, tf in counts.items():
        idx = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=4).digest(), "big") % vocab_space
        # Boost hyphenated technical codes (al-01, fig-02, diag-fc-01)
        boost = 2.5 if "-" in tok and any(ch.isdigit() for ch in tok) else 1.0
        weight = (1.0 + math.log(tf)) * boost
        vec[idx] = vec.get(idx, 0.0) + weight
    norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    return {k: v / norm for k, v in vec.items()}


class HashTextEmbedder:
    """Fast deterministic offline text embedder for unit/CI tests without downloading BGE-M3."""

    def __init__(self, dim: int = 128) -> None:
        self._dim = dim

    @property
    def dimension(self) -> int:
        return self._dim

    def encode_dense(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = np.zeros(self._dim, dtype=np.float32)
            for tok in _TOKEN_RE.findall(text.lower()):
                digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "big") % self._dim
                sign = 1.0 if digest[4] % 2 == 0 else -1.0
                weight = 2.5 if "-" in tok and any(c.isdigit() for c in tok) else 1.0
                vec[idx] += sign * weight
            norm = float(np.linalg.norm(vec))
            if norm > 0:
                vec /= norm
            vectors.append(vec.tolist())
        return vectors

    def encode_sparse(self, texts: list[str]) -> list[dict[int, float]]:
        return [compute_lexical_sparse_vector(t) for t in texts]


class BGEM3TextEmbedder:
    """BGE-M3 dense embedder + technical-ID-preserving lexical sparse vectors."""

    def __init__(self, model_name: str = "BAAI/bge-m3", device: str = "cpu") -> None:
        self.model_name = model_name
        self.device = device
        self._model = None

    def _get_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = load_hf_model(SentenceTransformer, self.model_name, self.device)
        return self._model

    @property
    def dimension(self) -> int:
        return 1024

    def encode_dense(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._get_model()
        arr = np.asarray(
            model.encode(texts, normalize_embeddings=True, show_progress_bar=False),
            dtype=np.float32,
        )
        return [[float(x) for x in row] for row in arr]

    def encode_sparse(self, texts: list[str]) -> list[dict[int, float]]:
        return [compute_lexical_sparse_vector(t) for t in texts]


class HashVisualEmbedder:
    """Fast deterministic visual/text embedder for offline tests."""

    def __init__(self, dim: int = 64) -> None:
        self._dim = dim

    @property
    def dimension(self) -> int:
        return self._dim

    def encode_images(self, images_bytes: list[bytes]) -> list[list[float]]:
        out: list[list[float]] = []
        for b in images_bytes:
            with Image.open(io.BytesIO(b)) as im:
                small = im.convert("RGB").resize((8, 8))
                arr = np.asarray(small, dtype=np.float32).flatten()
            vec = np.zeros(self._dim, dtype=np.float32)
            for i, val in enumerate(arr):
                vec[i % self._dim] += val / 255.0
            norm = float(np.linalg.norm(vec))
            if norm > 0:
                vec /= norm
            out.append(vec.tolist())
        return out

    def encode_text(self, queries: list[str]) -> list[list[float]]:
        return HashTextEmbedder(dim=self._dim).encode_dense(queries)


class MultilingualCLIPVisualEmbedder:
    """Multilingual CLIP encoder: OpenAI CLIP-ViT-B-32 for images + multilingual-v1 for French text."""

    def __init__(
        self,
        text_model_name: str = "sentence-transformers/clip-ViT-B-32-multilingual-v1",
        image_model_name: str = "sentence-transformers/clip-ViT-B-32",
        device: str = "cpu",
    ) -> None:
        self.text_model_name = text_model_name
        self.image_model_name = image_model_name
        self.device = device
        self._text_model = None
        self._image_model = None

    @property
    def dimension(self) -> int:
        return 512

    def _get_text_model(self):
        if self._text_model is None:
            from sentence_transformers import SentenceTransformer

            self._text_model = load_hf_model(
                SentenceTransformer, self.text_model_name, self.device
            )
        return self._text_model

    def _get_image_model(self):
        if self._image_model is None:
            from sentence_transformers import SentenceTransformer

            self._image_model = load_hf_model(
                SentenceTransformer, self.image_model_name, self.device
            )
        return self._image_model

    def encode_images(self, images_bytes: list[bytes]) -> list[list[float]]:
        if not images_bytes:
            return []
        model = self._get_image_model()
        pil_images = []
        try:
            for b in images_bytes:
                im = Image.open(io.BytesIO(b)).convert("RGB")
                pil_images.append(im)
            arr = np.asarray(
                model.encode(pil_images, normalize_embeddings=True, show_progress_bar=False),
                dtype=np.float32,
            )
            return [[float(x) for x in row] for row in arr]
        finally:
            for im in pil_images:
                im.close()

    def encode_text(self, queries: list[str]) -> list[list[float]]:
        if not queries:
            return []
        model = self._get_text_model()
        arr = np.asarray(
            model.encode(queries, normalize_embeddings=True, show_progress_bar=False),
            dtype=np.float32,
        )
        return [[float(x) for x in row] for row in arr]
