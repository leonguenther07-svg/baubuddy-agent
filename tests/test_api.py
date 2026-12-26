import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from baubuddy.api import app as api
from baubuddy.service import BauBuddy

from .conftest import ScriptedChatModel, tool_call


@pytest.fixture
def client(settings, store):
    llm = ScriptedChatModel(responses=[tool_call("list_open_points"), AIMessage(content="2 offene Punkte.")])
    api.state["bot"] = BauBuddy(settings, llm=llm, store=store)
    with TestClient(api.app) as c:
        yield c
    api.state.clear()


def test_health_and_index(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["documents"] == 5 and h["chunks"] > 0
    assert "BauBuddy" in client.get("/").text


def test_document_crud(client):
    names = [d["name"] for d in client.get("/api/documents").json()]
    assert "Bauzeitenplan.csv" in names
    detail = client.get("/api/documents/Bauzeitenplan.csv").json()
    assert detail["doc_type"] == "bauzeitenplan" and detail["content"][1]["location"] == "Zeile 2"

    r = client.post(
        "/api/documents",
        files=[
            ("files", ("Protokoll_06.txt", b"Datum 07.12.2026\n1. Estrich offen", "text/plain")),
            ("files", ("bild.png", b"\x89PNG", "image/png")),
        ],
    ).json()
    assert [d["name"] for d in r["added"]] == ["Protokoll_06.txt"]
    assert "nicht unterstützt" in r["errors"][0]

    assert client.delete("/api/documents/Protokoll_06.txt").status_code == 200
    assert client.delete("/api/documents/Protokoll_06.txt").status_code == 404


def test_chat_streams_sse(client):
    with client.stream("POST", "/api/chat", json={"question": "Was ist offen?"}) as r:
        events = [json.loads(line[6:]) for line in r.iter_lines() if line.startswith("data: ")]
    assert any(e["type"] == "tool_start" and e["name"] == "list_open_points" for e in events)
    assert events[-1]["type"] == "done" and events[-1]["thread_id"]


def test_chat_without_documents(client):
    api.state["bot"].store.clear()
    with client.stream("POST", "/api/chat", json={"question": "Hallo"}) as r:
        events = [json.loads(line[6:]) for line in r.iter_lines() if line.startswith("data: ")]
    assert events == [
        {"type": "error", "message": "Bitte zuerst Unterlagen hochladen oder das Beispielprojekt laden."}
    ]


def test_chat_validates_input(client):
    assert client.post("/api/chat", json={"question": ""}).status_code == 422


def test_feedback_is_stored_and_averaged(client):
    with client.stream("POST", "/api/chat", json={"question": "Was ist offen?"}) as r:
        events = [json.loads(line[6:]) for line in r.iter_lines() if line.startswith("data: ")]
    run_id = events[-1]["run_id"]
    assert client.get("/api/feedback").json() == {"count": 0, "average": None}
    client.post("/api/feedback", json={"run_id": run_id, "stars": 2, "question": "Was ist offen?"})
    # Umentschieden: Die neue Bewertung ersetzt die alte
    client.post("/api/feedback", json={"run_id": run_id, "stars": 5})
    other = "00000000-0000-0000-0000-000000000001"
    assert client.post("/api/feedback", json={"run_id": other, "stars": 4}).json() == {
        "count": 2,
        "average": 4.5,
    }
    assert client.post("/api/feedback", json={"run_id": other, "stars": 6}).status_code == 422


def test_demo_projects_replace_each_other(client):
    client.post("/api/documents", files=[("files", ("Eigene.txt", b"Estrich offen", "text/plain"))])
    client.post("/api/demo?project=grundschule")
    names = {d["name"] for d in client.get("/api/documents").json()}
    assert "Raumbuch.xlsx" in names and "Eigene.txt" in names and "Planangaben.txt" not in names
    client.post("/api/demo")
    names = {d["name"] for d in client.get("/api/documents").json()}
    assert "Planangaben.txt" in names and "Raumbuch.xlsx" not in names
