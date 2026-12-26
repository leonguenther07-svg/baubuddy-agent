"""Werkzeuge (Tools) des BauBuddy-Agenten.

Jedes Tool liefert Klartext mit wörtlichen Quellzeilen und Fundstellen zurück,
damit das Modell belegt antworten kann und der Verifikationsknoten die Zitate
prüfen kann.
"""

from __future__ import annotations

from collections import Counter
from typing import Literal

from langchain_core.tools import BaseTool, tool

from baubuddy.domain import fmt, lv_positions, open_points, schedule_conflicts, schedule_tasks
from baubuddy.store import DocumentStore, SearchHit

DocTypeFilter = Literal[
    "leistungsverzeichnis", "bauzeitenplan", "protokoll", "plan", "baubeschreibung", "sonstiges"
]

NO_DOCS = "Es sind keine Unterlagen geladen. Bitte zuerst Dokumente hochladen."


def _quote(text: str, citation: str) -> str:
    return f'Auszug: "{text}" ({citation})'


def _with_locations(store: DocumentStore, hit: SearchHit) -> str:
    """Stellt jeder Zeile eines Treffers ihre Fundstelle voran. Ein Treffer umfasst mehrere
    Zeilen ("Zeile 1–12"); ohne Angabe je Zeile müsste das Modell selbst zählen."""
    doc = store.get(hit.source)
    sections = doc.sections if doc else []
    count = Counter(s.text for s in sections)
    location = {s.text: s.location for s in sections if count[s.text] == 1}
    return "\n".join(f"[{location[t]}] {t}" if t in location else t for t in hit.text.splitlines())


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
    def search_documents(query: str, doc_type: DocTypeFilter | None = None, k: int = 6) -> str:
        """Semantische Volltextsuche (Vektordatenbank) in allen Projektunterlagen.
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
        `position`: Positionsnummer wie "02.003" (auch Präfix "02." für einen Titel).
        `keyword`: Stichwort im Kurztext, z. B. "Bodenplatte", "C25/30", "Fenster".
        Ohne Argumente: alle Positionen. Liefert Position, Text, Menge und Einheit."""
        positions = lv_positions(store.documents())
        if not positions:
            return "Kein Leistungsverzeichnis mit erkennbaren Positionen geladen."
        if position:
            positions = [p for p in positions if p.position.startswith(position.strip())]
        if keyword:
            kw = keyword.lower()
            positions = [p for p in positions if kw in p.text.lower()]
        if not positions:
            return "Keine passende LV-Position gefunden."
        return "\n".join(
            f"Pos. {p.position}: {p.text}"
            + (f" | Menge: {p.quantity} {p.unit}" if p.quantity else "")
            + f"\n  {_quote(p.line.text, p.line.citation)}"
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
        Zuständigkeit, Frist und Quelle. Für Fragen nach offenen Punkten, To-dos,
        ungeklärten Themen."""
        points = open_points(store.documents())
        if not points:
            return "In den Protokollen ist kein offener Punkt belegt."
        return "\n".join(
            f"- Thema: {p.topic} | Punkt: {p.description} | Zuständig: {p.responsible or 'nicht belegt'}"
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
