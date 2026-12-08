"""Evaluation des BauBuddy-Agenten mit LangSmith.

Voraussetzungen: ANTHROPIC_API_KEY und LANGSMITH_API_KEY in .env, Beispielprojekt geladen
(`baubuddy ingest data/sample`). Aufruf: `python evals/run_eval.py [--prefix NAME]`.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from langsmith import Client

from baubuddy.service import BauBuddy

DATASET_NAME = "baubuddy-beispielprojekt"
DATASET_FILE = Path(__file__).with_name("dataset.jsonl")


def ensure_dataset(client: Client) -> str:
    rows = [
        json.loads(line) for line in DATASET_FILE.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    if client.has_dataset(dataset_name=DATASET_NAME):
        dataset = client.read_dataset(dataset_name=DATASET_NAME)
        known = {e.inputs["question"] for e in client.list_examples(dataset_id=dataset.id)}
        rows = [r for r in rows if r["question"] not in known]
    else:
        dataset = client.create_dataset(DATASET_NAME, description="Fragen zum Beispielprojekt Haus Lindenweg")
    if rows:
        client.create_examples(
            dataset_id=dataset.id,
            examples=[
                {
                    "inputs": {"question": r["question"]},
                    "outputs": {"must_contain": r["must_contain"], "expected_tool": r["expected_tool"]},
                }
                for r in rows
            ],
        )
    return DATASET_NAME


# ------------------------------------------------------------------ Evaluatoren
def contains_expected(outputs: dict, reference_outputs: dict) -> dict:
    answer = outputs["answer"].lower()
    expected = reference_outputs["must_contain"]
    hits = sum(e.lower() in answer for e in expected)
    return {"key": "contains_expected", "score": hits / len(expected)}


def quotes_verified(outputs: dict) -> dict:
    v = outputs.get("verification") or {}
    if not v.get("quotes"):
        return {"key": "quotes_verified", "score": None, "comment": "keine Zitate"}
    return {"key": "quotes_verified", "score": v["verified"] / v["quotes"]}


def used_expected_tool(outputs: dict, reference_outputs: dict) -> dict:
    expected = reference_outputs.get("expected_tool")
    if not expected:
        return {"key": "used_expected_tool", "score": None}
    return {"key": "used_expected_tool", "score": float(expected in outputs.get("tools", []))}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prefix", default="baubuddy")
    args = parser.parse_args()

    client = Client()
    bot = BauBuddy()
    if not bot.store.documents():
        raise SystemExit("Keine Unterlagen geladen – zuerst `baubuddy ingest data/sample` ausführen.")

    def target(inputs: dict) -> dict:
        return bot.ask(inputs["question"])  # jede Frage in eigenem Thread

    results = client.evaluate(
        target,
        data=ensure_dataset(client),
        evaluators=[contains_expected, quotes_verified, used_expected_tool],
        experiment_prefix=args.prefix,
        metadata={"model": bot.settings.baubuddy_model, "effort": bot.settings.baubuddy_effort},
        max_concurrency=2,
    )
    print(results)


if __name__ == "__main__":
    main()
