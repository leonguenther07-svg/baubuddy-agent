"""Evaluation des BauBuddy-Agenten mit LangSmith.

Voraussetzungen: Key des Sprachmodells und LANGSMITH_API_KEY in .env, Beispielprojekt geladen
(`baubuddy ingest data/sample`). Aufruf: `python evals/run_eval.py [--model NAME] [--prefix NAME]`.

Je Modell entsteht ein eigenes Experiment in LangSmith (dort nebeneinander vergleichbar) und
eine Datei `evals/results/<modell>.json` mit allen Antworten und den Kennzahlen aus dem
Projektboard: Anteil richtiger Antworten, Quellenangabe, Antwortzeit unter 30 Sekunden.
"""

from __future__ import annotations

import argparse
import functools
import json
import statistics
import time
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler
from langsmith import Client

from baubuddy.agent.graph import build_llm
from baubuddy.agent.prompts import NO_EVIDENCE
from baubuddy.config import NO_LLM, get_settings
from baubuddy.service import BauBuddy

DATASET_NAME = "baubuddy-beispielprojekt"
DATASET_FILE = Path(__file__).with_name("dataset.jsonl")
RESULTS_DIR = Path(__file__).with_name("results")
MAX_SECONDS = 30
CALLS_PER_QUESTION = 4  # Reserve je Frage: Tool-Runden plus Antwort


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


class Pacer(BaseCallbackHandler):
    """Hält das Minutenlimit des Modells ein. Gewartet wird VOR einer Frage und damit
    außerhalb der Zeitmessung – sonst mäße `seconds` das Kontingent statt des Modells."""

    def __init__(self, rpm: int) -> None:
        self.rpm = rpm
        self.calls: list[float] = []

    def on_chat_model_start(self, *args, **kwargs) -> None:
        self.calls.append(time.monotonic())

    def wait(self) -> None:
        while True:
            now = time.monotonic()
            self.calls = [c for c in self.calls if now - c < 61]
            if len(self.calls) + CALLS_PER_QUESTION <= max(self.rpm, CALLS_PER_QUESTION):
                return
            time.sleep(61 - (now - self.calls[0]))


# ------------------------------------------------------------------ Evaluatoren
def contains_expected(outputs: dict, reference_outputs: dict) -> dict:
    answer = outputs["answer"].lower()
    expected = reference_outputs["must_contain"]
    hits = sum(e.lower() in answer for e in expected)
    return {"key": "contains_expected", "score": hits / len(expected)}


def correct(outputs: dict, reference_outputs: dict) -> dict:
    """Richtig nur, wenn ALLE Kernaussagen enthalten sind (Ziel laut Projektboard: >= 90 %)."""
    return {"key": "correct", "score": float(contains_expected(outputs, reference_outputs)["score"] == 1)}


def has_source(outputs: dict, reference_outputs: dict) -> dict:
    """Jede Fachantwort braucht mindestens einen Auszug; Fragen ohne Datengrundlage nicht."""
    if any(e in NO_EVIDENCE for e in reference_outputs["must_contain"]):
        return {"key": "has_source", "score": None, "comment": "Frage ohne Datengrundlage"}
    return {"key": "has_source", "score": float((outputs.get("verification") or {}).get("quotes", 0) > 0)}


def in_time(outputs: dict) -> dict:
    return {"key": "in_time", "score": float(outputs["seconds"] < MAX_SECONDS)}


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


def _skip_failed(evaluator):
    """Läufe ohne Antwort (z. B. Kontingent erschöpft) nicht bewerten statt abzustürzen."""

    @functools.wraps(evaluator)
    def wrapper(outputs: dict, reference_outputs: dict) -> dict:
        if not (outputs or {}).get("answer"):
            return {"key": evaluator.__name__, "score": None, "comment": "keine Antwort"}
        args = (outputs, reference_outputs) if evaluator.__code__.co_argcount == 2 else (outputs,)
        return evaluator(*args)

    del wrapper.__wrapped__  # LangSmith liest die Signatur
    return wrapper


EVALUATORS = [correct, contains_expected, has_source, in_time, quotes_verified, used_expected_tool]


def summarize(model: str, experiment: str, rows: list[dict]) -> dict:
    """Kennzahlen; fehlgeschlagene Läufe (z. B. Kontingent) werden getrennt ausgewiesen."""
    done = [r for r in rows if not r["error"]]
    seconds = [r["seconds"] for r in done]

    def mean(key: str) -> float | None:
        scores = [r["scores"][key] for r in done if r["scores"].get(key) is not None]
        return round(statistics.mean(scores), 3) if scores else None

    return {
        "model": model,
        "experiment": experiment,
        "questions": len(rows),
        "errors": len(rows) - len(done),
        **{e.__name__: mean(e.__name__) for e in EVALUATORS},
        "seconds_median": round(statistics.median(seconds), 1) if seconds else None,
        "seconds_max": round(max(seconds), 1) if seconds else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", help="Modell statt BAUBUDDY_MODEL aus .env")
    parser.add_argument("--prefix", help="Name des Experiments (Standard: baubuddy-<modell>)")
    parser.add_argument("--rpm", type=int, default=15, help="Anfragen pro Minute laut Kontingent des Modells")
    args = parser.parse_args()

    settings = get_settings()
    if args.model:
        settings = settings.model_copy(update={"baubuddy_model": args.model})
    if not settings.llm_configured:
        raise SystemExit(NO_LLM)
    model = settings.baubuddy_model

    pacer = Pacer(args.rpm)
    llm = build_llm(settings)
    llm.callbacks = [pacer]
    bot = BauBuddy(settings, llm=llm)  # setzt die LANGSMITH_*-Variablen, daher vor dem Client
    client = Client()
    if not bot.store.documents():
        raise SystemExit("Keine Unterlagen geladen – zuerst `baubuddy ingest data/sample` ausführen.")

    def target(inputs: dict) -> dict:
        pacer.wait()
        start = time.perf_counter()
        result = bot.ask(inputs["question"])  # jede Frage in eigenem Thread
        return {**result, "seconds": round(time.perf_counter() - start, 2)}

    results = client.evaluate(
        target,
        data=ensure_dataset(client),
        evaluators=[_skip_failed(e) for e in EVALUATORS],
        experiment_prefix=args.prefix or f"baubuddy-{model}",
        metadata={"model": model, "provider": settings.baubuddy_provider},
        max_concurrency=1,  # nacheinander, damit Antwortzeiten und Taktung stimmen
    )

    rows = []
    for item in results:
        out = item["run"].outputs or {}
        rows.append(
            {
                "question": item["example"].inputs["question"],
                "must_contain": item["example"].outputs["must_contain"],
                "answer": out.get("answer"),
                "tools": out.get("tools"),
                "verification": out.get("verification"),
                "seconds": out.get("seconds"),
                "error": item["run"].error,
                "scores": {r.key: r.score for r in item["evaluation_results"]["results"]},
            }
        )
    summary = summarize(model, results.experiment_name, rows)
    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"{model}.json"
    path.write_text(
        json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for r in rows:
        if r["error"] or r["scores"].get("correct") != 1:
            print(f"✗ {r['question']} → {(r['error'] or r['answer'] or '')[:300]!r}")
    print(f"Details: {path}")


if __name__ == "__main__":
    main()
