"""Zeilenbewusstes Chunking für die Vektordatenbank.

Kurze Abschnitte (Tabellenzeilen, Textzeilen) werden zusammengefasst, lange
Abschnitte (PDF-Seiten) an Zeilengrenzen geteilt. Jeder Chunk behält eine
lesbare Fundstelle, z. B. "Zeile 3–7" oder "Seite 2".
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from baubuddy.ingestion.loaders import Section, SourceDocument


@dataclass
class Chunk:
    id: str
    text: str
    metadata: dict


def _span(first: str, last: str) -> str:
    if first == last:
        return first
    prefix = first.rsplit(" ", 1)[0]
    if last.startswith(prefix + " "):
        return f"{first}–{last.rsplit(' ', 1)[1]}"
    return f"{first} bis {last}"


def _split_long(section: Section, size: int) -> list[Section]:
    if len(section.text) <= size:
        return [section]
    parts, buf = [], ""
    for line in section.text.splitlines():
        if buf and len(buf) + len(line) + 1 > size:
            parts.append(buf)
            buf = ""
        while len(line) > size:  # extrem lange Zeilen hart teilen
            parts.append(line[:size])
            line = line[size:]
        buf = f"{buf}\n{line}" if buf else line
    if buf:
        parts.append(buf)
    return [Section(location=f"{section.location} (Teil {i + 1})", text=p) for i, p in enumerate(parts)]


def chunk_document(doc: SourceDocument, size: int = 900, overlap: int = 150) -> list[Chunk]:
    sections = [part for s in doc.sections for part in _split_long(s, size)]
    header = ""
    if doc.sections and doc.doc_type in {"leistungsverzeichnis", "bauzeitenplan"}:
        first = doc.sections[0].text
        if ";" in first and "\n" not in first:  # Tabellenkopf als Kontext in jeden Chunk
            header = first  # nicht bei PDFs: dort wäre das die ganze erste Seite

    chunks: list[Chunk] = []
    start = 0
    while start < len(sections):
        end, length = start, 0
        while end < len(sections) and (end == start or length + len(sections[end].text) < size):
            length += len(sections[end].text) + 1
            end += 1
        group = sections[start:end]
        body = "\n".join(s.text for s in group)
        if header and group[0].text != header:
            body = f"{header}\n{body}"
        location = _span(group[0].location, group[-1].location)
        digest = hashlib.sha1(f"{doc.name}|{location}|{body}".encode()).hexdigest()[:16]
        chunks.append(
            Chunk(
                id=digest,
                text=body,
                metadata={"source": doc.name, "doc_type": doc.doc_type, "location": location},
            )
        )
        if end >= len(sections):
            break
        # Überlappung: so viele Abschnitte zurückgehen, wie in `overlap` Zeichen passen
        back, carried = end, 0
        while back - 1 > start and carried + len(sections[back - 1].text) <= overlap:
            back -= 1
            carried += len(sections[back].text)
        start = back if back > start else end
    return chunks
