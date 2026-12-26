"""Stichwortsuche (BM25) als Ergänzung zur Vektorsuche.

Embeddings finden Umschreibungen, übersehen aber exakte Angaben wie "W-14", "T30-RS" oder
"5.4.12". BM25 bewertet genau solche seltenen Begriffe hoch. Beide Ranglisten werden in
``DocumentStore.search`` zusammengeführt.
"""

from __future__ import annotations

import math
import re
from collections import Counter

_WORD_RE = re.compile(r"[\wäöüß]+(?:[.,/\-][\wäöüß]+)*")
_ENDINGS = ("en", "er", "es", "em", "e", "n", "s")
_STOP = frozenset(
    re.findall(
        r"\w+",
        "der die das den dem des ein eine einer eines einem einen und oder ist sind wird werden hat haben "
        "in im an am auf aus bei mit von vom zu zum zur für nach über unter welche welcher welches welchen "
        "was wie wo wann wer gibt es laut als auch nicht noch",
    )
)

# In Plänen und Raumbüchern stehen Kürzel, in Fragen und Texten das ganze Wort
_FLOOR_RE = re.compile(r"\b(erd|ober|unter|keller|dach)gescho(?:ss|ß)(?:es)?\b")


def tokenize(text: str) -> list[str]:
    tokens = []
    text = _FLOOR_RE.sub(lambda m: m[1][0] + "g", text.lower())
    for word in _WORD_RE.findall(text):
        if word in _STOP:
            continue
        if word.isalpha() and len(word) > 5:  # einfache Beugung: Bodenplatten → Bodenplatt
            word = next((word[: -len(e)] for e in _ENDINGS if word.endswith(e)), word)
        tokens.append(word)
    return tokens


class KeywordIndex:
    def __init__(self, texts: dict[str, str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self._tf = {i: Counter(tokenize(t)) for i, t in texts.items()}
        self._len = {i: sum(c.values()) for i, c in self._tf.items()}
        self._avg = (sum(self._len.values()) / len(self._len)) if self._len else 1.0
        self._df = Counter(w for c in self._tf.values() for w in c)

    def search(self, query: str, k: int) -> list[str]:
        """IDs der besten Treffer, beste zuerst; nur Texte mit mindestens einem Suchwort."""
        n, scores = len(self._tf), {}
        for i, tf in self._tf.items():
            score = 0.0
            for w in set(tokenize(query)):
                if f := tf.get(w):
                    idf = math.log(1 + (n - self._df[w] + 0.5) / (self._df[w] + 0.5))
                    norm = self.k1 * (1 - self.b + self.b * self._len[i] / self._avg)
                    score += idf * f * (self.k1 + 1) / (f + norm)
            if score:
                scores[i] = score
        return sorted(scores, key=scores.__getitem__, reverse=True)[:k]
