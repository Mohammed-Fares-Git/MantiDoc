"""Unified MultimodalRetriever: exact-ID + dense + sparse + visual -> RRF -> reranker."""

from __future__ import annotations

from dataclasses import dataclass, field

from maintidoc.core.interfaces import (
    Reranker,
    TextEmbedder,
    VectorStore,
    VisualEmbedder,
)
from maintidoc.core.models import ElementType, RetrievalHit
from maintidoc.retrieval.exact_match import exact_id_lookup
from maintidoc.retrieval.rrf import rrf_fuse


@dataclass
class RetrievalBundle:
    hits: list[RetrievalHit] = field(default_factory=list)
    attached_images: list[RetrievalHit] = field(default_factory=list)
    branch_counts: dict[str, int] = field(default_factory=dict)
    modes_used: list[str] = field(default_factory=list)


class MultimodalRetriever:
    """Orchestrates ACL-filtered hybrid text + visual search, RRF fusion, and reranking."""

    def __init__(
        self,
        vector_store: VectorStore,
        text_embedder: TextEmbedder,
        visual_embedder: VisualEmbedder | None,
        reranker: Reranker,
    ) -> None:
        self.vector_store = vector_store
        self.text_embedder = text_embedder
        self.visual_embedder = visual_embedder
        self.reranker = reranker

    def retrieve(
        self,
        query: str,
        user_groups: list[str],
        *,
        query_image_bytes: bytes | None = None,
        equipment_family: str | None = None,
        include_visual: bool = True,
        top_k_per_branch: int = 10,
        top_k_final: int = 8,
        max_images: int = 2,
    ) -> RetrievalBundle:
        if not user_groups:
            return RetrievalBundle()

        branches: dict[str, list[RetrievalHit]] = {}
        modes_used: list[str] = []

        # 1. Exact ID lookup (AL-01, FIG-02, DIAG-FC-01, INC-104)
        exact_hits = exact_id_lookup(query, self.vector_store, user_groups=user_groups, top_k=top_k_per_branch)
        if exact_hits:
            branches["exact_id"] = exact_hits
            modes_used.append("exact_id")

        # 2. Dense text search (BGE-M3)
        dense_vec = self.text_embedder.encode_dense([query])[0]
        dense_hits = self.vector_store.search_text_dense(
            dense_vec,
            user_groups=user_groups,
            top_k=top_k_per_branch,
            equipment_family=equipment_family,
        )
        branches["dense"] = dense_hits
        modes_used.append("dense")

        # 3. Sparse lexical search
        sparse_vec = self.text_embedder.encode_sparse([query])[0]
        sparse_hits = self.vector_store.search_text_sparse(
            sparse_vec,
            user_groups=user_groups,
            top_k=top_k_per_branch,
            equipment_family=equipment_family,
        )
        branches["sparse"] = sparse_hits
        modes_used.append("sparse")

        # 4. Visual CLIP search (from French query text + optional uploaded photo)
        visual_hits: list[RetrievalHit] = []
        if include_visual and self.visual_embedder is not None:
            vis_text_vec = self.visual_embedder.encode_text([query])[0]
            vis_from_text = self.vector_store.search_visual(
                vis_text_vec,
                user_groups=user_groups,
                top_k=min(6, top_k_per_branch),
                equipment_family=equipment_family,
            )
            visual_hits.extend(vis_from_text)
            if query_image_bytes:
                vis_img_vec = self.visual_embedder.encode_images([query_image_bytes])[0]
                vis_from_img = self.vector_store.search_visual(
                    vis_img_vec,
                    user_groups=user_groups,
                    top_k=min(6, top_k_per_branch),
                    equipment_family=equipment_family,
                )
                # Merge photo hits with deduplication
                seen_v = {(h.document_id, h.element_id) for h in visual_hits}
                for vh in vis_from_img:
                    if (vh.document_id, vh.element_id) not in seen_v:
                        visual_hits.append(vh)
                        seen_v.add((vh.document_id, vh.element_id))
            if visual_hits:
                for idx, vh in enumerate(visual_hits, 1):
                    vh.rank = idx
                branches["visual"] = visual_hits
                modes_used.append("visual")

        # 5. Element-level RRF (boost exact_id matches slightly)
        fused = rrf_fuse(branches, k=60, weights={"exact_id": 1.35})

        # 6. Rerank text-bearing elements while preserving visual hits
        reranked = self.reranker.rerank(query, fused, top_k=top_k_final)

        # 7. Select attached original figure images (from visual hits or figure-linked hits)
        attached: list[RetrievalHit] = []
        seen_img: set[tuple[str, str]] = set()
        candidates_for_images = [
            h
            for h in (reranked + visual_hits)
            if h.element_type in (ElementType.FIGURE, ElementType.FIGURE_OCR, ElementType.FIGURE_CAPTION)
            and h.source_object_key
        ]
        for h in candidates_for_images:
            fig_key = (h.document_id, h.parent_element_id or h.element_id)
            if fig_key in seen_img:
                continue
            seen_img.add(fig_key)
            attached.append(h)
            if len(attached) >= max_images:
                break

        return RetrievalBundle(
            hits=reranked,
            attached_images=attached,
            branch_counts={k: len(v) for k, v in branches.items()},
            modes_used=modes_used,
        )
