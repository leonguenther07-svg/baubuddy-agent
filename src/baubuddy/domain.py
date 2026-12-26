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
    details: list[str] = field(default_factory=list)  # Langtext (nur bei mehrzeiligen LVs)


_LV_RE = re.compile(r"^(?:Pos(?:ition)?\.?\s*)?(\d{1,2}\.\d{2,3}(?:\.\d{1,4})?)\s*[;:,\s]\s*(.+)$")
_QTY_RE = re.compile(r"[;,]\s*(\d+(?:[.,]\d+)?)\s*[;\s]\s*(m2|m²|m3|m³|m|t|kg|Stück|Stk\.?|psch|St)\s*$")


# Ausschreibungs-LV (PDF): "5.2.7.  Kurztext", darunter Langtext, dann Zeile "38,00  m2  €  €"
_LV_HEAD_RE = re.compile(r"^(?!\d{1,2}\.\d{1,2}\.\d{4}\b)(\d{1,2}(?:\.\d{1,4}){1,4})\.?\s+(\S.*)$")
_NUMBER = r"(\d{1,3}(?:\.\d{3})*(?:,\d{1,3})?|\d+(?:,\d{1,3})?)"
_LV_AMOUNT_RE = re.compile(
    # Mit Preisspalten ist jede kurze Einheit eindeutig (auch "StWo", "to"), sonst nur bekannte
    rf"^{_NUMBER}\s+(?:([A-Za-z]{{1,5}}[23²³]?)\.?\s+(?:€|EUR|[._…]{{3,}}).*"
    r"|(m2|m²|m3|m³|m|cm|t|kg|Stück|Stk|Stck|St|psch|h|Std|Wo|Mt)\.?)$"
)
_LV_BREAK_RE = re.compile(r"^(?:Summe|Titel|Untertitel|Los|Zusammenstellung)\b")


def _tabular_position(line: Line) -> LVPosition | None:
    m = _LV_RE.match(line.text)
    if not m:
        return None
    body = m.group(2).strip()
    qty = _QTY_RE.search(body)
    if qty:
        body = body[: qty.start()].strip(" ;,")
    return LVPosition(
        position=m.group(1),
        text=body.replace(";", ", "),
        quantity=qty.group(1) if qty else None,
        unit=qty.group(2) if qty else None,
        line=line,
    )


def lv_positions(docs: list[SourceDocument]) -> list[LVPosition]:
    """LV-Positionen aus Tabellen (eine Zeile je Position) und aus Ausschreibungs-LVs, in denen
    Kurztext, Langtext und Menge untereinander stehen. Bei letzteren zählt nur, was eine Menge
    hat – sonst würden nummerierte Überschriften und Vorbemerkungen als Positionen gelten."""
    result = []
    for doc in docs:
        if doc.doc_type != "leistungsverzeichnis":
            continue
        current: LVPosition | None = None
        for _, line in iter_lines([doc]):
            if ";" in line.text:
                if found := _tabular_position(line):
                    result.append(found)
                continue
            amount = _LV_AMOUNT_RE.match(line.text)
            head = None if amount else _LV_HEAD_RE.match(line.text)
            if head:
                current = LVPosition(head.group(1), head.group(2).strip(), None, None, line)
            elif current and amount:
                current.quantity, current.unit = amount[1], amount[2] or amount[3]
                result.append(current)
                current = None
            elif _LV_BREAK_RE.match(line.text):
                current = None
            elif current:
                current.details.append(line.text)
            elif found := (_tabular_position(line) if _QTY_RE.search(line.text) else None):
                result.append(found)
    return result


# --------------------------------------------------------------------------- Termine
@dataclass
class ScheduleTask:
    name: str
    start: date
    end: date
    line: Line
    reported_changes: list[ReportedChange] = field(default_factory=list)  # neueste zuletzt
    number: str | None = None
    predecessors: list[str] = field(default_factory=list)

    @property
    def current_end(self) -> date:
        """Zuletzt gemeldetes Ende (sonst Soll-Ende)."""
        ends = [c.new_end for c in self.reported_changes if c.new_end]
        return ends[-1] if ends else self.end


@dataclass
class ReportedChange:
    task: str
    new_end: date | None
    new_start: date | None
    protocol_date: date | None
    line: Line


_TASK_RE = re.compile(rf"^(.+?)[\s;,:]+({DATE})\s*(?:bis|;|-|–)\s*({DATE})")


_DATE_CELL_RE = re.compile(rf"^{DATE}$")


