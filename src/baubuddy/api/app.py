"""FastAPI-Backend der Web-App (Chat mit Streaming per Server-Sent Events)."""

from __future__ import annotations

import base64
import binascii
import json
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import anthropic
import httpx
import httpx2
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.exceptions import (
    ModelAuthenticationError,
    ModelConnectionError,
    ModelError,
    ModelRateLimitError,
    ModelTimeoutError,
)
from pydantic import BaseModel, Field

from baubuddy import __version__
from baubuddy.config import NO_LLM, PROJECT_ROOT, get_settings
from baubuddy.ingestion.loaders import SUPPORTED_SUFFIXES, UnsupportedFormatError
from baubuddy.service import BauBuddy

log = logging.getLogger("baubuddy.api")
STATIC = Path(__file__).parent / "static"
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
SAMPLES = {
    "lindenweg": PROJECT_ROOT / "data" / "sample",
    "grundschule": PROJECT_ROOT / "data" / "grundschule",
}

state: dict[str, BauBuddy] = {}


def bot() -> BauBuddy:
    if "bot" not in state:
        state["bot"] = BauBuddy(get_settings())
    return state["bot"]


@asynccontextmanager
async def lifespan(_: FastAPI):
    b = bot()
    if b.settings.baubuddy_load_sample_on_start and not b.store.documents():
        b.store.add_directory(SAMPLES["lindenweg"])
        log.info("Beispielprojekt geladen")
    yield


app = FastAPI(title="BauBuddy", version=__version__, lifespan=lifespan)

# Ohne Passwort erreichbar, damit Hosting-Plattformen den Dienst prüfen können
PUBLIC_PATHS = {"/api/health"}


def _password_ok(header: str | None, password: str) -> bool:
    if not header or not header.lower().startswith("basic "):
        return False
    try:
        decoded = base64.b64decode(header[6:]).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return False
    _, _, given = decoded.partition(":")
    return secrets.compare_digest(given.encode(), password.encode())


@app.middleware("http")
async def require_password(request: Request, call_next):
    password = bot().settings.baubuddy_access_password
    needs_auth = password and request.url.path not in PUBLIC_PATHS
    if needs_auth and not _password_ok(request.headers.get("authorization"), password):
        return Response(
            "Passwort erforderlich.",
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="BauBuddy", charset="UTF-8"'},
        )
    return await call_next(request)


app.mount("/static", StaticFiles(directory=STATIC), name="static")


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=64)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health() -> dict:
    b = bot()
    return {
        "status": "ok",
        "version": __version__,
        "model": b.settings.baubuddy_model,
        "provider": b.settings.baubuddy_provider,
        "llm_configured": b.settings.llm_configured,
        "tracing": b.tracing,
        "langsmith_project": b.settings.langsmith_project if b.tracing else None,
        "embeddings": b.settings.baubuddy_embeddings,
        "documents": len(b.store.documents()),
        "chunks": b.store.chunk_count(),
    }


def _doc_info(d) -> dict:
    return {"name": d.name, "doc_type": d.doc_type, "sections": len(d.sections)}


@app.get("/api/documents")
def list_documents() -> list[dict]:
    return [_doc_info(d) for d in bot().store.documents()]


@app.get("/api/documents/{name}")
def get_document(name: str) -> dict:
    doc = bot().store.get(name)
    if not doc:
        raise HTTPException(404, "Dokument nicht gefunden")
    return {**_doc_info(doc), "content": [{"location": s.location, "text": s.text} for s in doc.sections]}


@app.post("/api/documents")
async def upload(files: Annotated[list[UploadFile], File()]) -> dict:
    added, errors = [], []
    for f in files:
        name = Path(f.filename or "").name
        if Path(name).suffix.lower() not in SUPPORTED_SUFFIXES:
            errors.append(f"{name}: Format nicht unterstützt")
            continue
        data = await f.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            errors.append(f"{name}: größer als 25 MB")
            continue
        try:
            added.append(_doc_info(bot().store.add(name, data)))
        except (UnsupportedFormatError, ValueError) as exc:
            errors.append(str(exc))
        except Exception:  # defekte Datei o. Ä.
            log.exception("Upload fehlgeschlagen: %s", name)
            errors.append(f"{name}: konnte nicht gelesen werden")
    return {"added": added, "errors": errors}


