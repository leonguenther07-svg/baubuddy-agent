"""Einlesen und Fachlogik am großen Testprojekt (Aufbau wie echte Ausschreibungsunterlagen)."""

from datetime import date

import pytest

from baubuddy.agent.verification import verify_quotes
from baubuddy.domain import lv_positions, open_points, schedule_conflicts, schedule_tasks
from baubuddy.ingestion.loaders import load_path
from baubuddy.ingestion.splitter import chunk_document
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


def test_typical_quotes_are_verifiable(settings):
    """Mengen und umgebrochene Tabellenzellen lösten falsche Warnungen "nicht belegt" aus."""
    store = DocumentStore(settings)
    store.add_directory(SCHOOL)
    tools = {t.name: t for t in build_tools(store)}
    evidence = "\n".join(
        [
            tools["lookup_lv_position"].invoke({"position": "10.1"}),
            tools["search_documents"].invoke({"query": "Riss Außenwand Achse C/4", "doc_type": "protokoll"}),
        ]
    )
    answer = (
        'Auszug: "10.1.  Betonstabstahl B500B, alle Durchmesser … 68,50 t" (LV, Seite 8)\n'
        'Auszug: "13.01 Riss in Außenwand Achse C/4: nicht tragwerksrelevant, wurde mit Epoxidharz verpresst." (P)'
    )
    assert verify_quotes(answer, evidence)["unverified"] == []
    table = "Pos.  Bauteil  Baustoff\nBP1  Bodenplatte EG  Stahlbeton C 30/37, XC4  d = 35 cm"
    for quote in (
        "Pos. BP1 | Bodenplatte EG | Stahlbeton C 30/37, XC4 | d = 35 cm",
        "Bauteil Baustoff / BP1 Bodenplatte EG",
    ):
        assert verify_quotes(f'Auszug: "{quote}" (Statik, Seite 1)', table)["verified"] == 1
    assert verify_quotes('Auszug: "Pos. BP1 | Bodenplatte OG" (Statik)', table)["verified"] == 0
    wrong = 'Auszug: "10.1.  Betonstabstahl B500B, alle Durchmesser … 86,50 t" (LV, Seite 8)'
    assert verify_quotes(wrong, evidence)["verified"] == 0


def test_search_covers_several_documents(settings):
    """Ein langes LV darf die anderen Unterlagen nicht verdrängen: Raumbuch und Plan nennen
    für dieselbe Tür verschiedene Klassen, das fällt nur auf, wenn beide gefunden werden."""
    store = DocumentStore(settings)
    store.add_directory(SCHOOL)
    found = " ".join(h.text for h in store.search("Brandschutztür Treppenhaus 1 Erdgeschoss", k=8))
    assert "T90-RS" in found and "TH1: T30-RS" in found


def test_only_table_headers_are_repeated(docs):
    chunks = {d.name: chunk_document(d, 480, 120) for d in docs}
    pdf = chunks["LV_Los03_Rohbauarbeiten.pdf"]
    assert sum(c.text.startswith("Projekt:") for c in pdf) == 1  # erste Seite nicht vor jedem Abschnitt
    assert max(len(c.text) for c in pdf) < 600
    table = chunks["LV_Los05_Dach_Fassade_Fenster.xlsx"]
    assert all(c.text.startswith("Position;Kurztext") for c in table)
