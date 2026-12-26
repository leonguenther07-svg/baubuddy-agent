"""Anwendungsschicht: verbindet Ablage, Agent und Tracing. Wird von CLI und API genutzt."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from baubuddy.agent.graph import build_graph
from baubuddy.config import Settings, get_settings
from baubuddy.feedback import FeedbackStore
from baubuddy.store import DocumentStore


def configure_tracing(settings: Settings) -> bool:
    """Aktiviert LangSmith-Tracing, wenn ein API-Key gesetzt ist.

    LangChain/LangGraph lesen LANGSMITH_* direkt aus der Umgebung; hier sorgen wir
    nur dafür, dass Werte aus der .env-Datei auch dort ankommen.
    """
    if settings.langsmith_tracing and settings.langsmith_api_key:
        os.environ.setdefault("LANGSMITH_TRACING", "true")
        os.environ.setdefault("LANGSMITH_API_KEY", settings.langsmith_api_key)
        os.environ.setdefault("LANGSMITH_PROJECT", settings.langsmith_project)
        if settings.langsmith_endpoint:
            os.environ.setdefault("LANGSMITH_ENDPOINT", settings.langsmith_endpoint)
        return True
    return False


def _text_of(content: Any) -> str:
    """Nur sichtbaren Text aus Claude-Inhaltsblöcken (ohne Thinking-Blöcke)."""
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")


class BauBuddy:
    def __init__(
        self,
        settings: Settings | None = None,
        llm: BaseChatModel | None = None,
        store: DocumentStore | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.tracing = configure_tracing(self.settings)
        self.store = store or DocumentStore(self.settings)
        self.graph = build_graph(self.store, llm=llm, settings=self.settings)
        self.feedback = FeedbackStore(self.settings.feedback_path, self.tracing)

    def _config(self, thread_id: str) -> dict:
        return {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": 4 * self.settings.baubuddy_max_iterations + 4,
            "run_name": "BauBuddy",
            "tags": ["baubuddy"],
            # LangSmith gruppiert Läufe mit gleicher thread_id als Konversation
            "metadata": {"thread_id": thread_id, "model": self.settings.baubuddy_model},
        }

    @staticmethod
    def new_thread() -> str:
        return uuid.uuid4().hex

    def ask(self, question: str, thread_id: str | None = None) -> dict:
        thread_id = thread_id or self.new_thread()
        result = self.graph.invoke({"messages": [HumanMessage(question)]}, self._config(thread_id))
        answer = next(m for m in reversed(result["messages"]) if isinstance(m, AIMessage))
        turn_tools = []
        for m in reversed(result["messages"]):
            if isinstance(m, HumanMessage):
                break
            if isinstance(m, ToolMessage):
                turn_tools.append(m.name)
        return {
            "thread_id": thread_id,
            "answer": _text_of(answer.content),
            "tools": list(reversed(turn_tools)),
            "verification": result.get("verification"),
        }

    async def astream(self, question: str, thread_id: str) -> AsyncIterator[dict]:
        """Ereignisse für die Web-App: tool_start, tool_end, token, done."""
        run_id = uuid.uuid4()  # Kennung des Traces, damit eine Bewertung zur Antwort findet
        config = self._config(thread_id) | {"run_id": run_id}
        async for mode, payload in self.graph.astream(
            {"messages": [HumanMessage(question)]}, config, stream_mode=["messages", "updates"]
        ):
            if mode == "messages":
                chunk, meta = payload
                if meta.get("langgraph_node") == "agent" and isinstance(chunk, AIMessage):
                    text = _text_of(chunk.content)
                    if text:
                        yield {"type": "token", "text": text}
            elif mode == "updates":
                for node, update in payload.items():
                    if not update:
                        continue
                    if node == "agent":
                        msg = update["messages"][-1]
                        for call in getattr(msg, "tool_calls", []) or []:
                            yield {"type": "tool_start", "name": call["name"], "args": call["args"]}
                        if getattr(msg, "tool_calls", None):
                            yield {"type": "reset"}  # Zwischentext vor Tool-Aufrufen verwerfen
                    elif node == "tools":
                        for m in update["messages"]:
                            yield {"type": "tool_end", "name": m.name}
                    elif node == "verify":
                        extra = [m for m in update.get("messages", []) if isinstance(m, AIMessage)]
                        if extra:
                            yield {"type": "replace", "text": _text_of(extra[-1].content)}
                        yield {"type": "verification", "data": update.get("verification")}
        yield {"type": "done", "thread_id": thread_id, "run_id": str(run_id)}
