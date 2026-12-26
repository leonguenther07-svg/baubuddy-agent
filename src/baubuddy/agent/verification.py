"""Prüfung, ob die Zitate ("Auszug: ...") wörtlich in den Tool-Ergebnissen stehen.

Manche Modelle schreiben statt "Auszug: ..." eine Liste mit Zitaten (* "..." (Quelle)).
Auch diese werden geprüft, sonst blieben erfundene Zitate dort unbemerkt.
"""

from __future__ import annotations

import re
from typing import TypedDict

_QUOTE_RE = re.compile(r'(?:Auszug:\**|^\s*(?:[*•-]|\d+\.))\s*[„"“»](.+?)[“”"«]\s*(?:\(|$)', re.M)


class Verification(TypedDict):
    quotes: int
    verified: int
    unverified: list[str]


def normalize(text: str) -> str:
    text = text.lower().replace("**", "").replace("²", "2").replace("³", "3")
    text = re.sub(r'[„“”"»«|;]', " ", text)
    return re.sub(r"\s+", " ", text).strip()


def verify_quotes(answer: str, evidence: str) -> Verification:
    corpus = normalize(evidence)
    quotes = [m.group(1) for m in _QUOTE_RE.finditer(answer)]
    unverified = []
    for quote in quotes:
        parts = [normalize(p) for p in re.split(r"\[?(?:…|\.\.\.)\]?", quote) if normalize(p)]
        if not parts or not all(p in corpus for p in parts):
            unverified.append(quote)
    return {"quotes": len(quotes), "verified": len(quotes) - len(unverified), "unverified": unverified}
