"""LangGraph-Agent: ReAct-Schleife mit Tools plus Zitat-Verifikation.

    START → agent ──(Tool-Aufrufe?)──► tools ──► agent …
                 └──(fertig / Limit)──► verify ──► END

* ``agent``  – das Sprachmodell entscheidet, welche Tools es aufruft, und formuliert die Antwort.
* ``tools``  – führt die Tool-Aufrufe aus (parallel, falls mehrere).
* ``verify`` – prüft deterministisch, ob jedes Zitat wörtlich in den
  Tool-Ergebnissen dieses Chats steht, und legt das Ergebnis im State ab.

Der Checkpointer speichert den Verlauf je ``thread_id`` – dadurch funktionieren
Rückfragen wie "Und innen?".
"""

from __future__ import annotations

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from baubuddy.agent.prompts import PROMPTS
from baubuddy.agent.verification import Verification, verify_quotes
from baubuddy.config import Settings, get_settings
from baubuddy.store import DocumentStore
from baubuddy.tools import build_tools


class AgentState(MessagesState):
    verification: Verification | None


def build_llm(settings: Settings | None = None) -> BaseChatModel:
    s = settings or get_settings()
    if s.baubuddy_provider == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=s.baubuddy_model,
            max_output_tokens=s.baubuddy_max_tokens,
            # Platzhalter, damit die Web-App auch ohne Key startet (Upload, Suche);
            # API und CLI prüfen vor jeder Frage `settings.llm_configured`.
            api_key=s.google_api_key or "nicht-gesetzt",
            timeout=s.baubuddy_timeout,
            max_retries=2,
        )

    from langchain_anthropic import ChatAnthropic

    kwargs: dict[str, Any] = {}
    if s.baubuddy_server_fallback:
        # Lehnt ein Sicherheitsfilter eine Anfrage ab, beantwortet das API sie
        # serverseitig mit einem geeigneten Ersatzmodell.
        kwargs["betas"] = ["server-side-fallback-2026-07-01"]
        kwargs["model_kwargs"] = {"fallbacks": "default"}
    return ChatAnthropic(
        model=s.baubuddy_model,
        max_tokens=s.baubuddy_max_tokens,
        effort=s.baubuddy_effort,
        api_key=s.anthropic_api_key,
        max_retries=3,
        **kwargs,
    )


def _current_turn(messages: list) -> list:
    """Nachrichten seit der letzten Benutzerfrage."""
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return messages[i + 1 :]
    return messages


def build_graph(
    store: DocumentStore,
    llm: BaseChatModel | None = None,
    checkpointer: BaseCheckpointSaver | bool | None = None,
    settings: Settings | None = None,
):
    settings = settings or get_settings()
    tools = build_tools(store)
    model = (llm or build_llm(settings)).bind_tools(tools)
    system = SystemMessage(
        content=[
            {
                "type": "text",
                "text": PROMPTS[settings.baubuddy_prompt],
                "cache_control": {"type": "ephemeral"},
            }
        ]
    )

    def agent(state: AgentState) -> dict:
        response = model.invoke([system, *state["messages"]])
        return {"messages": [response]}

    def route(state: AgentState) -> str:
        last = state["messages"][-1]
        steps = sum(isinstance(m, AIMessage) for m in _current_turn(state["messages"]))
        if isinstance(last, AIMessage) and last.tool_calls and steps < settings.baubuddy_max_iterations:
            return "tools"
        return "verify"

    def verify(state: AgentState) -> dict:
        turn = _current_turn(state["messages"])
        answer = turn[-1] if turn and isinstance(turn[-1], AIMessage) else None
        if answer is None:
            return {"verification": None}
        if answer.tool_calls:  # Iterationslimit erreicht – ehrlich abbrechen
            note = AIMessage(
                content=(
                    "Ich konnte die Frage nicht innerhalb der erlaubten Arbeitsschritte "
                    "abschließend beantworten. Bitte die Frage enger fassen."
                )
            )
            return {
                "messages": [
                    ToolMessage(content="Abgebrochen: Schrittlimit erreicht.", tool_call_id=tc["id"])
                    for tc in answer.tool_calls
                ]
                + [note],
                "verification": None,
            }
        # Gesamter Chat: Rückfragen ("Und innen?") beantwortet das Modell oft aus schon abgerufenen Quellen
        evidence = "\n".join(str(m.content) for m in state["messages"] if isinstance(m, ToolMessage))
        return {"verification": verify_quotes(answer.text, evidence)}

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent)
    graph.add_node("tools", ToolNode(tools))
    graph.add_node("verify", verify)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route, {"tools": "tools", "verify": "verify"})
    graph.add_edge("tools", "agent")
    graph.add_edge("verify", END)
    if checkpointer is None:
        checkpointer = InMemorySaver()
    elif checkpointer is False:  # z. B. LangGraph-Server: Persistenz kommt von der Plattform
        checkpointer = None
    return graph.compile(checkpointer=checkpointer, name="baubuddy")


def make_graph():
    """Einstiegspunkt für LangGraph Studio / `langgraph dev` (siehe langgraph.json).
    Dort stellt die Plattform den Checkpointer bereit."""
    return build_graph(DocumentStore(), checkpointer=False).with_config({"recursion_limit": 40})
