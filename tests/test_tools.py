import pytest

from baubuddy.store import DocumentStore
from baubuddy.tools import NO_DOCS, build_tools

from .conftest import SAMPLE_DIR


@pytest.fixture
def tools(store):
    return {t.name: t for t in build_tools(store)}


def test_tool_names(tools):
    assert set(tools) == {
        "list_documents",
        "search_documents",
        "lookup_lv_position",
        "get_schedule",
        "check_schedule_conflicts",
        "list_open_points",
    }


def test_lookup_by_position_and_keyword(tools):
    out = tools["lookup_lv_position"].invoke({"position": "02.003"})
    assert "C25/30, XC2" in out and "Zeile 6" in out
    out = tools["lookup_lv_position"].invoke({"keyword": "fenster"})
    assert "05.001" in out and "02.003" not in out
    assert "Keine passende" in tools["lookup_lv_position"].invoke({"position": "99.999"})


def test_schedule_tool_reports_change(tools):
    out = tools["get_schedule"].invoke({"task": "Mauerwerk EG"})
    assert "Soll 09.11.2026 bis 04.12.2026" in out
    assert "neues Ende 11.12.2026" in out and "Protokoll vom 30.11.2026" in out


def test_conflict_and_open_point_tools(tools):
    assert "MÖGLICHER KONFLIKT" in tools["check_schedule_conflicts"].invoke({})
    out = tools["list_open_points"].invoke({})
    assert "Haustür" in out and "Frau Muster" in out and "nicht belegt" in out


def test_search_finds_relevant_document(tools):
    out = tools["search_documents"].invoke({"query": "Fenster Farbe anthrazit", "k": 2})
    assert "anthrazit RAL 7016" in out


def test_search_filter_by_doc_type(tools):
    out = tools["search_documents"].invoke({"query": "Bodenplatte", "doc_type": "plan"})
    assert "Quelle: Planangaben.txt" in out
    assert "Leistungsverzeichnis" not in out


def test_tools_without_documents(settings):
    empty = {t.name: t for t in build_tools(DocumentStore(settings))}
    assert empty["search_documents"].invoke({"query": "x"}) == NO_DOCS
    assert empty["list_documents"].invoke({}) == NO_DOCS


def test_store_remove_and_reingest(store):
    n = store.chunk_count()
    assert store.remove("Planangaben.txt")
    assert store.chunk_count() < n
    assert not store.remove("Planangaben.txt")
    store.add_path(SAMPLE_DIR / "Planangaben.txt")
    assert store.chunk_count() == n
    # erneutes Hochladen derselben Datei ersetzt sie, statt zu duplizieren
    store.add_path(SAMPLE_DIR / "Planangaben.txt")
    assert store.chunk_count() == n


def test_search_labels_each_line_with_its_location(store):
    """Fundstellen kommen aus der Datei, nicht vom Modell."""
    tool = next(t for t in build_tools(store) if t.name == "search_documents")
    result = tool.invoke({"query": "Filigrandecke", "doc_type": "leistungsverzeichnis"})
    assert "[Zeile 10] 04.001;Filigrandecke über EG" in result
