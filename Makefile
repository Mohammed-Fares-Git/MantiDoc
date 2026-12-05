.PHONY: infra-up infra-down test lint typecheck api ui mcp ingest eval demo

infra-up:
	docker compose up -d postgres qdrant minio minio-init mlflow

infra-down:
	docker compose down

test:
	pytest -q

lint:
	ruff check src mcp_server eval training tests

typecheck:
	mypy src mcp_server

api:
	uvicorn maintidoc.api.app:app --host 0.0.0.0 --port 8000 --reload

mcp:
	uvicorn mcp_server.server:app --host 0.0.0.0 --port 8001 --reload

ui:
	streamlit run src/maintidoc/ui/app.py --server.port 8501

ingest:
	python -m maintidoc.ingestion.cli --manifest corpus/manifests/SAN-MAN-001.yaml

eval:
	python -m eval.run_eval --dataset eval/datasets/scenarios.jsonl

demo:
	python -m scripts.run_demo
