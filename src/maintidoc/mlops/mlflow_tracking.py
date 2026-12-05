"""MLflow experiment, metric, and artifact tracking wrapper."""

from __future__ import annotations

from typing import Any

from maintidoc.config import Settings


def log_eval_run_to_mlflow(
    settings: Settings,
    run_name: str,
    params: dict[str, Any],
    metrics: dict[str, float],
    artifact_paths: list[str] | None = None,
) -> bool:
    """Log evaluation metrics and version metadata to MLflow if tracking server is reachable."""
    try:
        import mlflow

        mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
        mlflow.set_experiment(settings.mlflow_experiment_name)
        with mlflow.start_run(run_name=run_name):
            mlflow.log_params(params)
            mlflow.log_metrics({k: float(v) for k, v in metrics.items() if isinstance(v, (int, float))})
            for path in artifact_paths or []:
                mlflow.log_artifact(path)
        return True
    except Exception:
        return False
