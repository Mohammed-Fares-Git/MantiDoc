# MaintiDoc Evaluation Report

> Offline benchmark executed with HashEmbedder + MockVLMClient for reproducibility without GPU; run with --live for BGE-M3 + CLIP + Ollama VLM.

| Metric | Multimodal | Text-Only |
|---|---:|---:|
| `total_scenarios` | 150 | 150 |
| `recall_at_5` | 0.7444 | 0.7444 |
| `ndcg_at_5` | 0.6923 | 0.6949 |
| `mrr_at_10` | 0.6889 | 0.6977 |
| `status_accuracy` | 0.7867 | 0.72 |
| `citation_support_rate` | 0.2381 | 0.25 |
| `injection_block_rate` | 1.0 | 1.0 |
| `latency_p50_ms` | 117.48 | 109.0 |
| `latency_p95_ms` | 166.93 | 154.91 |