# Architektur

## Datenfluss beim Hochladen (Ingestion)

```mermaid
sequenceDiagram
    participant U as Nutzer
    participant API as FastAPI
    participant L as Loader
    participant S as Splitter
    participant E as Embeddings (fastembed)
    participant C as Chroma
    participant M as Manifest (JSON)
    U->>API: POST /api/documents (Datei)
    API->>L: load_bytes(name, data)
    L-->>API: SourceDocument (Typ + Abschnitte mit Fundstelle)
    API->>S: chunk_document()
    S-->>API: Chunks (Text + source, doc_type, location)
    API->>E: embed_documents(chunks)
    E->>C: Vektoren + Metadaten speichern
    API->>M: Abschnitte für Fachlogik speichern
```

1. **Loader** (`ingestion/loaders.py`) lesen PDF seitenweise, Excel blattweise/zeilenweise,
   CSV und Text zeilenweise. Jeder Abschnitt bekommt eine Fundstelle („Seite 3“,
   „Blatt LV, Zeile 12“). Umgebrochene Zellen in Protokolltabellen werden wieder zusammengesetzt. Der Dokumenttyp wird über Dateiname und Inhaltsmuster erkannt.
2. **Splitter** (`ingestion/splitter.py`) fasst Zeilen zu Chunks von ca. 480 Zeichen mit
   Überlappung zusammen. Länger wäre nutzlos: Das Embedding-Modell liest nur 128 Tokens. Bei Tabellen (LV, Bauzeitenplan) wird die Kopfzeile in jeden
   Chunk übernommen, damit Spaltenbedeutungen erhalten bleiben.
3. **Embeddings** werden lokal mit einem mehrsprachigen Sentence-Transformer
   (`paraphrase-multilingual-MiniLM-L12-v2`, ONNX über fastembed) berechnet.
4. **Chroma** speichert Vektoren persistent (Kosinus-Distanz) mit Metadaten-Filtern
   nach `source` und `doc_type`. Daneben sucht ein **Stichwortindex** (`keyword_index.py`, BM25)
   nach exakten Bezeichnungen; beide Trefferlisten werden per Reciprocal Rank Fusion gemischt.
5. Das **Manifest** hält den Volltext abschnittsweise für die deterministischen Tools.

## Datenfluss bei einer Frage

```mermaid
sequenceDiagram
    participant U as Nutzer
    participant G as LangGraph
    participant A as agent (Gemini)
    participant T as tools
    participant V as verify
    U->>G: Frage + thread_id
    G->>A: System-Prompt + Verlauf
    A-->>G: tool_calls (z. B. get_schedule, check_schedule_conflicts)
    G->>T: Tools ausführen (parallel)
    T-->>G: Ergebnisse mit wörtlichen Auszügen
    G->>A: Verlauf + Tool-Ergebnisse
    A-->>G: Antwort mit Auszügen
    G->>V: Zitate gegen Tool-Ergebnisse prüfen
    V-->>U: Antwort + Verifikation (Streaming)
```

## State

```python
class AgentState(MessagesState):
    messages: list[AnyMessage]        # Verlauf (Reducer: anhängen)
    verification: Verification | None # {"quotes", "verified", "unverified"}
```

Der `InMemorySaver`-Checkpointer speichert den State je `thread_id`. Rückfragen
(„Und innen?“) sehen dadurch den bisherigen Verlauf. In LangGraph Studio / auf dem
LangGraph-Server übernimmt die Plattform die Persistenz (`make_graph()`).

## Schutzmechanismen

| Risiko | Gegenmaßnahme |
|---|---|
| Erfundene Fakten | System-Prompt verlangt Belege; Fachwerte kommen aus Parsern; Pflichtsatz bei fehlendem Beleg |
| Erfundene Zitate | `verify`-Knoten prüft jedes `Auszug: "…"` wörtlich gegen die Tool-Ergebnisse |
| Prompt-Injection in Dokumenten | Prompt kennzeichnet Unterlagen als Daten; Tools haben nur Lesezugriff |
| Endlosschleifen | Iterationslimit pro Frage (`BAUBUDDY_MAX_ITERATIONS`) + `recursion_limit` |
| Abgelehnte Anfragen (Sicherheitsfilter) | Serverseitiger Modell-Fallback (`fallbacks: "default"`) |
| XSS in der Web-App | Ausgabe ausschließlich über `textContent`, kein `innerHTML` |
| Große Uploads | Limit 25 MB pro Datei, Formatprüfung |

## Observability

LangChain/LangGraph senden bei `LANGSMITH_TRACING=true` automatisch Traces. Zusätzlich
sind `DocumentStore.add` (`ingest_document`) und `DocumentStore.search`
(`vector_search`, Typ `retriever`) mit `@traceable` instrumentiert. Jeder Lauf trägt die
Metadaten `thread_id` und `model`.
