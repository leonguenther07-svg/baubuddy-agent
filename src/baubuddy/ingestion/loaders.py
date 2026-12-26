"""Lesen von Projektunterlagen (PDF, Excel, CSV, TXT, MD) in Textabschnitte.

Jeder Abschnitt trägt eine Fundstelle (Seite, Blatt, Zeile), damit der Agent
später präzise zitieren kann.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

SUPPORTED_SUFFIXES = {".pdf", ".xlsx", ".xlsm", ".csv", ".txt", ".md"}

DocType = (
    str  # "leistungsverzeichnis" | "bauzeitenplan" | "protokoll" | "plan" | "baubeschreibung" | "sonstiges"
)


@dataclass
class Section:
    location: str
    text: str


@dataclass
class SourceDocument:
    name: str
    doc_type: DocType
    sections: list[Section] = field(default_factory=list)

    @property
    def full_text(self) -> str:
        return "\n".join(s.text for s in self.sections)

    def to_dict(self) -> dict:
        return {"name": self.name, "doc_type": self.doc_type, "sections": [asdict(s) for s in self.sections]}

    @classmethod
    def from_dict(cls, data: dict) -> SourceDocument:
        return cls(
            name=data["name"], doc_type=data["doc_type"], sections=[Section(**s) for s in data["sections"]]
        )


class UnsupportedFormatError(ValueError):
    pass


_TYPE_RULES: list[tuple[DocType, re.Pattern[str]]] = [
    ("leistungsverzeichnis", re.compile(r"leistungsverzeichnis|\blv\b|ausschreibung", re.I)),
    ("bauzeitenplan", re.compile(r"bauzeitenplan|zeitplan|terminplan|bauablauf", re.I)),
    ("protokoll", re.compile(r"protokoll|besprechung|baubesprechung|jour.?fixe", re.I)),
    ("plan", re.compile(r"plan|grundriss|schnitt|ansicht|detail", re.I)),
    ("baubeschreibung", re.compile(r"baubeschreibung|leistungsbeschreibung", re.I)),
]


def classify(name: str, text: str = "") -> DocType:
    """Ordnet ein Dokument anhand von Dateiname und Inhalt einem Typ zu."""
    stem = Path(name).stem.replace("_", " ").replace("-", " ")
    for doc_type, pattern in _TYPE_RULES:
        if pattern.search(stem):
            return doc_type
    head = text[:2000]
    if re.search(r"^\s*(?:Pos\.?\s*)?\d{2}\.\d{3}", head, re.M):
        return "leistungsverzeichnis"
    if len(re.findall(r"\d\d\.\d\d\.\d{4}\s*(?:bis|;|-|–)\s*\d\d\.\d\d\.\d{4}", head)) >= 3:
        return "bauzeitenplan"
    for doc_type, pattern in _TYPE_RULES:
        if pattern.search(head):
            return doc_type
    return "sonstiges"


def _cell(value: object) -> str:
    # Excel liefert Termine als datetime; die Fachlogik erwartet die deutsche Schreibweise
    return value.strftime("%d.%m.%Y") if isinstance(value, date) else str(value).strip()


def _rows_to_text(rows: list[list[str]]) -> list[str]:
    lines = []
    for row in rows:
        cells = [_cell(c) for c in row if c is not None and str(c).strip()]
        if cells:
            lines.append(";".join(cells))
    return lines


def _table_sections(rows: list[list[str]], prefix: str) -> list[Section]:
    """Tabellen werden zeilenweise abgelegt; die Kopfzeile bleibt als Kontext erhalten."""
    lines = _rows_to_text(rows)
    if not lines:
        return []
    return [Section(location=f"{prefix}Zeile {i + 1}", text=line) for i, line in enumerate(lines)]


def _page_text(page) -> str:
    """Seitentext in Leserichtung. Der Layout-Modus hält Tabellenzeilen zusammen (LV: Position,
    Menge, Einheit); bei gedrehtem Text (Pläne) kann er Text verlieren, dann gilt der einfache Modus."""
    plain = page.extract_text() or ""
    try:
        layout = page.extract_text(extraction_mode="layout") or ""
    except Exception:  # pypdf: einzelne Schriften ohne Metrik
        return plain
    size = [len(re.sub(r"\s", "", t)) for t in (layout, plain)]
    return layout if size[0] >= 0.9 * size[1] else plain


def _without_running_titles(pages: list[list[str]]) -> list[list[str]]:
    """Entfernt Kopf- und Fußzeilen, die sich (bis auf Zahlen) auf den meisten Seiten wiederholen.
    Sie würden sonst jeden Suchtreffer füllen. Die erste Seite behält sie.

    Nur der Seitenrand zählt, und Zeilen, die mit einer Zahl beginnen, bleiben immer: Mengenzeilen
    im LV ("118,00 m3 € €") sehen ohne Zahlen ebenfalls auf jeder Seite gleich aus."""
    if len(pages) < 3:
        return pages

    def running_candidates(lines: list[str]) -> dict[int, str]:
        edge = {*range(min(4, len(lines))), *range(max(0, len(lines) - 2), len(lines))}
        return {i: re.sub(r"\d+", "#", lines[i]) for i in edge if not lines[i][0].isdigit()}

    candidates = [running_candidates(lines) for lines in pages]
    count = Counter(k for c in candidates for k in set(c.values()))
    running = {k for k, n in count.items() if n >= max(3, 0.6 * len(pages))}
    return [pages[0]] + [
        [x for i, x in enumerate(lines) if c.get(i) not in running]
        for lines, c in zip(pages[1:], candidates[1:], strict=True)
    ]


# Punkt einer Protokolltabelle: "12.02  Text  Zuständig  Termin  Status"
PROTOCOL_ROW = re.compile(
    r"^(\d{1,3}\.\d{1,2})\s{2,}(.+?)\s{2,}(\S.*?)\s{2,}(\d{1,2}\.\d{1,2}\.\d{4}|KW\s?\d+|laufend|sofort|-|–)"
    r"\s{2,}(offen|in Arbeit|erledigt|Info)$",
    re.I,
)


def _join_wrapped_rows(text: str) -> str:
    """Bricht der Text einer Protokollzeile um, stünden Zuständigkeit und Termin sonst mitten im
    Satz. Folgezeilen (einspaltig) wandern deshalb zurück in die Textspalte ihres Punkts."""
    rows: list[str] = []
    in_table = False
    for line in text.splitlines():
        if PROTOCOL_ROW.match(line):
            in_table = True
        elif in_table and "  " not in line:
            number, body, *rest = PROTOCOL_ROW.match(rows[-1]).groups()
            if not body.endswith("."):  # sonst ist der Punkt fertig und es folgt normaler Text
                rows[-1] = "  ".join([number, f"{body} {line}", *rest])
                continue
            in_table = False
        else:
            in_table = False
        rows.append(line)
    return "\n".join(rows)


def _load_pdf(data: bytes) -> list[Section]:
    from pypdf import PdfReader

    pages = [
        # Spaltenabstände auf zwei Leerzeichen kürzen: genug, um Spalten zu erkennen
        [re.sub(r"\s{2,}", "  ", x.strip()) for x in _page_text(p).splitlines() if x.strip()]
        for p in PdfReader(io.BytesIO(data)).pages
    ]
    return [
        Section(location=f"Seite {number}", text="\n".join(lines))
        for number, lines in enumerate(_without_running_titles(pages), start=1)
        if lines
    ]


def _load_excel(data: bytes) -> list[Section]:
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    sections: list[Section] = []
    for sheet in workbook.worksheets:
        rows = [list(r) for r in sheet.iter_rows(values_only=True)]
        sections.extend(_table_sections(rows, prefix=f"Blatt {sheet.title}, "))
    return sections


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _load_csv(data: bytes) -> list[Section]:
    text = _decode(data)
    try:
        dialect = csv.Sniffer().sniff(text[:2048], delimiters=";,\t")
    except csv.Error:
        dialect = csv.excel
        dialect.delimiter = ";"  # type: ignore[misc]
    rows = list(csv.reader(io.StringIO(text), dialect))
    return _table_sections(rows, prefix="")


def _load_text(data: bytes) -> list[Section]:
    text = _decode(data)
    return [
        Section(location=f"Zeile {i + 1}", text=line.strip())
        for i, line in enumerate(text.splitlines())
        if line.strip()
    ]


def load_bytes(name: str, data: bytes) -> SourceDocument:
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        sections = _load_pdf(data)
    elif suffix in {".xlsx", ".xlsm"}:
        sections = _load_excel(data)
    elif suffix == ".csv":
        sections = _load_csv(data)
    elif suffix in {".txt", ".md"}:
        sections = _load_text(data)
    else:
        raise UnsupportedFormatError(
            f"Format {suffix or '(ohne Endung)'} wird nicht unterstützt. "
            f"Erlaubt: {', '.join(sorted(SUPPORTED_SUFFIXES))}"
        )
    if not sections:
        raise ValueError(f"{name}: kein lesbarer Text gefunden (gescanntes PDF?).")
    doc = SourceDocument(name=name, doc_type="sonstiges", sections=sections)
    doc.doc_type = classify(name, doc.full_text)
    if doc.doc_type == "protokoll":
        for section in doc.sections:
            section.text = _join_wrapped_rows(section.text)
    return doc


def load_path(path: str | Path) -> SourceDocument:
    path = Path(path)
    return load_bytes(path.name, path.read_bytes())
