from __future__ import annotations

from pathlib import Path

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr

from baubuddy.config import Settings
from baubuddy.store import DocumentStore

SAMPLE_DIR = Path(__file__).resolve().parents[1] / "data" / "sample"


class ScriptedChatModel(BaseChatModel):
    """Fake-Chatmodell: gibt nacheinander vorbereitete Antworten zurück.

    Eine Antwort darf auch eine Funktion ``messages -> AIMessage`` sein, um auf
    Tool-Ergebnisse zu reagieren. Alle Eingaben werden in ``calls`` protokolliert.
    """

    responses: list
    _calls: list = PrivateAttr(default_factory=list)

    @property
    def calls(self) -> list:
        return self._calls

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        self._calls.append(messages)
        item = self.responses[min(len(self._calls), len(self.responses)) - 1]
        message = item(messages) if callable(item) else item
        return ChatResult(generations=[ChatGeneration(message=message)])


def tool_call(name: str, args: dict | None = None, call_id: str = "call_1") -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args or {}, "id": call_id}])


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        baubuddy_data_dir=tmp_path / "storage",
        baubuddy_embeddings="hash",
        anthropic_api_key="test-key",
        langsmith_tracing=False,
    )


@pytest.fixture
def store(settings) -> DocumentStore:
    s = DocumentStore(settings)
    s.add_directory(SAMPLE_DIR)
    return s
