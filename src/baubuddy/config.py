"""Zentrale Konfiguration (liest Umgebungsvariablen bzw. eine .env-Datei)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
NO_LLM = (
    "Kein Sprachmodell konfiguriert: In .env entweder ANTHROPIC_API_KEY oder "
    "BAUBUDDY_PROVIDER=google mit GOOGLE_API_KEY setzen."
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- LLM ----------------------------------------------------------------
    # "anthropic" = Claude über das API, "google" = Gemini (Key mit kostenlosem Kontingent)
    baubuddy_provider: Literal["anthropic", "google"] = "anthropic"
    anthropic_api_key: str | None = None
    google_api_key: str | None = None
    baubuddy_model: str = "claude-opus-5-5"
    baubuddy_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    baubuddy_max_tokens: int = 16000
    # Sekunden je Modellanfrage; überlastete Modelle hängen sonst minutenlang ohne Antwort.
    # Mit zwei Versuchen kommt spätestens nach rund 30 Sekunden eine Rückmeldung.
    baubuddy_timeout: float = 15
    # Serverseitiger Fallback, falls ein Sicherheitsfilter eine Anfrage ablehnt.
    baubuddy_server_fallback: bool = True

    # --- Vektordatenbank ----------------------------------------------------
    baubuddy_data_dir: Path = PROJECT_ROOT / "storage"
    baubuddy_collection: str = "baubuddy"
    baubuddy_embeddings: Literal["fastembed", "hash"] = "fastembed"
    baubuddy_embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    # Das Embedding-Modell liest höchstens 128 Tokens (rund 500 Zeichen); Text darüber hinaus
    # wäre für die Vektorsuche unsichtbar.
    baubuddy_chunk_size: int = 480
    baubuddy_chunk_overlap: int = 120

    # --- Agent --------------------------------------------------------------
    baubuddy_max_iterations: int = 8
    # "einfach" ist nur für den Prompt-Vergleich gedacht (siehe agent/prompts.py)
    baubuddy_prompt: Literal["standard", "einfach"] = "standard"

    # --- Web-App ------------------------------------------------------------
    # Ist ein Passwort gesetzt, fragt die Web-App per HTTP-Basic-Auth danach
    # (Benutzername beliebig). Für jede öffentlich erreichbare Installation setzen!
    baubuddy_access_password: str | None = None
    # Beispielprojekt beim Start laden, falls noch keine Unterlagen vorhanden sind
    baubuddy_load_sample_on_start: bool = False
    # Ablage für heruntergeladene Embedding-Modelle (Standard: <data_dir>/models)
    baubuddy_model_cache_dir: Path | None = None

    # --- LangSmith (wird von langsmith direkt aus der Umgebung gelesen) -----
    langsmith_tracing: bool = False
    langsmith_api_key: str | None = None
    langsmith_project: str = "baubuddy-agent"
    # Nur nötig, wenn das LangSmith-Konto nicht in der Standardregion (GCP US) liegt
    langsmith_endpoint: str | None = None

    @property
    def llm_configured(self) -> bool:
        return bool(self.google_api_key if self.baubuddy_provider == "google" else self.anthropic_api_key)

    @property
    def model_cache_dir(self) -> Path:
        return self.baubuddy_model_cache_dir or self.baubuddy_data_dir / "models"

    @property
    def chroma_dir(self) -> Path:
        return self.baubuddy_data_dir / "chroma"

    @property
    def feedback_path(self) -> Path:
        return self.baubuddy_data_dir / "feedback.jsonl"

    @property
    def manifest_path(self) -> Path:
        return self.baubuddy_data_dir / "documents.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