def _table_task(line: Line) -> ScheduleTask | None:
    """Terminplan-Tabelle mit Nummer und Vorgängern: Nr;Vorgang;Dauer;Start;Ende;Vorgänger."""
    cells = [c.strip() for c in line.text.split(";")]
    dates = [i for i, c in enumerate(cells) if _DATE_CELL_RE.match(c)]
    if len(dates) < 2 or not re.fullmatch(r"\d{1,4}", cells[0]):
        return None
    name = next((c for c in cells[1 : dates[0]] if re.search(r"[A-Za-zÄÖÜäöü]{2}", c)), None)
    if not name:
        return None
    rest = cells[dates[1] + 1 :]
    linked = rest[0] if rest and re.fullmatch(r"\d{1,4}(?:\s*,\s*\d{1,4})*", rest[0]) else ""
    return ScheduleTask(
        name,
        parse_date(cells[dates[0]]),
        parse_date(cells[dates[1]]),
        line,
        number=cells[0],
        predecessors=re.findall(r"\d+", linked),
    )


def schedule_tasks(docs: list[SourceDocument]) -> list[ScheduleTask]:
    tasks = []
    for doc, line in iter_lines(docs):
        if doc.doc_type != "bauzeitenplan":
            continue
        if numbered := _table_task(line):
            tasks.append(numbered)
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
        for line in _protocol_lines(doc):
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
    return sorted(result, key=lambda c: c.protocol_date or date.min)


@dataclass
class Conflict:
    predecessor: ScheduleTask
    successor: ScheduleTask
    overlap_days: int


def schedule_conflicts(tasks: list[ScheduleTask]) -> list[Conflict]:
    """Gemeldetes Ende eines Vorgangs liegt am/nach dem Soll-Start eines Folgevorgangs.
    Nennt der Terminplan Vorgänger, gelten nur diese Verknüpfungen – sonst jeder später beginnende
    Vorgang, was bei vielen parallelen Gewerken falschen Alarm gäbe."""
    ordered = sorted(tasks, key=lambda t: t.start)
    linked = any(t.predecessors for t in tasks)
    conflicts = []
    for i, task in enumerate(ordered):
        if not task.reported_changes:
            continue
        for succ in ordered[i + 1 :]:
            if linked and task.number not in succ.predecessors:
                continue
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
    status: str = "offen"


# Protokolltabelle: "12.02  Text  Zuständig  Termin  Status"; Folgezeilen gehören zum Text
_POINT_RE = re.compile(
    rf"^(\d{{1,3}}\.\d{{1,2}})\s{{2,}}(.+?)\s{{2,}}(\S.*?)\s{{2,}}({DATE}|KW\s?\d+|laufend|sofort|-|–)"
    r"\s{2,}(offen|in Arbeit|erledigt|Info)$",
    re.I,
)


@dataclass
class ProtocolPoint:
    number: str
    text: str
    responsible: str
    due: str
    status: str
    line: Line


def _protocol_table(doc: SourceDocument) -> list[ProtocolPoint]:
    points: list[ProtocolPoint] = []
    page = None
    for _, line in iter_lines([doc]):
        if m := _POINT_RE.match(line.text):
            points.append(ProtocolPoint(*m.groups(), line))
            page = line.location
        elif points and line.location == page and "  " not in line.text:
            points[-1].text += " " + line.text
            points[-1].line = Line(line.source, page, points[-1].line.text + " " + line.text)
        else:
            page = None  # Überschrift, Tabellenkopf oder neue Seite beendet den Punkt
    return points


def _protocol_lines(doc: SourceDocument) -> list[Line]:
    """Zeilen eines Protokolls; Tabellenpunkte als eine zusammengefasste Zeile."""
    points = _protocol_table(doc)
    if points:
        return [Line(p.line.source, f"{p.line.location}, Punkt {p.number}", p.text) for p in points]
    return [line for _, line in iter_lines([doc])]


def _latest_points(docs: list[SourceDocument]) -> list[tuple[date | None, ProtocolPoint]]:
    """Fortgeschriebene Protokolle: Je Punktnummer gilt der Stand aus dem neuesten Protokoll."""
    latest: dict[str, tuple[date | None, ProtocolPoint]] = {}
    protocols = [d for d in docs if d.doc_type == "protokoll"]
    for doc in sorted(protocols, key=lambda d: _protocol_date(d) or date.min):
        for point in _protocol_table(doc):
            latest[point.number] = (_protocol_date(doc), point)
    return list(latest.values())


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
    result = [
        OpenPoint(
            topic=f"{p.number} {p.text.split(':')[0]}" if ":" in p.text else p.number,
            description=p.text,
            responsible=p.responsible,
            due=None if p.due in "-–" else p.due,
            protocol_date=pdate,
            line=Line(p.line.source, f"{p.line.location}, Punkt {p.number}", p.text),
            status=p.status.lower(),
        )
        for pdate, p in _latest_points(docs)
        if p.status.lower() in {"offen", "in arbeit"}
    ]
    for doc in docs:
        if doc.doc_type != "protokoll" or _protocol_table(doc):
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
