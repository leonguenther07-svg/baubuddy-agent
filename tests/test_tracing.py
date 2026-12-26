from baubuddy.service import configure_tracing


def test_endpoint_reaches_langsmith(settings, monkeypatch):
    """Konten außerhalb der Standardregion brauchen LANGSMITH_ENDPOINT, sonst antwortet LangSmith mit 403."""
    env: dict[str, str] = {}
    monkeypatch.setattr("baubuddy.service.os.environ", env)
    settings.langsmith_tracing, settings.langsmith_api_key = True, "test-key"
    settings.langsmith_endpoint = "https://aws.api.smith.langchain.com"
    assert configure_tracing(settings)
    assert env["LANGSMITH_ENDPOINT"] == "https://aws.api.smith.langchain.com"
