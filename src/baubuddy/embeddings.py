"""Embedding-Modelle.

* ``fastembed`` (Standard): mehrsprachiges Sentence-Transformer-Modell, läuft
  lokal über ONNX – kein zusätzlicher API-Key, Daten bleiben auf dem Rechner.
* ``hash``: deterministische, lexikalische Embeddings (Zeichen-N-Gramme). Ohne
  Download nutzbar; dient für Tests, CI und Offline-Betrieb.
"""

from __future__ import annotations

import hashlib
import math
import re
from functools import lru_cache

from langchain_core.embeddings import Embeddings


class FastEmbedEmbeddings(Embeddings):
    def __init__(self, model_name: str, cache_dir: str | None = None) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name=model_name, cache_dir=cache_dir)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


class HashingEmbeddings(Embeddings):
    """Bag-of-character-n-grams mit Hashing-Trick, L2-normalisiert."""

    def __init__(self, dim: int = 768, n: int = 4) -> None:
        self.dim, self.n = dim, n

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for word in re.findall(r"[\wäöüß/.,]+", text.lower()):
            token = f" {word} "
            grams = {token[i : i + self.n] for i in range(max(1, len(token) - self.n + 1))}
            for gram in grams:
                h = int(hashlib.md5(gram.encode()).hexdigest(), 16)
                vec[h % self.dim] += 1.0 if (h >> 64) & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


@lru_cache(maxsize=4)
def build_embeddings(kind: str, model_name: str, cache_dir: str | None = None) -> Embeddings:
    if kind == "hash":
        return HashingEmbeddings()
    return FastEmbedEmbeddings(model_name, cache_dir=cache_dir)
