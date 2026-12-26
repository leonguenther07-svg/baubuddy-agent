"""Sternebewertungen der Nutzer (Ziel laut Projektboard: im Schnitt mindestens 4 von 5).

Gespeichert wird lokal als JSON-Zeilen; ist LangSmith aktiv, hängt die Bewertung zusätzlich
am Trace der Antwort und lässt sich dort zusammen mit Prompt und Quellen ansehen.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger("baubuddy.feedback")


class FeedbackStore:
    def __init__(self, path: Path, tracing: bool = False) -> None:
        self.path, self.tracing = path, tracing
        self._lock = threading.Lock()

    def _latest(self) -> dict[str, dict]:
        """Letzte Bewertung je Antwort (wer umentscheidet, zählt nur einmal)."""
        if not self.path.exists():
            return {}
        rows = [json.loads(x) for x in self.path.read_text(encoding="utf-8").splitlines() if x.strip()]
        return {r["run_id"]: r for r in rows}

    def add(self, run_id: str, stars: int, question: str, model: str) -> dict:
        row = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "run_id": run_id,
            "stars": stars,
            "question": question,
            "model": model,
        }
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        if self.tracing:
            self._send_to_langsmith(run_id, stars)
        return self.summary()

    def _send_to_langsmith(self, run_id: str, stars: int) -> None:
        from langsmith import Client

        try:
            Client().create_feedback(run_id, key="sterne", score=stars, stop_after_attempt=1)
        except Exception:  # Bewertung ist lokal gespeichert; LangSmith ist nur die Zugabe
            log.warning("Bewertung konnte nicht an LangSmith gesendet werden", exc_info=True)

    def summary(self) -> dict:
        stars = [r["stars"] for r in self._latest().values()]
        return {"count": len(stars), "average": round(sum(stars) / len(stars), 2) if stars else None}
