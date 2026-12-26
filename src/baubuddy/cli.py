"""Kommandozeile: `baubuddy ingest|ask|chat|docs|clear|serve`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from baubuddy.config import NO_LLM, PROJECT_ROOT, get_settings


def _print_result(result: dict) -> None:
    print(result["answer"])
    v = result.get("verification")
    tools = ", ".join(result.get("tools") or []) or "–"
    print(f"\n[Tools: {tools}]", end="")
    if v:
        print(f" [Zitate geprüft: {v['verified']}/{v['quotes']}]", end="")
        for q in v["unverified"]:
            print(f"\n  ⚠ nicht wörtlich belegt: {q}", end="")
    print()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="baubuddy", description="BauBuddy – Dokumenten-Agent für die Baustelle"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ingest = sub.add_parser("ingest", help="Dateien oder Ordner in die Vektordatenbank laden")
    p_ingest.add_argument("paths", nargs="*", type=Path, help="Dateien/Ordner (Standard: data/sample)")
    sub.add_parser("docs", help="Geladene Unterlagen anzeigen")
    sub.add_parser("clear", help="Alle Unterlagen löschen")
    p_ask = sub.add_parser("ask", help="Eine Frage stellen")
    p_ask.add_argument("question")
    sub.add_parser("chat", help="Interaktiver Chat im Terminal")
    p_serve = sub.add_parser("serve", help="Web-App starten")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)

    if args.cmd == "serve":
        import uvicorn

        uvicorn.run("baubuddy.api.app:app", host=args.host, port=args.port)
        return 0

    from baubuddy.store import DocumentStore

    if args.cmd in {"ingest", "docs", "clear"}:
        store = DocumentStore(get_settings())
        if args.cmd == "ingest":
            for path in args.paths or [PROJECT_ROOT / "data" / "sample"]:
                docs = store.add_directory(path) if path.is_dir() else [store.add_path(path)]
                for d in docs:
                    print(f"✓ {d.name} ({d.doc_type}, {len(d.sections)} Abschnitte)")
            print(f"Vektordatenbank: {store.chunk_count()} Chunks")
        elif args.cmd == "docs":
            for d in store.documents():
                print(f"- {d.name} ({d.doc_type})")
        else:
            store.clear()
            print("Alle Unterlagen gelöscht.")
        return 0

    if not get_settings().llm_configured:
        print(NO_LLM, file=sys.stderr)
        return 1

    from baubuddy.service import BauBuddy

    bot = BauBuddy()
    if args.cmd == "ask":
        _print_result(bot.ask(args.question))
        return 0

    thread = bot.new_thread()
    print("BauBuddy-Chat. Beenden mit Strg+D oder 'exit'.")
    while True:
        try:
            q = input("\n› ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if q.lower() in {"exit", "quit"}:
            return 0
        if q:
            _print_result(bot.ask(q, thread))


if __name__ == "__main__":
    sys.exit(main())
