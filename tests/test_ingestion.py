import io

import pytest
from openpyxl import Workbook

from baubuddy.ingestion.loaders import UnsupportedFormatError, classify, load_bytes, load_path
from baubuddy.ingestion.splitter import chunk_document

from .conftest import SAMPLE_DIR


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Leistungsverzeichnis.csv", "leistungsverzeichnis"),
        ("Bauzeitenplan.csv", "bauzeitenplan"),
        ("Protokoll_Baubesprechung_05.txt", "protokoll"),
        ("Planangaben.txt", "plan"),
        ("Baubeschreibung.md", "baubeschreibung"),
    ],
)
def test_sample_documents_are_classified(name, expected):
    assert load_path(SAMPLE_DIR / name).doc_type == expected


def test_classify_by_content_when_name_is_generic():
    text = "Pos. 01.001 Erdarbeiten\nPos. 01.002 Schotter"
    assert classify("export.txt", text) == "leistungsverzeichnis"


def test_csv_rows_keep_line_locations():
    doc = load_path(SAMPLE_DIR / "Leistungsverzeichnis.csv")
    row = next(s for s in doc.sections if s.text.startswith("02.003"))
    assert row.location == "Zeile 6"
    assert "C25/30" in row.text


def test_excel_is_read_with_sheet_locations():
    wb = Workbook()
    ws = wb.active
    ws.title = "LV"
    ws.append(["Pos", "Text"])
    ws.append(["02.003", "Bodenplatte C25/30"])
    buf = io.BytesIO()
    wb.save(buf)
    doc = load_bytes("Leistungsverzeichnis.xlsx", buf.getvalue())
    assert doc.sections[1].location == "Blatt LV, Zeile 2"
    assert doc.sections[1].text == "02.003;Bodenplatte C25/30"


def test_unsupported_format_raises():
    with pytest.raises(UnsupportedFormatError):
        load_bytes("bild.docx", b"x")


def test_empty_file_raises():
    with pytest.raises(ValueError):
        load_bytes("leer.txt", b"   \n  ")


def test_chunks_cover_all_lines_and_carry_metadata():
    doc = load_path(SAMPLE_DIR / "Leistungsverzeichnis.csv")
    chunks = chunk_document(doc, size=200, overlap=60)
    assert len(chunks) > 1
    joined = "\n".join(c.text for c in chunks)
    for section in doc.sections:
        assert section.text in joined
    assert all(c.metadata["source"] == doc.name for c in chunks)
    # Tabellenkopf als Kontext in jedem Chunk
    assert all(c.text.startswith("Position;Kurztext") for c in chunks)
    assert len({c.id for c in chunks}) == len(chunks)
