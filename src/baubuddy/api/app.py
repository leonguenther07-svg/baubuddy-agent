"""FastAPI-Backend der Web-App (Chat mit Streaming per Server-Sent Events)."""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import anthropic
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from baubuddy import __version__
from baubuddy.config import PROJECT_ROOT, get_settings
from baubuddy.ingestion.loaders import SUPPORTED_SUFFIXES, UnsupportedFormatError
from baubuddy.service import BauBuddy

log = logging.getLogger("baubuddy.api")
STATIC = Path(__file__).parent / "static"
MAX_UPLOAD_BYTES = 25 * 1024 * 1024

state: dict[str, BauBuddy] = {}


def bot() -> BauBuddy:
    if "bot" not in state:
        state["bot"] = BauBuddy(get_settings())
    return state["bot"]


@asynccontextmanager
async def lifespan(_: FastAPI):
    bot()
    yield


app = FastAPI(title="BauBuddy", version=__version__, lifespan=lifespan)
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
        "llm_configured": bool(b.settings.anthropic_api_key),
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
def load_demo() -> dict:
    docs = bot().store.add_directory(PROJECT_ROOT / "data" / "sample")
    return {"added": [_doc_info(d) for d in docs]}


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
        except Exception:
            log.exception("Agent-Fehler")
            yield _sse({"type": "error", "message": "Interner Fehler im Agenten – Details im Server-Log."})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
