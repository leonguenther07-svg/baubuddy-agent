"""Dokumentenablage: Volltext-Manifest (JSON) + Vektordatenbank (Chroma).

* Das Manifest hält jedes Dokument abschnittsweise mit Fundstellen. Daraus
  lesen die strukturierten Tools (LV, Bauzeitenplan, Protokolle) exakt.
* Chroma hält die Chunk-Embeddings für die semantische Suche; dazu kommt eine
  Stichwortsuche (BM25) für exakte Angaben wie Positions- oder Türnummern.
"""

from __future__ import annotations

import json
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from langchain_chroma import Chroma
from langsmith import traceable

from baubuddy.config import Settings, get_settings
from baubuddy.embeddings import build_embeddings
from baubuddy.ingestion.loaders import SUPPORTED_SUFFIXES, SourceDocument, load_bytes
from baubuddy.ingestion.splitter import chunk_document
from baubuddy.keyword_index import KeywordIndex

MAX_PER_SOURCE = 2  # Trefferplätze je Dokument, bevor andere Dokumente an der Reihe sind


@dataclass
class SearchHit:
    source: str
    doc_type: str
    location: str
    text: str
    score: float


def _spread_sources(ranked: list[str], source_of: Callable[[str], str | None], k: int) -> list[str]:
    """Erst höchstens MAX_PER_SOURCE Treffer je Dokument, danach auffüllen. Sonst verdrängt ein
    langes LV die übrigen Unterlagen, und Widersprüche zwischen Dokumenten blieben unbemerkt."""
    seen: Counter[str | None] = Counter()
    first, rest = [], []
    for i in ranked:
        seen[source_of(i)] += 1
        (first if seen[source_of(i)] <= MAX_PER_SOURCE else rest).append(i)
    return (first + rest)[:k]


class DocumentStore:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.settings.baubuddy_data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._docs: dict[str, SourceDocument] = self._read_manifest()
        self._keywords: dict[str | None, KeywordIndex] = {}  # je Dokumenttyp, bei Änderung verworfen
        embeddings = build_embeddings(
            self.settings.baubuddy_embeddings,
            self.settings.baubuddy_embedding_model,
            str(self.settings.model_cache_dir),
        )
        self._vectors = Chroma(
            collection_name=f"{self.settings.baubuddy_collection}_{self.settings.baubuddy_embeddings}",
            embedding_function=embeddings,
            persist_directory=str(self.settings.chroma_dir),
            collection_metadata={"hnsw:space": "cosine"},
        )

    # ------------------------------------------------------------------ Manifest
    def _read_manifest(self) -> dict[str, SourceDocument]:
        path = self.settings.manifest_path
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return {d["name"]: SourceDocument.from_dict(d) for d in data}

    def _write_manifest(self) -> None:
        self._keywords.clear()
        payload = [d.to_dict() for d in self._docs.values()]
        tmp = self.settings.manifest_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.settings.manifest_path)

    # ------------------------------------------------------------------ Schreiben
    @traceable(name="ingest_document", run_type="chain")
    def add(self, name: str, data: bytes) -> SourceDocument:
        doc = load_bytes(name, data)
        chunks = chunk_document(doc, self.settings.baubuddy_chunk_size, self.settings.baubuddy_chunk_overlap)
        with self._lock:
            if name in self._docs:
                self._delete_vectors(name)
            self._vectors.add_texts(
                texts=[c.text for c in chunks],
                metadatas=[c.metadata for c in chunks],
                ids=[f"{name}::{c.id}::{i}" for i, c in enumerate(chunks)],
            )
            self._docs[name] = doc
            self._write_manifest()
        return doc

    def add_path(self, path: str | Path) -> SourceDocument:
        path = Path(path)
        return self.add(path.name, path.read_bytes())

    def add_directory(self, directory: str | Path) -> list[SourceDocument]:
        files = sorted(p for p in Path(directory).iterdir() if p.suffix.lower() in SUPPORTED_SUFFIXES)
        return [self.add_path(p) for p in files]

    def _delete_vectors(self, name: str) -> None:
        self._vectors.delete(where={"source": name})

    def remove(self, name: str) -> bool:
        with self._lock:
            if name not in self._docs:
                return False
            self._delete_vectors(name)
            del self._docs[name]
            self._write_manifest()
            return True

    def clear(self) -> None:
        with self._lock:
            for name in list(self._docs):
                self._delete_vectors(name)
            self._docs.clear()
            self._write_manifest()

    # ------------------------------------------------------------------ Lesen
    def documents(self, doc_type: str | None = None) -> list[SourceDocument]:
        with self._lock:
            docs = list(self._docs.values())
        return [d for d in docs if doc_type is None or d.doc_type == doc_type]

    def get(self, name: str) -> SourceDocument | None:
        return self._docs.get(name)

    def chunk_count(self) -> int:
        return len(self._vectors.get(include=[])["ids"])

    @traceable(name="vector_search", run_type="retriever")
    def search(self, query: str, k: int = 6, doc_type: str | None = None) -> list[SearchHit]:
        if not self._docs:
            return []
        flt = {"doc_type": doc_type} if doc_type else None
        chunks = self._vectors.get(where=flt, include=["documents", "metadatas"])
        by_id = {
            i: (text, meta)
            for i, text, meta in zip(chunks["ids"], chunks["documents"], chunks["metadatas"], strict=True)
        }
        with self._lock:
            if doc_type not in self._keywords:
                self._keywords[doc_type] = KeywordIndex({i: text for i, (text, _) in by_id.items()})
            keywords = self._keywords[doc_type]
        pool = 4 * k
        by_meaning = [d.id for d in self._vectors.similarity_search(query, k=pool, filter=flt)]
        # Reciprocal Rank Fusion: Rang zählt, nicht die (unvergleichbaren) Punktwerte
        scores: dict[str, float] = {}
        for ranking in (by_meaning, keywords.search(query, pool)):
            for rank, i in enumerate(ranking):
                scores[i] = scores.get(i, 0.0) + 1 / (60 + rank)
        ranked = sorted((i for i in scores if i in by_id), key=scores.__getitem__, reverse=True)
        best = _spread_sources(ranked, lambda i: by_id[i][1].get("source"), k)
        return [
            SearchHit(
                source=by_id[i][1].get("source", "?"),
                doc_type=by_id[i][1].get("doc_type", "?"),
                location=by_id[i][1].get("location", "?"),
                text=by_id[i][0],
                score=round(scores[i] * 30, 3),  # 1.0 = in beiden Ranglisten auf Platz 1
            )
            for i in best
        ]
