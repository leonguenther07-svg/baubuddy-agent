"""Werkzeuge (Tools) des BauBuddy-Agenten.

Jedes Tool liefert Klartext mit wörtlichen Quellzeilen und Fundstellen zurück,
damit das Modell belegt antworten kann und der Verifikationsknoten die Zitate
prüfen kann.
"""

from __future__ import annotations

from collections import Counter
from typing import Literal

from langchain_core.tools import BaseTool, tool

from baubuddy.domain import LVPosition, fmt, lv_positions, open_points, schedule_conflicts, schedule_tasks
from baubuddy.store import DocumentStore, SearchHit

DocTypeFilter = Literal[
    "leistungsverzeichnis", "bauzeitenplan", "protokoll", "plan", "baubeschreibung", "sonstiges"
]

MAX_LONG_TEXTS = 6  # darüber nur Kurztexte, damit die Antwort des Tools übersichtlich bleibt
NO_DOCS = "Es sind keine Unterlagen geladen. Bitte zuerst Dokumente hochladen."


def _quote(text: str, citation: str) -> str:
    return f'Auszug: "{text}" ({citation})'


def _separate_quantity(p: LVPosition) -> str:
    return f" … {p.quantity} {p.unit}" if p.quantity and p.quantity not in p.line.text else ""


def _with_locations(store: DocumentStore, hit: SearchHit) -> str:
    """Stellt jeder Zeile eines Treffers ihre Fundstelle voran. Ein Treffer umfasst mehrere
    Zeilen ("Zeile 1–12"); ohne Angabe je Zeile müsste das Modell selbst zählen."""
    doc = store.get(hit.source)
    lines = [(t, s.location) for s in (doc.sections if doc else []) for t in s.text.splitlines()]
    count = Counter(t for t, _ in lines)
    location = {t: loc for t, loc in lines if count[t] == 1}
    out, last = [], None
    for text in hit.text.splitlines():
        here = location.get(text)
        out.append(f"[{here}] {text}" if here and here != last else text)
        last = here or last
    return "\n".join(out)


