# Three-Way Reranker Comparison

Test triples evaluated: 112 (document-level split).

| Configuration | Recall@5 | nDCG@5 | MRR@10 |
|---|---:|---:|---:|
| `no_reranker` | 1.0 | 0.6309 | 0.5 |

> Note: executed with `--offline` (PassThrough baseline only). Pass `--live-models` to download/run BGE-reranker and fine-tuned checkpoint.