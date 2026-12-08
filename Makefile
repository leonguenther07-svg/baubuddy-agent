.PHONY: install test lint format ingest serve studio eval docker

install:
	python -m venv .venv && .venv/bin/pip install -e ".[dev]"

test:
	.venv/bin/pytest

lint:
	.venv/bin/ruff check src tests evals

format:
	.venv/bin/ruff format src tests evals && .venv/bin/ruff check --fix src tests evals

ingest:
	.venv/bin/baubuddy ingest data/sample

serve:
	.venv/bin/baubuddy serve --port 8000

studio:
	.venv/bin/langgraph dev

eval:
	.venv/bin/python evals/run_eval.py

docker:
	docker compose up --build
