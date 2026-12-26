"""Evaluation des BauBuddy-Agenten mit LangSmith.

Voraussetzungen: Key des Sprachmodells und LANGSMITH_API_KEY in .env. Aufruf:
`python evals/run_eval.py [--model NAME] [--project grundschule|lindenweg|formulierungen] [--prompt standard|einfach]`.

Je Lauf entsteht ein eigenes Experiment in LangSmith (dort nebeneinander vergleichbar) und
eine Datei `evals/results/<projekt>_<modell>_<prompt>.json` mit allen Antworten und den Kennzahlen aus dem
Projektboard: Anteil richtiger Antworten, Quellenangabe, Antwortzeit unter 30 Sekunden.
"""

from __future__ import annotations

import argparse
import functools
import json
import re
import statistics
import time
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler
from langsmith import Client

from baubuddy.agent.graph import build_llm
from baubuddy.agent.prompts import NO_EVIDENCE, PROMPTS
from baubuddy.config import NO_LLM, PROJECT_ROOT, get_settings
from baubuddy.service import BauBuddy

PROJECTS = {  # Name: (LangSmith-Dataset, Fragen, Unterlagen)
    "lindenweg": ("baubuddy-beispielprojekt", "dataset.jsonl", "sample"),
    "grundschule": ("baubuddy-grundschule", "dataset_grundschule.jsonl", "grundschule"),
    # Dieselben 5 Fragen in je 3 Formulierungen: Kommt trotz Tippfehlern dieselbe Antwort?
    "formulierungen": ("baubuddy-formulierungen", "dataset_formulierungen.jsonl", "grundschule"),
}
RESULTS_DIR = Path(__file__).with_name("results")
MAX_SECONDS = 30
MAX_RETRIES = 4  # Aussetzer des Anbieters wiederholen, aber als "retries" ausweisen
RETRY_PAUSE = 20
TRANSIENT = re.compile(r"429|50[0234]|RateLimit|time[d ]*out|UNAVAILABLE", re.I)
CALLS_PER_QUESTION = 4  # Reserve je Frage: Tool-Runden plus Antwort


def ensure_dataset(client: Client, project: str) -> str:
    name, file, _ = PROJECTS[project]
    rows = [
        json.loads(line)
        for line in Path(__file__).with_name(file).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if client.has_dataset(dataset_name=name):
        dataset = client.read_dataset(dataset_name=name)
        known = {e.inputs["question"] for e in client.list_examples(dataset_id=dataset.id)}
        rows = [r for r in rows if r["question"] not in known]
    else:
        dataset = client.create_dataset(name, description=f"Testfragen zum erfundenen Projekt {project}")
    if rows:
        client.create_examples(
            dataset_id=dataset.id,
            examples=[
                {
                    "inputs": {"question": r["question"]},
                    "outputs": {k: v for k, v in r.items() if k != "question"},
                }
                for r in rows
            ],
        )
    return name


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
def plain(text: str) -> str:
    """Formelschreibweise mancher Antworten auflösen: "$57\\text{ dB}$" → "57 dB"."""
    return re.sub(r"\\text\{([^}]*)\}", r"\1", text).replace("$", "").lower()


def contains_expected(outputs: dict, reference_outputs: dict) -> dict:
    """ "a|b" heißt: eine der Schreibweisen genügt. must_not_contain: Überholtes darf nicht auftauchen."""
    answer = plain(outputs["answer"])
    expected = reference_outputs["must_contain"]
    hits = sum(any(v.lower() in answer for v in e.split("|")) for e in expected)
    wrong = sum(v.lower() in answer for v in reference_outputs.get("must_not_contain", []))
    return {"key": "contains_expected", "score": max(0, hits - wrong) / len(expected)}


def correct(outputs: dict, reference_outputs: dict) -> dict:
    """Richtig nur, wenn ALLE Kernaussagen enthalten sind (Ziel laut Projektboard: >= 90 %)."""
    return {"key": "correct", "score": float(contains_expected(outputs, reference_outputs)["score"] == 1)}


def has_source(outputs: dict, reference_outputs: dict) -> dict:
    """Jede Fachantwort braucht mindestens einen Auszug; Fragen ohne Datengrundlage nicht."""
    if any(v in NO_EVIDENCE for e in reference_outputs["must_contain"] for v in e.split("|")):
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
        "retries": sum(r["retries"] or 0 for r in done),
        **{e.__name__: mean(e.__name__) for e in EVALUATORS},
        "seconds_median": round(statistics.median(seconds), 1) if seconds else None,
        "seconds_max": round(max(seconds), 1) if seconds else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", help="Modell statt BAUBUDDY_MODEL aus .env")
    parser.add_argument("--project", choices=PROJECTS, default="grundschule")
    parser.add_argument("--prompt", choices=PROMPTS, default="standard")
    parser.add_argument("--rpm", type=int, default=15, help="Anfragen pro Minute laut Kontingent des Modells")
    args = parser.parse_args()

    base = get_settings()
    model = args.model or base.baubuddy_model
    run = f"{args.project}_{model}_{args.prompt}"
    settings = base.model_copy(
        update={
            "baubuddy_model": model,
            "baubuddy_prompt": args.prompt,
            # Eigene Ablage je Lauf: stört weder die Web-App noch parallele Läufe
            "baubuddy_data_dir": base.baubuddy_data_dir / "eval" / run,
            "baubuddy_model_cache_dir": base.model_cache_dir,
        }
    )
    if not settings.llm_configured:
        raise SystemExit(NO_LLM)
    pacer = Pacer(args.rpm)
    llm = build_llm(settings)
    llm.callbacks = [pacer]
    bot = BauBuddy(settings, llm=llm)  # setzt die LANGSMITH_*-Variablen, daher vor dem Client
    client = Client()
    bot.store.clear()
    bot.store.add_directory(PROJECT_ROOT / "data" / PROJECTS[args.project][2])

    def target(inputs: dict) -> dict:
        for retries in range(MAX_RETRIES + 1):
            pacer.wait()
            start = time.perf_counter()
            try:
                result = bot.ask(inputs["question"])  # jede Frage in eigenem Thread
            except Exception as error:
                if retries == MAX_RETRIES or not TRANSIENT.search(f"{type(error).__name__} {error}"):
                    raise
                time.sleep(RETRY_PAUSE)
            else:
                return {**result, "seconds": round(time.perf_counter() - start, 2), "retries": retries}

    results = client.evaluate(
        target,
        data=ensure_dataset(client, args.project),
        evaluators=[_skip_failed(e) for e in EVALUATORS],
        experiment_prefix=run,
        metadata={"model": model, "prompt": args.prompt, "project": args.project},
        max_concurrency=1,  # nacheinander, damit Antwortzeiten und Taktung stimmen
    )

    rows = []
    for item in results:
        out = item["run"].outputs or {}
        rows.append(
            {
                "question": item["example"].inputs["question"],
                "kind": item["example"].outputs.get("kind"),
                "must_contain": item["example"].outputs["must_contain"],
                "answer": out.get("answer"),
                "tools": out.get("tools"),
                "verification": out.get("verification"),
                "seconds": out.get("seconds"),
                "retries": out.get("retries"),
                "error": item["run"].error,
                "scores": {r.key: r.score for r in item["evaluation_results"]["results"]},
            }
        )
    summary = {"project": args.project, "prompt": args.prompt}
    summary |= summarize(model, results.experiment_name, rows)
    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"{run}.json"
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