def build_tools(store: DocumentStore) -> list[BaseTool]:
    @tool
    def list_documents() -> str:
        """Listet alle geladenen Projektunterlagen mit Dokumenttyp und Umfang auf.
        Nutze das zu Beginn, wenn unklar ist, welche Unterlagen es gibt."""
        docs = store.documents()
        if not docs:
            return NO_DOCS
        return "\n".join(f"- {d.name} (Typ: {d.doc_type}, {len(d.sections)} Abschnitte)" for d in docs)

    @tool
    def search_documents(query: str, doc_type: DocTypeFilter | None = None, k: int = 8) -> str:
        """Suche nach Bedeutung und Stichwort in allen Projektunterlagen.
        Für Fragen zu Materialien, Maßen, Räumen, Ausführung, Beteiligten usw.
        `query`: Suchbegriffe oder Frage auf Deutsch. `doc_type`: optional auf einen
        Dokumenttyp einschränken. `k`: Anzahl Treffer (1-12).
        Liefert Textstellen mit Quelle und Fundstelle."""
        if not store.documents():
            return NO_DOCS
        hits = store.search(query, k=max(1, min(k, 12)), doc_type=doc_type)
        if not hits:
            return "Keine Treffer."
        blocks = [
            f"[{i}] Quelle: {h.source} | {h.location} | Typ: {h.doc_type} | Relevanz {h.score}\n{_with_locations(store, h)}"
            for i, h in enumerate(hits, 1)
        ]
        return "\n\n".join(blocks)

    @tool
    def lookup_lv_position(position: str | None = None, keyword: str | None = None) -> str:
        """Exakte Abfrage im Leistungsverzeichnis (LV).
        `position`: Positionsnummer wie "02.003" oder "5.4.12" (auch Präfix "02." für einen Titel).
        `keyword`: Stichwort, z. B. "Bodenplatte", "C25/30", "Fenster"; mehrere Wörter müssen
        alle vorkommen. Ohne Argumente: alle Positionen.
        Liefert Position, Text, Menge und Einheit, bei wenigen Treffern auch den Langtext."""
        positions = lv_positions(store.documents())
        if not positions:
            return "Kein Leistungsverzeichnis mit erkennbaren Positionen geladen."
        if position:
            wanted = position.strip()
            exact = [p for p in positions if p.position == wanted.rstrip(".")]
            positions = exact or [p for p in positions if p.position.startswith(wanted)]
        if keyword:
            words = keyword.lower().split()
            short = [p for p in positions if all(w in p.text.lower() for w in words)]
            positions = short or [
                p for p in positions if all(w in " ".join([p.text, *p.details]).lower() for w in words)
            ]
        if not positions:
            return "Keine passende LV-Position gefunden."
        with_details = len(positions) <= MAX_LONG_TEXTS
        return "\n".join(
            f"Pos. {p.position}"
            + (f", Menge {p.quantity} {p.unit}" if p.quantity else "")
            # Steht die Menge in einer eigenen Zeile (PDF), gehört sie mit ins Zitat
            + f"\n  {_quote(p.line.text + _separate_quantity(p), p.line.citation)}"
            + ("\n  Langtext: " + "\n  ".join(p.details) if with_details and p.details else "")
            for p in positions
        )

    @tool
    def get_schedule(task: str | None = None) -> str:
        """Bauzeitenplan mit Soll-Terminen UND in Protokollen gemeldeten neuen Terminen.
        Immer bei Fragen zu Terminen, Dauer, Beginn, Ende oder Zeitplan verwenden.
        `task`: optional Vorgang filtern (z. B. "Mauerwerk EG")."""
        tasks = schedule_tasks(store.documents())
        if not tasks:
            return "Kein Bauzeitenplan mit erkennbaren Terminen geladen."
        if task:
            tasks = [t for t in tasks if task.lower() in t.name.lower()] or tasks
        out = []
        for t in tasks:
            row = (
                f"- {t.name}: Soll {fmt(t.start)} bis {fmt(t.end)}\n  {_quote(t.line.text, t.line.citation)}"
            )
            for c in t.reported_changes:
                parts = []
                if c.new_start:
                    parts.append(f"neuer Beginn {fmt(c.new_start)}")
                if c.new_end:
                    parts.append(f"neues Ende {fmt(c.new_end)}")
                stand = f", Protokoll vom {fmt(c.protocol_date)}" if c.protocol_date else ""
                row += (
                    f"\n  GEMELDETE ÄNDERUNG: {', '.join(parts)}{stand}"
                    f"\n  {_quote(c.line.text, c.line.citation)}"
                )
            out.append(row)
        return "\n".join(out)

    @tool
    def check_schedule_conflicts() -> str:
        """Prüft, ob in Protokollen gemeldete Verzögerungen mit den Soll-Terminen
        nachfolgender Vorgänge kollidieren. Ergebnis ist eine Schlussfolgerung,
        keine offizielle Terminänderung."""
        tasks = schedule_tasks(store.documents())
        if not tasks:
            return "Kein Bauzeitenplan geladen."
        conflicts = schedule_conflicts(tasks)
        if not conflicts:
            return "Keine Konflikte zwischen gemeldeten Terminänderungen und Folgevorgängen erkannt."
        return "\n".join(
            f"- MÖGLICHER KONFLIKT: {c.predecessor.name} endet laut Meldung am "
            f"{fmt(c.predecessor.current_end)}, {c.successor.name} soll am "
            f"{fmt(c.successor.start)} beginnen ({c.overlap_days} Tag(e) Überschneidung).\n"
            f"  {_quote(c.predecessor.reported_changes[-1].line.text, c.predecessor.reported_changes[-1].line.citation)}\n"
            f"  {_quote(c.successor.line.text, c.successor.line.citation)}"
            for c in conflicts
        )

    @tool
    def list_open_points() -> str:
        """Alle offenen Punkte aus den Besprechungsprotokollen mit Thema,
        Zuständigkeit, Frist und Quelle; bei fortgeschriebenen Protokollen der neueste Stand. Für Fragen nach offenen Punkten, To-dos,
        ungeklärten Themen."""
        points = open_points(store.documents())
        if not points:
            return "In den Protokollen ist kein offener Punkt belegt."
        return "\n".join(
            f"- Thema: {p.topic} | Status: {p.status} | Punkt: {p.description} | Zuständig: {p.responsible or 'nicht belegt'}"
            f" | Frist: {p.due or 'nicht belegt'}"
            + (f" | Protokoll vom {fmt(p.protocol_date)}" if p.protocol_date else "")
            + f"\n  {_quote(p.line.text, p.line.citation)}"
            for p in points
        )

    return [
        list_documents,
        search_documents,
        lookup_lv_position,
        get_schedule,
        check_schedule_conflicts,
        list_open_points,
    ]
