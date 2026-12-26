"""Einlesen und Fachlogik am großen Testprojekt (Aufbau wie echte Ausschreibungsunterlagen)."""

from datetime import date

import pytest

from baubuddy.domain import lv_positions, open_points, schedule_conflicts, schedule_tasks
from baubuddy.ingestion.loaders import load_path
from baubuddy.store import DocumentStore
from baubuddy.tools import build_tools

from .conftest import SAMPLE_DIR

SCHOOL = SAMPLE_DIR.parent / "grundschule"


@pytest.fixture(scope="module")
def docs():
    return [load_path(p) for p in sorted(SCHOOL.iterdir())]


def test_multiline_positions_from_pdf(docs):
    positions = {p.position: p for p in lv_positions(docs)}
    assert len(positions) == 72 + 20  # Los 3 (PDF) und Los 5 (Excel)
    plate = positions["4.4"]
    assert plate.text == "Bodenplatte Erdgeschoss C 30/37, XC4, XF1, d = 30 cm"
    assert (plate.quantity, plate.unit, plate.line.location) == ("845,00", "m2", "Seite 4")
    assert any("Überwachungsklasse" in d for d in plate.details)
    # Vorbemerkungen "1.1 …" sind keine Positionen
    assert positions["1.1"].text == "Baustelle einrichten und räumen"


def test_excel_schedule_uses_latest_report_and_predecessors(docs):
    tasks = {t.name: t for t in schedule_tasks(docs)}
    assert len(tasks) == 40
    slab = tasks["Decke über Erdgeschoss"]
    assert slab.end == date(2026, 9, 18)
    assert slab.current_end == date(2026, 10, 2)  # Protokoll 13 überholt Protokoll 12
    conflicts = {(c.predecessor.name, c.successor.name) for c in schedule_conflicts(list(tasks.values()))}
    assert conflicts == {
        ("Decke über Erdgeschoss", "Wände Obergeschoss"),
        ("Fenstermontage Erdgeschoss", "Rohinstallation Elektro Erdgeschoss"),
        ("Fenstermontage Erdgeschoss", "Rohinstallation Heizung und Sanitär Erdgeschoss"),
    }


def test_open_points_follow_latest_protocol(docs):
    points = {p.topic.split()[0]: p for p in open_points(docs)}
    assert set(points) == {"12.02", "14.01", "14.02", "14.03"}  # erledigte Punkte fehlen
    assert points["12.02"].responsible == "Herr Lorenz" and points["12.02"].due == "20.10.2026"


def test_search_finds_exact_identifiers(settings):
    store = DocumentStore(settings)
    store.add_directory(SCHOOL)
    search = next(t for t in build_tools(store) if t.name == "search_documents")
    assert "Teppichfliesen, Farbton Petrol" in search.invoke({"query": "Bodenbelag Raum 1.09"})
    assert "13.250 Euro" in search.invoke({"query": "Nachtrag 03 Felsaushub anerkannt"})
