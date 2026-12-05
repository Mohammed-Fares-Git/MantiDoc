"""Fine-tune a small multilingual cross-encoder reranker on verified document-split triples."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from training.build_pairs import build_reranker_triples


def train_cross_encoder(
    *,
    base_model: str = "BAAI/bge-reranker-v2-m3",
    data_dir: Path = Path("training/data"),
    output_dir: Path = Path("training/checkpoints/reranker-ft"),
    epochs: int = 1,
    batch_size: int = 16,
    max_train_samples: int = 1200,
) -> Path:
    if not (data_dir / "train.jsonl").exists():
        build_reranker_triples(data_dir)

    from sentence_transformers import CrossEncoder, InputExample
    from torch.utils.data import DataLoader

    train_rows = [
        json.loads(line)
        for line in (data_dir / "train.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ][:max_train_samples]

    examples: list[InputExample] = []
    for r in train_rows:
        examples.append(InputExample(texts=[r["query"], r["positive"]], label=1.0))
        examples.append(InputExample(texts=[r["query"], r["hard_negative"]], label=0.0))

    model = CrossEncoder(base_model, num_labels=1)
    loader = DataLoader(examples, shuffle=True, batch_size=batch_size)
    output_dir.mkdir(parents=True, exist_ok=True)
    model.fit(
        train_dataloader=loader,
        epochs=epochs,
        warmup_steps=max(10, len(loader) // 10),
        output_path=str(output_dir),
        show_progress_bar=True,
    )
    model.save(str(output_dir))
    return output_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Fine-tune MaintiDoc multilingual reranker")
    parser.add_argument("--base-model", default="BAAI/bge-reranker-v2-m3")
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--max-samples", type=int, default=1200)
    args = parser.parse_args()
    out = train_cross_encoder(
        base_model=args.base_model,
        epochs=args.epochs,
        batch_size=args.batch_size,
        max_train_samples=args.max_samples,
    )
    print(f"Saved fine-tuned reranker checkpoint to {out}")


if __name__ == "__main__":
    main()
