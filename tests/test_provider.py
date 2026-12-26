import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.exceptions import ModelInvalidRequestError, ModelRateLimitError, ModelTimeoutError

from baubuddy.agent.graph import build_llm
from baubuddy.api import app as api
from baubuddy.service import BauBuddy

from .conftest import ScriptedChatModel


def _ask(settings, store, responses) -> dict:
    api.state["bot"] = BauBuddy(settings, llm=ScriptedChatModel(responses=responses), store=store)
    try:
        with TestClient(api.app) as c:
            body = c.post("/api/chat", json={"question": "Hallo"}).text
    finally:
        api.state.clear()
    return json.loads(body.strip().splitlines()[-1].removeprefix("data: "))


@pytest.mark.parametrize("key", ["test-key", None])
def test_google_provider(settings, key):
    settings.baubuddy_provider, settings.google_api_key = "google", key
    settings.baubuddy_model = "gemini-helium"
    assert type(build_llm(settings)).__name__ == "ChatGoogleGenerativeAI"
    assert settings.llm_configured is bool(key)


def test_chat_explains_missing_key(settings, store):
    settings.baubuddy_provider, settings.google_api_key = "google", None
    event = _ask(settings, store, [])
    assert event["type"] == "error" and "GOOGLE_API_KEY" in event["message"]


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ModelRateLimitError("429"), "Kontingent"),
        (ModelTimeoutError("timeout"), "antwortet gerade nicht"),
        (ModelInvalidRequestError("400 API key not valid."), "API-Key ungültig"),
    ],
)
def test_chat_explains_model_errors(settings, store, error, expected):
    def fail(_messages):
        raise error

    event = _ask(settings, store, [fail])
    assert event["type"] == "error" and expected in event["message"]
