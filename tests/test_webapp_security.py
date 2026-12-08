import base64

import pytest
from fastapi.testclient import TestClient

from baubuddy.api import app as api
from baubuddy.service import BauBuddy

from .conftest import ScriptedChatModel


def _auth(password: str) -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"bau:{password}".encode()).decode()}


@pytest.fixture
def make_client(settings):
    def factory(**overrides):
        for key, value in overrides.items():
            setattr(settings, key, value)
        api.state["bot"] = BauBuddy(settings, llm=ScriptedChatModel(responses=[]))
        return TestClient(api.app)

    yield factory
    api.state.clear()


def test_password_protects_app_but_not_health(make_client):
    with make_client(baubuddy_access_password="geheim") as c:
        assert c.get("/").status_code == 401
        assert "Basic" in c.get("/api/documents").headers["www-authenticate"]
        assert c.get("/", headers=_auth("falsch")).status_code == 401
        assert c.get("/", headers=_auth("geheim")).status_code == 200
        assert c.get("/api/health").status_code == 200


def test_without_password_app_is_open(make_client):
    with make_client() as c:
        assert c.get("/api/documents").status_code == 200


def test_sample_loaded_on_start(make_client):
    with make_client(baubuddy_load_sample_on_start=True) as c:
        assert c.get("/api/health").json()["documents"] == 5
