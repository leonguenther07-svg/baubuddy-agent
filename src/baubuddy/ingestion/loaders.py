"""Lesen von Projektunterlagen (PDF, Excel, CSV, TXT, MD) in Textabschnitte.

Jeder Abschnitt trägt eine Fundstelle (Seite, Blatt, Zeile), damit der Agent
später präzise zitieren kann.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import asdict, dataclass, field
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


def _rows_to_text(rows: list[list[str]]) -> list[str]:
    lines = []
    for row in rows:
        cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
        if cells:
            lines.append(";".join(cells))
    return lines


def _table_sections(rows: list[list[str]], prefix: str) -> list[Section]:
    """Tabellen werden zeilenweise abgelegt; die Kopfzeile bleibt als Kontext erhalten."""
    lines = _rows_to_text(rows)
    if not lines:
        return []
    return [Section(location=f"{prefix}Zeile {i + 1}", text=line) for i, line in enumerate(lines)]


def _load_pdf(data: bytes) -> list[Section]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    sections = []
    for number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            sections.append(Section(location=f"Seite {number}", text=text))
    return sections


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
    return doc


def load_path(path: str | Path) -> SourceDocument:
    path = Path(path)
    return load_bytes(path.name, path.read_bytes())