@app.delete("/api/documents/{name}")
def delete_document(name: str) -> dict:
    if not bot().store.remove(name):
        raise HTTPException(404, "Dokument nicht gefunden")
    return {"deleted": name}


@app.post("/api/demo")
def load_demo(project: Literal["lindenweg", "grundschule"] = "lindenweg") -> dict:
    """Lädt ein Beispielprojekt und entfernt das jeweils andere, damit sich die Angaben nicht
    vermischen. Selbst hochgeladene Dateien bleiben."""
    store = bot().store
    for name, folder in SAMPLES.items():
        if name != project:
            for file in folder.iterdir():
                store.remove(file.name)
    return {"added": [_doc_info(d) for d in store.add_directory(SAMPLES[project])]}


class FeedbackRequest(BaseModel):
    run_id: UUID
    stars: int = Field(ge=1, le=5)
    question: str = Field(default="", max_length=4000)


@app.post("/api/feedback")
def add_feedback(req: FeedbackRequest) -> dict:
    b = bot()
    return b.feedback.add(str(req.run_id), req.stars, req.question, b.settings.baubuddy_model)


@app.get("/api/feedback")
def feedback_summary() -> dict:
    return bot().feedback.summary()


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


@app.post("/api/chat")
async def chat(req: ChatRequest) -> StreamingResponse:
    b = bot()
    thread_id = req.thread_id or b.new_thread()

    async def events():
        if not b.store.documents():
            yield _sse(
                {
                    "type": "error",
                    "message": "Bitte zuerst Unterlagen hochladen oder das Beispielprojekt laden.",
                }
            )
            return
        if not b.settings.llm_configured:
            yield _sse(
                {
                    "type": "error",
                    "message": NO_LLM,
                }
            )
            return
        try:
            async for event in b.astream(req.question, thread_id):
                yield _sse(event)
        except anthropic.AuthenticationError:
            yield _sse(
                {"type": "error", "message": "Kein gültiger ANTHROPIC_API_KEY konfiguriert (.env prüfen)."}
            )
        except anthropic.RateLimitError:
            yield _sse(
                {"type": "error", "message": "Rate-Limit erreicht – bitte kurz warten und erneut fragen."}
            )
        except anthropic.APIConnectionError:
            yield _sse({"type": "error", "message": "Claude-API nicht erreichbar (Netzwerk prüfen)."})
        except anthropic.APIStatusError as exc:
            log.exception("API-Fehler")
            yield _sse({"type": "error", "message": f"Claude-API-Fehler {exc.status_code}."})
        except ModelRateLimitError:
            yield _sse(
                {
                    "type": "error",
                    "message": "Kontingent des Sprachmodells erreicht (pro Minute oder Tag) – später erneut fragen.",
                }
            )
        except (ModelTimeoutError, httpx.TimeoutException, httpx2.TimeoutException):
            yield _sse(
                {
                    "type": "error",
                    "message": "Das Sprachmodell antwortet gerade nicht (überlastet) – bitte erneut versuchen.",
                }
            )
        except ModelConnectionError:
            yield _sse({"type": "error", "message": "Sprachmodell nicht erreichbar (Netzwerk prüfen)."})
        except ModelError as exc:
            # Google meldet einen falschen Key als 400 INVALID_ARGUMENT statt als 401
            if isinstance(exc, ModelAuthenticationError) or "API key not valid" in str(exc):
                yield _sse({"type": "error", "message": "API-Key ungültig (.env prüfen)."})
            else:
                log.exception("Fehler vom Sprachmodell")
                yield _sse({"type": "error", "message": "Fehler vom Sprachmodell – Details im Server-Log."})
        except Exception:
            log.exception("Agent-Fehler")
            yield _sse({"type": "error", "message": "Interner Fehler im Agenten – Details im Server-Log."})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
