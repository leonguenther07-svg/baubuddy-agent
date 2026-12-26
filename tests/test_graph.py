import asyncio

from langchain_core.messages import AIMessage, ToolMessage

from baubuddy.agent.verification import verify_quotes
from baubuddy.service import BauBuddy

from .conftest import ScriptedChatModel, tool_call

ANSWER = (
    "C25/30, XC2 laut Leistungsverzeichnis, Pos. 02.003.\n"
    'Auszug: "02.003;Bodenplatte C25/30, XC2, d = 25 cm;24,8;m3" (Leistungsverzeichnis.csv, Zeile 6)'
)


def test_verify_quotes():
    evidence = 'Auszug: "Fenster: Kunststoff, dreifach verglast, außen anthrazit RAL 7016, innen weiß."'
    ok = 'Auszug: "außen anthrazit RAL 7016 … innen weiß" (Baubeschreibung.md, Zeile 9)'
    bad = 'Auszug: "außen grau" (Baubeschreibung.md, Zeile 9)'
    assert verify_quotes(ok, evidence) == {"quotes": 1, "verified": 1, "unverified": []}
    assert verify_quotes(ok + "\n" + bad, evidence)["unverified"] == ["außen grau"]
    assert verify_quotes("Keine Zitate.", evidence)["quotes"] == 0
    shortened = 'Auszug: "Fenster: Kunststoff, [...] innen weiß" (Baubeschreibung.md, Zeile 9)'
    assert verify_quotes(shortened, evidence)["unverified"] == []


def test_verify_quotes_in_lists():
    """Zitatlisten ohne "Auszug:" werden ebenfalls geprüft, normale Aufzählungen nicht."""
    labelled = '* LV: "Fenster innen weiß" sowie "außen rosa gestreift" (LV.pdf, Seite 4)'
    result = verify_quotes(labelled, "Fenster innen weiß")
    assert (result["quotes"], result["unverified"]) == (2, ["außen rosa gestreift"])
    answer = (
        '**Auszug:** "innen weiß" (A)\n* "außen anthrazit" (B)\n- "erfunden" (C)\n- Haustür "Alu" bestellt'
    )
    result = verify_quotes(answer, "außen anthrazit RAL 7016, innen weiß")
    assert result == {"quotes": 3, "verified": 2, "unverified": ["erfunden"]}


def test_agent_calls_tool_and_verifies(settings, store):
    llm = ScriptedChatModel(
        responses=[tool_call("lookup_lv_position", {"keyword": "Bodenplatte"}), AIMessage(content=ANSWER)]
    )
    bot = BauBuddy(settings, llm=llm, store=store)
    result = bot.ask("Welche Betongüte hat die Bodenplatte?")

    assert result["answer"] == ANSWER
    assert result["tools"] == ["lookup_lv_position"]
    assert result["verification"] == {"quotes": 1, "verified": 1, "unverified": []}
    # Das Modell hat beim zweiten Aufruf das Tool-Ergebnis gesehen
    second_call = llm.calls[1]
    assert isinstance(second_call[-1], ToolMessage)
    assert "Pos. 02.003" in second_call[-1].content


def test_hallucinated_quote_is_flagged(settings, store):
    fake = 'C30/37.\nAuszug: "Bodenplatte C30/37" (Leistungsverzeichnis.csv, Zeile 6)'
    llm = ScriptedChatModel(
        responses=[tool_call("lookup_lv_position", {"position": "02.003"}), AIMessage(content=fake)]
    )
    result = BauBuddy(settings, llm=llm, store=store).ask("Betongüte?")
    assert result["verification"]["unverified"] == ["Bodenplatte C30/37"]


def test_conversation_memory_per_thread(settings, store):
    llm = ScriptedChatModel(
        responses=[
            AIMessage(content="Antwort 1"),
            AIMessage(content="Antwort 2"),
            AIMessage(content="Antwort 3"),
        ]
    )
    bot = BauBuddy(settings, llm=llm, store=store)
    first = bot.ask("Farbe der Fenster?")
    bot.ask("Und innen?", first["thread_id"])
    history = [m.content for m in llm.calls[1]]
    assert "Farbe der Fenster?" in history and "Antwort 1" in history

    bot.ask("Neue Frage")  # neuer Thread ohne Verlauf
    assert "Farbe der Fenster?" not in [m.content for m in llm.calls[2]]


def test_follow_up_may_quote_earlier_sources(settings, store):
    """Rückfrage ohne neuen Tool-Aufruf: Zitat aus der vorigen Quelle gilt, ein erfundenes nicht."""
    fake = 'Auszug: "innen grau" (Baubeschreibung.md, Zeile 9)'
    llm = ScriptedChatModel(
        responses=[
            tool_call("lookup_lv_position", {"keyword": "Bodenplatte"}),
            AIMessage(content=ANSWER),
            AIMessage(content=ANSWER + "\n" + fake),
        ]
    )
    bot = BauBuddy(settings, llm=llm, store=store)
    first = bot.ask("Welche Betongüte hat die Bodenplatte?")
    second = bot.ask("Sicher?", first["thread_id"])
    assert second["tools"] == []
    assert second["verification"] == {"quotes": 2, "verified": 1, "unverified": ["innen grau"]}


def test_iteration_limit_stops_tool_loop(settings, store):
    settings.baubuddy_max_iterations = 2
    llm = ScriptedChatModel(responses=[tool_call("list_documents", call_id=f"c{i}") for i in range(10)])
    result = BauBuddy(settings, llm=llm, store=store).ask("Endlosschleife?")
    assert "nicht innerhalb der erlaubten Arbeitsschritte" in result["answer"]
    assert len(llm.calls) == 2


def test_stream_events(settings, store):
    llm = ScriptedChatModel(
        responses=[
            tool_call("get_schedule", {"task": "Mauerwerk EG"}),
            AIMessage(content="Soll-Ende 04.12.2026."),
        ]
    )
    bot = BauBuddy(settings, llm=llm, store=store)

    async def collect():
        return [e async for e in bot.astream("Wann ist Mauerwerk EG fertig?", "t1")]

    events = asyncio.run(collect())
    types = [e["type"] for e in events]
    assert types.index("tool_start") < types.index("tool_end") < types.index("done")
    assert "".join(e["text"] for e in events if e["type"] == "token").endswith("Soll-Ende 04.12.2026.")
    done = events[-1]
    assert (done["type"], done["thread_id"]) == ("done", "t1") and done["run_id"]
