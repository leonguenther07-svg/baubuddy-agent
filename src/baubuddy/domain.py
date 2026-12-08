"""Deterministische Fachlogik über den Projektunterlagen.

Diese Funktionen extrahieren strukturierte Informationen (LV-Positionen,
Termine, Terminänderungen aus Protokollen, offene Punkte). Die Tools des
Agenten bauen darauf auf; so beruhen Zahlen und Termine nicht auf
Sprachmodell-Raten, sondern auf exakt geparsten Quellzeilen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

from baubuddy.ingestion.loaders import SourceDocument

DATE = r"\d{1,2}\.\d{1,2}\.\d{4}"


def parse_date(value: str) -> date:
    return datetime.strptime(value, "%d.%m.%Y").date()


def fmt(d: date) -> str:
    return d.strftime("%d.%m.%Y")


@dataclass
class Line:
    source: str
    location: str
    text: str

    @property
    def citation(self) -> str:
        return f"{self.source}, {self.location}"


def iter_lines(docs: list[SourceDocument]):
    for doc in docs:
        for section in doc.sections:
            for raw in section.text.splitlines():
                text = raw.strip()
                if text:
                    yield doc, Line(doc.name, section.location, text)


# --------------------------------------------------------------------------- LV
@dataclass
class LVPosition:
    position: str
    text: str
    quantity: str | None
    unit: str | None
    line: Line


_LV_RE = re.compile(r"^(?:Pos(?:ition)?\.?\s*)?(\d{1,2}\.\d{2,3}(?:\.\d{1,4})?)\s*[;:,\s]\s*(.+)$")
_QTY_RE = re.compile(r"[;,]\s*(\d+(?:[.,]\d+)?)\s*[;\s]\s*(m2|m²|m3|m³|m|t|kg|Stück|Stk\.?|psch|St)\s*$")


def lv_positions(docs: list[SourceDocument]) -> list[LVPosition]:
    result = []
    for doc, line in iter_lines(docs):
        if doc.doc_type != "leistungsverzeichnis":
            continue
        m = _LV_RE.match(line.text)
        if not m:
            continue
        body = m.group(2).strip()
        qty = _QTY_RE.search(body)
        if qty:
            body = body[: qty.start()].strip(" ;,")
        result.append(
            LVPosition(
                position=m.group(1),
                text=body.replace(";", ", "),
                quantity=qty.group(1) if qty else None,
                unit=qty.group(2) if qty else None,
                line=line,
            )
        )
    return result


# --------------------------------------------------------------------------- Termine
@dataclass
class ScheduleTask:
    name: str
    start: date
    end: date
    line: Line
    reported_changes: list[ReportedChange] = field(default_factory=list)

    @property
    def current_end(self) -> date:
        """Spätestes gemeldetes Ende (sonst Soll-Ende)."""
        ends = [c.new_end for c in self.reported_changes if c.new_end]
        return max(ends) if ends else self.end


@dataclass
class ReportedChange:
    task: str
    new_end: date | None
    new_start: date | None
    protocol_date: date | None
    line: Line


_TASK_RE = re.compile(rf"^(.+?)[\s;,:]+({DATE})\s*(?:bis|;|-|–)\s*({DATE})")


def schedule_tasks(docs: list[SourceDocument]) -> list[ScheduleTask]:
    tasks = []
    for doc, line in iter_lines(docs):
        if doc.doc_type != "bauzeitenplan":
            continue
        m = _TASK_RE.match(line.text)
        if m:
            name = m.group(1).replace(";", " ").strip()
            tasks.append(ScheduleTask(name, parse_date(m.group(2)), parse_date(m.group(3)), line))
    changes = reported_changes(docs, [t.name for t in tasks])
    for task in tasks:
        task.reported_changes = [c for c in changes if c.task == task.name]
    return tasks


def _protocol_date(doc: SourceDocument) -> date | None:
    m = re.search(rf"Datum:?\s*({DATE})", doc.full_text)
    return parse_date(m.group(1)) if m else None


_NEW_END_RE = re.compile(rf"neue[sr]?\s+(?:Ende|Fertigstellung|Endtermin|Termin)\D{{0,20}}({DATE})", re.I)
_NEW_START_RE = re.compile(rf"neue[sr]?\s+(?:Beginn|Start|Anfang)\D{{0,20}}({DATE})", re.I)


def reported_changes(docs: list[SourceDocument], task_names: list[str]) -> list[ReportedChange]:
    """Terminänderungen, die in Protokollen gemeldet wurden ("neues Ende 11.12.2026")."""
    result = []
    names = sorted(task_names, key=len, reverse=True)  # längster Treffer zuerst
    for doc in docs:
        if doc.doc_type != "protokoll":
            continue
        pdate = _protocol_date(doc)
        for _, line in iter_lines([doc]):
            end, start = _NEW_END_RE.search(line.text), _NEW_START_RE.search(line.text)
            if not (end or start):
                continue
            task = next((n for n in names if n.lower() in line.text.lower()), None)
            if task:
                result.append(
                    ReportedChange(
                        task=task,
                        new_end=parse_date(end.group(1)) if end else None,
                        new_start=parse_date(start.group(1)) if start else None,
                        protocol_date=pdate,
                        line=line,
                    )
                )
    return result


@dataclass
class Conflict:
    predecessor: ScheduleTask
    successor: ScheduleTask
    overlap_days: int


def schedule_conflicts(tasks: list[ScheduleTask]) -> list[Conflict]:
    """Gemeldetes Ende eines Vorgangs liegt am/nach dem Soll-Start des nächsten Vorgangs."""
    ordered = sorted(tasks, key=lambda t: t.start)
    conflicts = []
    for i, task in enumerate(ordered):
        if not task.reported_changes:
            continue
        for succ in ordered[i + 1 :]:
            if succ.start <= task.current_end:
                conflicts.append(Conflict(task, succ, (task.current_end - succ.start).days + 1))
    return conflicts


# --------------------------------------------------------------------------- Offene Punkte
@dataclass
class OpenPoint:
    topic: str
    description: str
    responsible: str | None
    due: str | None
    protocol_date: date | None
    line: Line


_OPEN_RE = re.compile(r"\boffen\b|nicht terminiert|ungeklärt|klärt|zu klären|ausstehend|steht aus", re.I)
_RESP_RE = re.compile(
    r"((?:Frau|Herr)\s+\w+)\s+(?:klärt|prüft|veranlasst|liefert|meldet)|(?:durch|Zuständig(?:keit)?:?)\s+((?:Frau|Herrn?)\s+\w+)"
)
_DUE_RE = re.compile(rf"(?:bis(?: zum)?|Frist:?)\s+({DATE}|KW\s?\d+)")
_TOPIC_RE = re.compile(
    r"Haustür|Fenster\w*|Mauerwerk(?: [EO]G)?|Baustrom|Dach\w*|Decke\w*|Bodenplatte|Heizung|"
    r"Wärmepumpe|Treppe|Estrich|Elektro\w*|Sanitär\w*|Putz|Fliesen\w*|Gerüst"
)


def open_points(docs: list[SourceDocument]) -> list[OpenPoint]:
    result = []
    for doc in docs:
        if doc.doc_type != "protokoll":
            continue
        pdate = _protocol_date(doc)
        for _, line in iter_lines([doc]):
            if not _OPEN_RE.search(line.text):
                continue
            body = re.sub(r"^\d+[.)]\s*", "", line.text)
            topic = _TOPIC_RE.search(body)
            resp = _RESP_RE.search(body)
            due = _DUE_RE.search(body)
            result.append(
                OpenPoint(
                    topic=topic.group(0) if topic else " ".join(body.split()[:3]),
                    description=body,
                    responsible=(resp.group(1) or resp.group(2)) if resp else None,
                    due=due.group(1) if due else None,
                    protocol_date=pdate,
                    line=line,
                )
            )
    return result
