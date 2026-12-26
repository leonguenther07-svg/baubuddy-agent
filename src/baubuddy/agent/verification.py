"""Prüfung, ob die Zitate ("Auszug: ...") wörtlich in den Tool-Ergebnissen stehen.

Manche Modelle schreiben statt "Auszug: ..." eine Liste mit Zitaten (* "..." (Quelle)).
Auch diese werden geprüft, sonst blieben erfundene Zitate dort unbemerkt. Ebenso zählt jedes
längere Zitat in einer Zeile, die eine Datei nennt (LV: "..." (LV.pdf, Seite 4)).
"""

from __future__ import annotations

import re
from typing import TypedDict

_QUOTE_RE = re.compile(r'(?:Auszug:\**|^\s*(?:[*•-]|\d+\.))\s*[„"“»](.+?)[“”"«]\s*(?:\(|$)', re.M)
_ANY_QUOTE_RE = re.compile(r'[„"“»]([^„“”"»«]{8,})[“”"«]')
_FILE_RE = re.compile(r"\.(?:pdf|xlsx|xlsm|csv|txt|md)\b", re.I)

# Auslassung ("…") oder Zeilenwechsel (" / "): Jeder Teil muss für sich wörtlich vorkommen
_GAP_RE = re.compile(r"\[?(?:…|\.\.\.)\]?|\s/\s")


class Verification(TypedDict):
    quotes: int
    verified: int
    unverified: list[str]


def normalize(text: str) -> str:
    text = text.lower().replace("**", "").replace("²", "2").replace("³", "3")
    text = re.sub(r'[„“”"»«|;]', " ", text)
    text = re.sub(r"\bpos\.\s", " ", text)  # steht oft nur im Tabellenkopf
    return re.sub(r"\s+", " ", text).strip()


def find_quotes(answer: str) -> list[str]:
    quotes = [m.group(1) for m in _QUOTE_RE.finditer(answer)]
    for line in answer.splitlines():
        if _FILE_RE.search(line):
            found = _ANY_QUOTE_RE.findall(line)
            quotes += [q for q in found if not any(q in known or known in q for known in quotes)]
    return quotes


def verify_quotes(answer: str, evidence: str) -> Verification:
    corpus = normalize(evidence)
    quotes = find_quotes(answer)
    unverified = []
    for quote in quotes:
        parts = [normalize(p) for p in _GAP_RE.split(quote) if normalize(p)]
        if not parts or not all(p in corpus for p in parts):
            unverified.append(quote)
    return {"quotes": len(quotes), "verified": len(quotes) - len(unverified), "unverified": unverified}
