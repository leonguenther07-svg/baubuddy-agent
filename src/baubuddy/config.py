"""Zentrale Konfiguration (liest Umgebungsvariablen bzw. eine .env-Datei)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- LLM (Claude) -------------------------------------------------------
    anthropic_api_key: str | None = None
    baubuddy_model: str = "claude-opus-5-5"
    baubuddy_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    baubuddy_max_tokens: int = 16000
    # Serverseitiger Fallback, falls ein Sicherheitsfilter eine Anfrage ablehnt.
    baubuddy_server_fallback: bool = True

    # --- Vektordatenbank ----------------------------------------------------
    baubuddy_data_dir: Path = PROJECT_ROOT / "storage"
    baubuddy_collection: str = "baubuddy"
    baubuddy_embeddings: Literal["fastembed", "hash"] = "fastembed"
    baubuddy_embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    baubuddy_chunk_size: int = 900
    baubuddy_chunk_overlap: int = 150

    # --- Agent --------------------------------------------------------------
    baubuddy_max_iterations: int = 8

    # --- LangSmith (wird von langsmith direkt aus der Umgebung gelesen) -----
    langsmith_tracing: bool = False
    langsmith_api_key: str | None = None
    langsmith_project: str = "baubuddy-agent"

    @property
    def chroma_dir(self) -> Path:
        return self.baubuddy_data_dir / "chroma"

    @property
    def manifest_path(self) -> Path:
        return self.baubuddy_data_dir / "documents.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
