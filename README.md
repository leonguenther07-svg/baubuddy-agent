# 🏗️ BauBuddy – KI-Agent für Baustellen-Unterlagen

BauBuddy beantwortet Fragen von Bauleitung und Polier **ausschließlich anhand der
Projektunterlagen** – Leistungsverzeichnis, Bauzeitenplan, Pläne, Baubeschreibung
und Besprechungsprotokolle – und belegt jede Antwort mit **wörtlichen Auszügen und
Fundstellen**.

> „Welche Betongüte hat die Bodenplatte?“ →
> **C25/30, XC2 laut Leistungsverzeichnis, Pos. 02.003.**
> Auszug: "02.003;Bodenplatte C25/30, XC2, d = 25 cm;24,8;m3" (Leistungsverzeichnis.csv, Zeile 6)

![BauBuddy Web-App](docs/img/chat.png)
*Web-App mit dem Testprojekt Grundschule: Antwort mit Auszügen, gemeldetem Widerspruch, Zitatprüfung und Bewertung.*

| Baustein | Technologie |
|---|---|
| Agent-Framework | [LangGraph](https://langchain-ai.github.io/langgraph/) (eigener `StateGraph` mit Tool-Schleife und Verifikationsknoten) |
| Sprachmodell | Google Gemini (`gemini-3.5-flash-lite`) über `langchain-google-genai`, alternativ Claude über `langchain-anthropic` |
| Suche | [Chroma](https://www.trychroma.com/) (Vektordatenbank, lokal) plus Stichwortsuche (BM25) |
| Embeddings | `fastembed` – mehrsprachiges Modell, läuft lokal (ONNX) |
| Tracing & Evaluation | [LangSmith](https://smith.langchain.com/) |
| Web-App | FastAPI + Vanilla-JS (Streaming per Server-Sent Events) |

---

## Inhalt

- [Funktionen](#funktionen)
- [Architektur](#architektur)
- [Schnellstart](#schnellstart)
- [Online nutzen (Web-App im Internet)](#online-nutzen-web-app-im-internet)
- [Nutzung](#nutzung)
- [Tracing mit LangSmith](#tracing-mit-langsmith)
- [Evaluation](#evaluation)
- [Projektstruktur](#projektstruktur)
- [Tests & Qualität](#tests--qualität)
- [Designentscheidungen](#designentscheidungen)
- [Grenzen](#grenzen)

---

## Funktionen

- **Dokumente hochladen**: PDF (mit Textebene), Excel, CSV, TXT, Markdown. Der
  Dokumenttyp (LV, Bauzeitenplan, Protokoll, Plan, Baubeschreibung) wird automatisch erkannt.
- **Belegte Antworten**: Jede Aussage mit Dokument, Fundstelle und wörtlichem Auszug.
  Ein Verifikationsschritt prüft *deterministisch*, ob jedes Zitat tatsächlich in den
  abgerufenen Quellen steht, und markiert sonst eine Warnung.
- **Terminlogik**: Soll-Termine aus dem Bauzeitenplan **und** in Protokollen gemeldete
  neue Termine; Konflikte mit Folgevorgängen werden als Schlussfolgerung gekennzeichnet.
- **Offene Punkte** aus Protokollen als Tabelle (Thema, Punkt, Zuständigkeit, Frist, Quelle).
- **Zeitplan als Balkendiagramm** direkt im Chat.
- **Rückfragen mit Gedächtnis** („Farbe der Fenster?“ → „Und innen?“) über den LangGraph-Checkpointer.
- **Widersprüche melden**: Nennen Plan, LV und Baubeschreibung verschiedene Werte, zeigt BauBuddy
  alle mit Quelle und verweist an die Bauleitung, statt selbst zu entscheiden.
- **Ehrlich bei fehlenden Belegen**: „Dafür gibt es in den Unterlagen keinen ausreichenden Beleg.“
- **Echte Ausschreibungs-LVs**: Positionen, bei denen Kurztext, Langtext und Menge untereinander
  stehen, werden zusammengesetzt; wiederholte Kopf- und Fußzeilen fallen weg.
- **Bewertung mit Sternen** unter jeder Antwort (lokal gespeichert und in LangSmith sichtbar).
- **Handy und Tablet**: Die Web-App passt sich an kleine Bildschirme an.

## Architektur

```mermaid
flowchart LR
    subgraph Web["Web-App / CLI"]
        UI[Browser-Chat] -->|SSE| API[FastAPI]
        CLI[baubuddy CLI]
    end
    API --> SVC[BauBuddy-Service]
    CLI --> SVC
    SVC --> G

    subgraph G["LangGraph StateGraph"]
        direction LR
        S((START)) --> A[agent<br/>LLM + Tools]
        A -->|tool_calls| T[tools<br/>ToolNode]
        T --> A
        A -->|fertig| V[verify<br/>Zitatprüfung]
        V --> E((END))
    end

    T --> TL1[search_documents]
    T --> TL2[lookup_lv_position]
    T --> TL3[get_schedule]
    T --> TL4[check_schedule_conflicts]
    T --> TL5[list_open_points]
    T --> TL6[list_documents]

    TL1 --> VDB[(Chroma<br/>Vektordatenbank)]
    TL2 & TL3 & TL4 & TL5 & TL6 --> MAN[(Dokument-Manifest<br/>Volltext + Fundstellen)]
    ING[Ingestion<br/>Loader → Chunking → Embeddings] --> VDB
    ING --> MAN
    G -. Traces .-> LS[[LangSmith]]
```

**Zwei Wissensquellen, bewusst getrennt:**

1. **Suche** für Fragen in Freitext („Welche Heizung ist geplant?“): Vektordatenbank (Chroma) für die
   Bedeutung und Stichwortsuche (BM25) für exakte Bezeichnungen wie „Raum 1.09“ oder „HA 92“.
2. **Strukturierte Fachlogik** (`domain.py`) für alles, was exakt sein muss: LV-Positionen,
   Termine, gemeldete Terminänderungen, Konflikte, offene Punkte. Diese Werte werden per
   Parser aus den Quellzeilen gelesen – das Sprachmodell muss sie nicht „erraten“.

Das Sprachmodell entscheidet im Knoten `agent`, welche Tools es (auch parallel) aufruft. Nach der
finalen Antwort prüft der Knoten `verify`, ob alle Zitate wörtlich belegt sind.
Details: [docs/architecture.md](docs/architecture.md).

### Die Tools

| Tool | Zweck |
|---|---|
| `search_documents(query, doc_type?, k?)` | Suche nach Bedeutung und Stichwort, optional nach Dokumenttyp gefiltert |
| `lookup_lv_position(position?, keyword?)` | Exakte LV-Abfrage nach Positionsnummer oder Stichwort inkl. Menge, Einheit und Langtext |
| `get_schedule(task?)` | Bauzeitenplan + in Protokollen gemeldete neue Termine (mit Protokolldatum) |
| `check_schedule_conflicts()` | Überschneidungen gemeldeter Verzögerungen mit Folgevorgängen |
| `list_open_points()` | Offene Punkte aus Protokollen mit Zuständigkeit und Frist |
| `list_documents()` | Übersicht der geladenen Unterlagen |

## Schnellstart

Voraussetzungen: Python ≥ 3.11, ein [Gemini-API-Key](https://aistudio.google.com/apikey) (kostenloses
Kontingent genügt) oder ein [Claude-API-Key](https://platform.claude.com/settings/keys), optional ein [LangSmith-API-Key](https://smith.langchain.com/).

```bash
git clone https://github.com/<dein-account>/baubuddy-agent.git
cd baubuddy-agent
make install                 # legt .venv an und installiert alles
cp .env.example .env         # API-Keys eintragen
make ingest                  # Beispielprojekt in die Vektordatenbank laden
make serve                   # Web-App auf http://localhost:8000
```

Ohne `make` (z. B. unter Windows):

```bash
python -m venv .venv
.venv\Scripts\activate        # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
copy .env.example .env        # macOS/Linux: cp .env.example .env
baubuddy ingest data/sample
baubuddy serve
```

Beim ersten Start lädt `fastembed` das Embedding-Modell (~220 MB) einmalig herunter.

### Google Gemini einrichten (kostenloses Kontingent)

Key unter [aistudio.google.com/apikey](https://aistudio.google.com/apikey) erstellen und in `.env` eintragen:

```dotenv
BAUBUDDY_PROVIDER=google
GOOGLE_API_KEY=...
BAUBUDDY_MODEL=gemini-3.5-flash-lite
```

Das kostenlose Kontingent ist pro Modell, Minute und Tag begrenzt; eine Frage braucht meist 2–4
Anfragen. Gemessen im Dezember 2026: `gemini-3.5-flash-lite` 15 Anfragen/Minute, `gemini-helium`
nur 5/Minute und 20/Tag (reicht für etwa 7 Fragen am Tag). Laut den
[Gemini-API-Bedingungen](https://ai.google.dev/gemini-api/terms) darf eine App, die anderen
Nutzern im EWR bereitgestellt wird, nur die bezahlte Variante verwenden – der kostenlose Key
ist also für die lokale Entwicklung gedacht.

### Mit Docker

```bash
cp .env.example .env   # Keys eintragen
docker compose up --build
```

## Online nutzen (Web-App im Internet)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/leonguenther07-svg/baubuddy-agent)

1. Auf den Button klicken und mit GitHub bei [Render](https://render.com) anmelden.
2. Render liest `render.yaml` und fragt drei Werte ab:
   - `GOOGLE_API_KEY` – dein Gemini-API-Key (für andere Nutzer im EWR nur mit Abrechnung)
   - `BAUBUDDY_ACCESS_PASSWORD` – ein selbst gewähltes Passwort für die Web-App
   - `LANGSMITH_API_KEY` – für das Tracing (optional)
3. **Deploy Blueprint** klicken. Nach dem Build (einige Minuten) ist die App unter
   `https://baubuddy-xxxx.onrender.com` erreichbar. Der Browser fragt nach dem Passwort
   (Benutzername beliebig); das Beispielprojekt ist bereits geladen.

Hinweise:

- **Passwort unbedingt setzen** – sonst kann jeder mit dem Link deinen API-Key verbrauchen.
- Im kostenlosen Tarif schläft der Dienst nach 15 Minuten ohne Nutzung ein; der erste Aufruf
  danach dauert etwa eine Minute. Hochgeladene Dateien gehen bei einem Neustart verloren
  (kein dauerhafter Speicher im Free-Tarif). Reicht der Arbeitsspeicher (512 MB) nicht,
  in den Render-Einstellungen auf *Starter* wechseln.
- Das Docker-Image läuft genauso auf jeder anderen Plattform, die Container ausführt
  (Railway, Fly.io, Azure Container Apps …); der Port wird über `$PORT` übernommen.

### Browser-Demo ohne Server

`web-artifact/index.html` ist eine eigenständige Browser-Version des Agenten
(dieselben sechs Tools, derselbe Prompt, dieselbe Zitatprüfung), die als Claude-Artifact
läuft: [BauBuddy Agent auf claude.ai](https://claude.ai/artifact/MLrAgr7irx2wjomrwGDPmb).
Sie nutzt **kein** LangGraph, keine Vektordatenbank (Stichwortsuche statt Embeddings) und
kein LangSmith-Tracing – die vollständige Architektur ist die Python-Anwendung oben.

## Nutzung

### Web-App

`http://localhost:8000` öffnen → ein Beispielprojekt laden, **Grundschule** oder **Haus Lindenweg** (oder
eigene Dateien unter *Unterlagen* hochladen) → Fragen stellen. Während der Agent arbeitet, zeigt die App live,
welche Tools er aufruft; unter der Antwort steht, wie viele Zitate wörtlich belegt sind.

Beispielfragen zur (frei erfundenen) [Grundschule „Am Weinberg“](docs/testprojekt-grundschule.md):

- Aus welchem Beton ist die Bodenplatte im Erdgeschoss und wie dick ist sie? *(→ Widerspruch)*
- Welcher Bodenbelag kommt in die Bücherei?
- Welche Folgen hat die verspätete Fenstermontage im Erdgeschoss für andere Vorgänge?
- Was kostet der Aufzug? *(→ kein Beleg)*

Beispielfragen zum (frei erfundenen) kleinen Projekt „Haus Lindenweg“:

- Welche Betongüte hat die Bodenplatte?
- Welche Farbe haben die Fenster? → *Und innen?*
- Wann ist das Mauerwerk EG fertig? Hat das Auswirkungen?
- Welche Punkte sind noch offen?
- Erstelle einen Zeitplan als Tabelle.
- Welche Dachneigung hat das Haus? / Wer liefert die Treppe? *(→ kein Beleg)*

### Kommandozeile

```bash
baubuddy ingest pfad/zu/unterlagen/      # Ordner oder einzelne Dateien
baubuddy docs                            # geladene Unterlagen
baubuddy ask "Welche Punkte sind noch offen?"
baubuddy chat                            # interaktiver Chat mit Gedächtnis
baubuddy clear                           # alles löschen
```

### LangGraph Studio

```bash
make studio        # = langgraph dev
```

Öffnet den Graphen in LangGraph Studio – dort lassen sich Knoten, State und Tool-Aufrufe
Schritt für Schritt nachvollziehen.

### REST-API

| Methode | Pfad | Beschreibung |
|---|---|---|
| `GET` | `/api/health` | Status, Modell, Tracing, Anzahl Dokumente/Chunks |
| `GET` | `/api/documents` | Liste der Unterlagen |
| `GET` | `/api/documents/{name}` | Inhalt mit Fundstellen |
| `POST` | `/api/documents` | Upload (multipart, Feld `files`) |
| `DELETE` | `/api/documents/{name}` | Dokument entfernen |
| `POST` | `/api/demo?project=grundschule` | Beispielprojekt laden (`grundschule` oder `lindenweg`); eigene Dateien bleiben |
| `POST` | `/api/chat` | `{"question": "...", "thread_id": "..."}` → Server-Sent Events |
| `POST` | `/api/feedback` | Antwort mit 1–5 Sternen bewerten |
| `GET` | `/api/feedback` | Anzahl und Mittelwert der Bewertungen |

Interaktive API-Doku: `http://localhost:8000/docs`.

## Tracing mit LangSmith

In `.env`:

```dotenv
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=lsv2_...
LANGSMITH_PROJECT=baubuddy-agent
# Nur wenn das Konto nicht in der Standardregion (GCP US) liegt, sonst meldet LangSmith 403:
# LANGSMITH_ENDPOINT=https://eu.api.smith.langchain.com    (EU)
# LANGSMITH_ENDPOINT=https://aws.api.smith.langchain.com   (AWS US)
```

Jede Frage erzeugt in LangSmith einen Trace `BauBuddy` mit:

- allen Graph-Knoten (`agent`, `tools`, `verify`) und jedem Modellaufruf (Prompt, Antwort, Tokens, Latenz),
- jedem Tool-Aufruf mit Argumenten und Ergebnis,
- der Vektorsuche als eigener `retriever`-Span (`vector_search`) und dem Einlesen von Dokumenten (`ingest_document`),
- Metadaten `thread_id` und `model` – LangSmith gruppiert so alle Fragen eines Chats als **Thread**.

## Evaluation

Drei Testsätze mit erwarteten Kernaussagen:

| `--project` | Fragen | Zweck |
|---|---|---|
| `grundschule` (Standard) | 20 | großes Projekt mit Widersprüchen, überholten Terminen und langem LV |
| `lindenweg` | 20 | kleines Projekt mit 5 Dateien |
| `formulierungen` | 15 | 5 Fragen in je 3 Schreibweisen: ganzer Satz, Tippfehler, Stichworte |

`evals/run_eval.py` legt daraus ein LangSmith-Dataset an und bewertet den Agenten mit
sechs Evaluatoren:

| Evaluator | Prüft |
|---|---|
| `correct` | Antwort enthält **alle** erwarteten Kernaussagen (Ziel: ≥ 90 % der Fragen) |
| `contains_expected` | Anteil der erwarteten Kernaussagen (z. B. „C25/30“, „11.12.2026“) in der Antwort |
| `has_source` | Fachantwort enthält mindestens einen Auszug mit Quelle |
| `in_time` | Antwort in unter 30 Sekunden |
| `quotes_verified` | Anteil der wörtlich belegten Zitate |
| `used_expected_tool` | Der Agent hat das fachlich richtige Tool verwendet |

```bash
# Modelle vergleichen: je Lauf ein eigenes Experiment und eine eigene Ablage
python evals/run_eval.py --model gemini-3.5-flash-lite
python evals/run_eval.py --model gemini-3.1-flash-lite
# Prompts vergleichen: ausführlicher Prompt gegen drei Sätze
python evals/run_eval.py --prompt einfach
```

`--rpm` (Standard 15) hält das Minutenlimit des Modells ein; die Wartezeit zählt nicht zur
gemessenen Antwortzeit. Aussetzer des Anbieters (Kontingent, Überlastung) werden wiederholt und als
`retries` ausgewiesen. Alle Antworten liegen unter `evals/results/<projekt>_<modell>_<prompt>.json`.
Ergebnisse und Prompt-Fassungen: [docs/promptverlauf.md](docs/promptverlauf.md).

Die Ergebnisse erscheinen in LangSmith unter *Datasets & Experiments* und sind zwischen
Versionen (Prompt, Modell, Effort) vergleichbar.

## Projektstruktur

```
baubuddy-agent/
├── src/baubuddy/
│   ├── agent/
│   │   ├── graph.py          # LangGraph StateGraph (agent → tools → verify)
│   │   ├── prompts.py        # System-Prompt
│   │   └── verification.py   # deterministische Zitatprüfung
│   ├── ingestion/
│   │   ├── loaders.py        # PDF/Excel/CSV/TXT → Abschnitte mit Fundstellen, Typerkennung
│   │   └── splitter.py       # zeilenbewusstes Chunking
│   ├── api/
│   │   ├── app.py            # FastAPI (Upload, Chat-Streaming)
│   │   └── static/           # Web-Oberfläche
│   ├── domain.py             # Fachlogik: LV, Termine, Konflikte, offene Punkte
│   ├── tools.py              # die sechs Agent-Tools
│   ├── store.py              # Manifest + Chroma-Vektordatenbank, Mischung beider Suchen
│   ├── keyword_index.py      # Stichwortsuche (BM25)
│   ├── feedback.py           # Sternebewertung (lokal + LangSmith)
│   ├── embeddings.py         # fastembed (Standard) / Hashing (offline)
│   ├── service.py            # Anwendungsschicht + LangSmith-Konfiguration
│   ├── config.py             # Einstellungen aus .env
│   └── cli.py                # Kommandozeile
├── data/sample/              # kleines Beispielprojekt „Haus Lindenweg“ (erfunden)
├── data/grundschule/         # großes Testprojekt „Am Weinberg“ (erfunden)
├── scripts/build_grundschule.py  # erzeugt das große Testprojekt
├── evals/                    # LangSmith-Evaluation
├── tests/                    # pytest (laufen ohne API-Key)
├── docs/                     # Architektur, Testprojekt, Promptverlauf
├── langgraph.json            # LangGraph Studio / Server
├── render.yaml               # Deploy-Konfiguration für Render
├── web-artifact/index.html   # Browser-Demo als Claude-Artifact
├── Dockerfile, docker-compose.yml, Makefile
└── .github/workflows/ci.yml  # Lint + Tests
```

## Tests & Qualität

```bash
make test    # pytest
make lint    # ruff
```

Die Tests laufen **ohne API-Key und ohne Netz**: Sie nutzen Hashing-Embeddings und ein
skriptgesteuertes Fake-Modell, das echte Tool-Aufrufe durch den Graphen schickt. Getestet
werden Loader, Chunking, Fachlogik, alle Tools, der komplette Graph inkl. Verifikation und
Gedächtnis sowie die REST-API. GitHub Actions führt Lint und Tests bei jedem Push aus.

## Designentscheidungen

- **Eigener `StateGraph` statt Fertig-Agent** – so ist der Verifikationsschritt ein
  sichtbarer Knoten im Graphen (und im Trace), und ein Iterationslimit verhindert Endlosschleifen.
- **Deterministische Fachlogik neben RAG** – Termine und LV-Positionen sind auf der Baustelle
  haftungsrelevant. Sie kommen aus Parsern mit Quellzeile, nicht aus freier Textgenerierung.
- **Zitatprüfung nach der Antwort** – Halluzinierte Belege werden erkannt und in der UI markiert.
- **Lokale Embeddings** – Unterlagen werden für die Suche nicht an einen Drittanbieter geschickt;
  nur die für eine Antwort relevanten Auszüge gehen an den Anbieter des Sprachmodells.
- **Zwei Suchen statt einer** – Die reine Vektorsuche fand im großen Projekt bei 14 Testanfragen nur
  6-mal alle nötigen Stellen, zusammen mit Stichwortsuche, kürzeren Abschnitten und höchstens zwei
  Treffern je Dokument 14-mal. An diesen Anfragen wurde auch entwickelt, neue können schwerer sein.
- **Claude-Konfiguration (Alternative)** – `claude-opus-5-5` mit adaptivem Denken und einstellbarem
  `effort` (Standard `medium`); serverseitiger Fallback, falls ein Sicherheitsfilter eine
  Anfrage ablehnt (abschaltbar über `BAUBUDDY_SERVER_FALLBACK=false`); Prompt-Caching für
  System-Prompt und Tool-Definitionen.

## Grenzen

- Gescannte PDFs ohne Textebene werden nicht gelesen (keine OCR).
- Die Typerkennung nutzt Dateinamen und Inhaltsmuster; ungewöhnliche Formate landen unter „sonstiges“
  und sind dann nur über die Vektorsuche erreichbar.
- Der Chat-Verlauf liegt im Arbeitsspeicher (`InMemorySaver`) und geht beim Neustart verloren;
  für den Produktivbetrieb bietet LangGraph z. B. einen SQLite- oder Postgres-Checkpointer.
- Aus Plänen wird nur Text gelesen, keine Zeichnung: Maße, die nicht beschriftet sind, fehlen.
- Beide Beispielprojekte sind frei erfunden.

## Lizenz

MIT – siehe [LICENSE](LICENSE).
