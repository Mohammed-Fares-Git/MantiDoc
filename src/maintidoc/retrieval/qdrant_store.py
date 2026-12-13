"""Qdrant VectorStore implementation with pre-retrieval ACL filtering and hybrid dense+sparse search."""

from __future__ import annotations

import uuid
from typing import Any

from qdrant_client import QdrantClient, models

from maintidoc.core.models import ElementRecord, ElementType, RetrievalHit


def _point_uuid(document_id: str, element_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"maintidoc:{document_id}:{element_id}"))


def _collect_exact_ids(el: ElementRecord) -> list[str]:
    ids: list[str] = [el.element_id]
    if el.figure_id:
        ids.append(el.figure_id)
    if el.parent_element_id:
        ids.append(el.parent_element_id)
    logical_tab = (el.metadata or {}).get("logical_table_id")
    if logical_tab:
        ids.append(str(logical_tab))
    entities = (el.metadata or {}).get("entities", {})
    for vals in entities.values():
        if isinstance(vals, list):
            ids.extend(str(v) for v in vals)
    return sorted({i.upper() for i in ids if i})


class QdrantVectorStore:
    """Qdrant-backed VectorStore supporting server or in-memory execution."""

    def __init__(
        self,
        url: str = "http://localhost:6333",
        api_key: str = "",
        in_memory: bool = False,
        text_collection: str = "text_elements",
        visual_collection: str = "visual_elements",
    ) -> None:
        self.text_collection = text_collection
        self.visual_collection = visual_collection
        self._in_memory = in_memory
        if in_memory:
            self.client = QdrantClient(location=":memory:")
        else:
            self.client = QdrantClient(
                url=url,
                api_key=api_key or None,
                check_compatibility=False,
            )
        self._collections_ready = False

    def ensure_collections(self, text_dim: int, visual_dim: int) -> None:
        if self._collections_ready:
            return
        existing = {c.name for c in self.client.get_collections().collections}

        if self.text_collection not in existing:
            self.client.create_collection(
                collection_name=self.text_collection,
                vectors_config={
                    "dense": models.VectorParams(size=text_dim, distance=models.Distance.COSINE)
                },
                sparse_vectors_config={
                    "sparse": models.SparseVectorParams()
                },
            )
            if not self._in_memory:
                for field_name in ("allowed_groups", "document_id", "equipment_family", "exact_ids"):
                    self.client.create_payload_index(
                        collection_name=self.text_collection,
                        field_name=field_name,
                        field_schema=models.PayloadSchemaType.KEYWORD,
                    )
                self.client.create_payload_index(
                    collection_name=self.text_collection,
                    field_name="active",
                    field_schema=models.PayloadSchemaType.BOOL,
                )

        if self.visual_collection not in existing:
            self.client.create_collection(
                collection_name=self.visual_collection,
                vectors_config=models.VectorParams(
                    size=visual_dim, distance=models.Distance.COSINE
                ),
            )
            if not self._in_memory:
                for field_name in ("allowed_groups", "document_id", "equipment_family", "exact_ids"):
                    self.client.create_payload_index(
                        collection_name=self.visual_collection,
                        field_name=field_name,
                        field_schema=models.PayloadSchemaType.KEYWORD,
                    )
                self.client.create_payload_index(
                    collection_name=self.visual_collection,
                    field_name="active",
                    field_schema=models.PayloadSchemaType.BOOL,
                )

        self._collections_ready = True

    def _build_acl_filter(
        self,
        user_groups: list[str],
        equipment_family: str | None = None,
        extra_must: list[models.Condition] | None = None,
    ) -> models.Filter:
        must: list[models.Condition] = [
            models.FieldCondition(key="active", match=models.MatchValue(value=True)),
            models.FieldCondition(
                key="allowed_groups",
                match=models.MatchAny(any=list(user_groups)),
            ),
        ]
        if equipment_family:
            must.append(
                models.FieldCondition(
                    key="equipment_family",
                    match=models.MatchValue(value=equipment_family),
                )
            )
        if extra_must:
            must.extend(extra_must)
        return models.Filter(must=must)

    def _to_payload(self, el: ElementRecord) -> dict[str, Any]:
        return {
            "element_id": el.element_id,
            "element_type": el.element_type.value,
            "document_id": el.document_id,
            "revision": el.revision,
            "document_sha256": el.document_sha256,
            "page": el.page,
            "bbox": el.bbox,
            "equipment_family": el.equipment_family,
            "equipment_ids": el.equipment_ids,
            "allowed_groups": el.allowed_groups,
            "source_object_key": el.source_object_key,
            "corpus_version": el.corpus_version,
            "index_version": el.index_version,
            "text": el.text or "",
            "figure_id": el.figure_id,
            "parent_element_id": el.parent_element_id,
            "exact_ids": _collect_exact_ids(el),
            "active": bool((el.metadata or {}).get("active", True)),
            "metadata": el.metadata or {},
        }

    def upsert_text_elements(
        self,
        elements: list[ElementRecord],
        dense_vectors: list[list[float]],
        sparse_vectors: list[dict[int, float]],
    ) -> int:
        if not elements:
            return 0
        points: list[models.PointStruct] = []
        for el, d_vec, s_vec in zip(elements, dense_vectors, sparse_vectors, strict=True):
            sparse_struct = models.SparseVector(
                indices=list(s_vec.keys()),
                values=list(s_vec.values()),
            )
            points.append(
                models.PointStruct(
                    id=_point_uuid(el.document_id, el.element_id),
                    vector={"dense": d_vec, "sparse": sparse_struct},
                    payload=self._to_payload(el),
                )
            )
        self.client.upsert(collection_name=self.text_collection, points=points, wait=True)
        return len(points)

    def upsert_visual_elements(
        self,
        elements: list[ElementRecord],
        vectors: list[list[float]],
    ) -> int:
        if not elements:
            return 0
        points: list[models.PointStruct] = []
        for el, vec in zip(elements, vectors, strict=True):
            points.append(
                models.PointStruct(
                    id=_point_uuid(el.document_id, el.element_id),
                    vector=vec,
                    payload=self._to_payload(el),
                )
            )
        self.client.upsert(collection_name=self.visual_collection, points=points, wait=True)
        return len(points)

    def delete_by_document(self, document_id: str) -> None:
        existing = {c.name for c in self.client.get_collections().collections}
        flt = models.Filter(
            must=[models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id))]
        )
        for col in (self.text_collection, self.visual_collection):
            if col in existing:
                self.client.delete(
                    collection_name=col,
                    points_selector=models.FilterSelector(filter=flt),
                    wait=True,
                )

    def update_document_acl(
        self, document_id: str, allowed_groups: list[str], active: bool
    ) -> None:
        existing = {c.name for c in self.client.get_collections().collections}
        flt = models.Filter(
            must=[models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id))]
        )
        for col in (self.text_collection, self.visual_collection):
            if col in existing:
                self.client.set_payload(
                    collection_name=col,
                    payload={"allowed_groups": allowed_groups, "active": active},
                    points=flt,
                    wait=True,
                )

    def _payload_to_hit(
        self, payload: dict[str, Any], score: float, rank: int, branch: str
    ) -> RetrievalHit:
        return RetrievalHit(
            element_id=str(payload["element_id"]),
            document_id=str(payload["document_id"]),
            revision=str(payload["revision"]),
            page=int(payload["page"]),
            element_type=ElementType(payload["element_type"]),
            score=float(score),
            rank=rank,
            source_branch=branch,
            text=payload.get("text") or None,
            figure_id=payload.get("figure_id"),
            source_object_key=str(payload.get("source_object_key", "")),
            equipment_family=str(payload.get("equipment_family", "")),
            allowed_groups=list(payload.get("allowed_groups", [])),
            parent_element_id=payload.get("parent_element_id"),
            metadata=dict(payload.get("metadata", {})),
        )

    def search_text_dense(
        self,
        query_vector: list[float],
        user_groups: list[str],
        top_k: int = 10,
        equipment_family: str | None = None,
    ) -> list[RetrievalHit]:
        if not user_groups:
            return []
        flt = self._build_acl_filter(user_groups, equipment_family)
        res = self.client.query_points(
            collection_name=self.text_collection,
            query=query_vector,
            using="dense",
            query_filter=flt,
            limit=top_k,
            with_payload=True,
        )
        return [
            self._payload_to_hit(pt.payload or {}, pt.score, rank, "dense")
            for rank, pt in enumerate(res.points, 1)
            if pt.payload
        ]

    def search_text_sparse(
        self,
        sparse_vector: dict[int, float],
        user_groups: list[str],
        top_k: int = 10,
        equipment_family: str | None = None,
    ) -> list[RetrievalHit]:
        if not user_groups or not sparse_vector:
            return []
        flt = self._build_acl_filter(user_groups, equipment_family)
        q_sparse = models.SparseVector(
            indices=list(sparse_vector.keys()),
            values=list(sparse_vector.values()),
        )
        res = self.client.query_points(
            collection_name=self.text_collection,
            query=q_sparse,
            using="sparse",
            query_filter=flt,
            limit=top_k,
            with_payload=True,
        )
        return [
            self._payload_to_hit(pt.payload or {}, pt.score, rank, "sparse")
            for rank, pt in enumerate(res.points, 1)
            if pt.payload
        ]

    def search_visual(
        self,
        query_vector: list[float],
        user_groups: list[str],
        top_k: int = 6,
        equipment_family: str | None = None,
    ) -> list[RetrievalHit]:
        if not user_groups:
            return []
        flt = self._build_acl_filter(user_groups, equipment_family)
        res = self.client.query_points(
            collection_name=self.visual_collection,
            query=query_vector,
            query_filter=flt,
            limit=top_k,
            with_payload=True,
        )
        return [
            self._payload_to_hit(pt.payload or {}, pt.score, rank, "visual")
            for rank, pt in enumerate(res.points, 1)
            if pt.payload
        ]

    def lookup_exact_id(
        self,
        identifier: str,
        user_groups: list[str],
        top_k: int = 8,
    ) -> list[RetrievalHit]:
        if not user_groups:
            return []
        flt = self._build_acl_filter(
            user_groups,
            extra_must=[
                models.FieldCondition(
                    key="exact_ids",
                    match=models.MatchValue(value=identifier.upper()),
                )
            ],
        )
        hits: list[RetrievalHit] = []
        seen: set[tuple[str, str]] = set()
        for col in (self.text_collection, self.visual_collection):
            points, _ = self.client.scroll(
                collection_name=col,
                scroll_filter=flt,
                limit=top_k,
                with_payload=True,
            )
            for pt in points:
                if not pt.payload:
                    continue
                key = (str(pt.payload["document_id"]), str(pt.payload["element_id"]))
                if key in seen:
                    continue
                seen.add(key)
                hits.append(self._payload_to_hit(pt.payload, 1.0, len(hits) + 1, "exact_id"))
        return hits[:top_k]

    def health_check(self) -> bool:
        try:
            self.client.get_collections()
            return True
        except Exception:
            return False
