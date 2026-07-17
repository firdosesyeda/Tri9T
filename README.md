# Tri9T CT-200 Document Intelligence API

A backend that turns the CardioTrack CT-200 device manual into a browsable,
structured, **versioned** hierarchy tree, and generates LLM-powered QA
test-case ideas from user-selected sections — while keeping traceability
valid (and honestly flagged) as the document changes.

Built for the Tri9T AI Engineering Internship assignment.

---

## ⚠️ About the input data

The assignment references a `data/` package (`ct200_manual.pdf`,
`ct200_manual_v2.pdf`) that was **not provided** — only the assignment brief
PDF was. A synthetic stand-in CT-200 manual was generated
(`data/ct200_manual_v1.pdf` and `data/ct200_manual_v2.pdf`, via
`scripts/generate_manual_pdfs.py`) that deliberately contains the structural
irregularities the assignment expects the parser to survive: duplicate heading
text under different parents, an unnumbered heading, a numbering gap, real
tables, a page break mid-section, and a wrapped multi-line title. v2 changes
a numeric threshold, renames a heading, removes a section, and adds a new one
— specifically to exercise versioning/staleness.

**The parsing/versioning/staleness code does not know or care that this data
is synthetic** — point it at the real files under the same names and it works
unchanged.

---

## Stack

| Layer | Technology |
|---|---|
| API server | FastAPI + Pydantic + Uvicorn |
| Database | SQLAlchemy + SQLite (`ct200.db`) |
| Generation store | JSON file (`nosql_store/generations.json`) — MongoDB stand-in |
| PDF parsing | `pdfplumber` |
| Fuzzy matching | `rapidfuzz` |
| LLM (default) | **Groq · Llama 3.3 70B Versatile** |
| LLM (fallback) | OpenAI · GPT-4o-mini, Anthropic · Claude Sonnet |
| Dashboard | Single-file `dashboard.html` served at `/` |

---

## Setup

### 1. Install dependencies

```powershell
# Windows (system Python — recommended)
python -m pip install -r requirements.txt
```

```bash
# Linux / macOS
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Set environment variables

| Variable | Default | Purpose |
|---|---|---|
| `GROQ_API_KEY` | *(unset)* | **Primary** — required for LLM generation (Groq Llama 3.3) |
| `OPENAI_API_KEY` | *(unset)* | Fallback if `LLM_PROVIDER=openai` |
| `ANTHROPIC_API_KEY` | *(unset)* | Fallback if `LLM_PROVIDER=anthropic` |
| `LLM_PROVIDER` | `groq` | Active LLM provider: `groq` / `openai` / `anthropic` |
| `GROQ_MODEL` | `llama-3.3-70b-versatile` | Model used when `LLM_PROVIDER=groq` |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model used when `LLM_PROVIDER=openai` |
| `ANTHROPIC_MODEL` | `claude-sonnet-4-6` | Model used when `LLM_PROVIDER=anthropic` |
| `LLM_MAX_RETRIES` | `2` | Retries on malformed/invalid structured LLM output |
| `DATABASE_URL` | `sqlite:///./ct200.db` | SQLAlchemy DB URL |
| `NOSQL_STORE_DIR` | `./nosql_store` | Directory for the JSON generation store |

Without an API key set, `/generate` returns a `status: "failed"` generation
record with a clear error message instead of crashing — this is deliberate
(see APPROACH.md §4).

### 3. (Re-)generate the demo manual PDFs

Already committed under `data/`, but to regenerate:

```bash
python scripts/generate_manual_pdfs.py
```

---

## Running the project

### Start the API server

```powershell
# Windows
$env:GROQ_API_KEY = "your-groq-key-here"
$env:PYTHONUTF8 = "1"
uvicorn app.main:app --port 8000 --reload
```

```bash
# Linux / macOS
export GROQ_API_KEY="your-groq-key-here"
uvicorn app.main:app --port 8000 --reload
```

> **If port 8000 is already in use (Windows):**
> ```powershell
> Stop-Process -Id (Get-NetTCPConnection -LocalPort 8000 | Where-Object { $_.OwningProcess -gt 0 } | Select-Object -ExpandProperty OwningProcess -Unique) -Force
> ```

### Available URLs

| URL | Description |
|---|---|
| `http://127.0.0.1:8000` | **Interactive dashboard** (full UI) |
| `http://127.0.0.1:8000/docs` | Swagger / OpenAPI interactive docs |
| `http://127.0.0.1:8000/redoc` | ReDoc API reference |

### Run the test suite

```powershell
$env:PYTHONUTF8 = "1"
pytest tests/ -v
```

**19 tests — all pass** covering: parser edge cases (duplicate headings,
unnumbered heading, numbering gaps, table extraction, wrapped title, page-break
survival), cross-version matching (unchanged / renamed / content-changed /
removed / added / duplicate-disambiguation), LLM retry/failure paths
(provider-agnostic mocks, no real API key required), and a full API
integration flow.

### Run the programmatic end-to-end demo

```powershell
$env:PYTHONUTF8 = "1"
python scripts/demo_flow.py
```

Exercises the complete pipeline: ingest v1 → browse → search → select →
generate (Llama 3.3) → re-ingest v2 → diff → staleness flip → idempotent
resubmission.

---

## Using the Dashboard

Open `http://127.0.0.1:8000` in your browser.

### Ingest a PDF
1. Type a name in **"Document Name"** (e.g. `CT-200 Manual`).
2. Click **"Choose File"** → select `data/ct200_manual_v1.pdf`.
3. Click **"⬆ Ingest PDF"**.

### Generate QA Test Cases (one click — no IDs needed)
1. Click your document in the **"Documents"** list.
2. The **"Sections"** tab populates. Click on a section (e.g. `4.3 Error Codes`).
3. Click the purple **"⚡ Auto Generate Test Cases"** button in the sidebar.
4. Wait ~5 seconds. The dashboard automatically switches to **"Test Cases"**
   and displays the Llama-generated test cases.

### Compare document versions (Diff)
1. With a document selected, click the **"🔀 Diff"** button next to any
   section in the Sections list.
2. The dashboard switches to the **"Diff"** tab and shows whether content
   changed between versions, with a summary of what changed.

---

## API surface

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | Serves the interactive dashboard HTML |
| `POST` | `/documents/{name}/ingest` | Ingest a PDF as a new version of `{name}` |
| `GET` | `/documents` | List documents + their versions |
| `GET` | `/documents/{id}/sections?version=` | Top-level sections (default: latest) |
| `GET` | `/nodes/{id}` | Node detail: body, table data, children, content_hash |
| `GET` | `/documents/{id}/search?q=&version=` | Search headings/body text |
| `GET` | `/nodes/{id}/diff?to_version=` | Has this node changed? Diff summary. |
| `POST` | `/selections` | Create a version-pinned named selection |
| `GET` | `/selections/{id}` | Fetch a selection |
| `POST` | `/generate` | Generate 3-5 QA test cases from a selection via LLM |
| `GET` | `/generations/{id}` | Fetch one generation, with live staleness status |
| `GET` | `/generations?selection_id=` | Retrieve all generations, with staleness |

---

## Repository layout

```
app/
  config.py         # LLM provider + model config (Groq / OpenAI / Anthropic)
  pdf_parser.py     # PDF → hierarchy tree (font/boldness/numbering heuristics)
  versioning.py     # cross-version node matching (exact path + fuzzy)
  ingest.py         # ties parser + matcher together, persists Node tree
  models.py         # SQLAlchemy: Document, DocumentVersion, Node, Selection, SelectionNode
  crud.py           # node serialization, diffing, staleness, selection-text reconstruction
  llm_client.py     # multi-provider LLM dispatcher, structured output validation, retries
  nosql_store.py    # JSON-file store for generations (Mongo stand-in)
  schemas.py        # Pydantic request/response + LLM output schema
  main.py           # FastAPI routes + CORS + dashboard serving at /
dashboard.html       # single-file interactive UI served at http://127.0.0.1:8000
tests/               # 19 tests: parser, versioning, LLM (mocked), full API flow
scripts/
  generate_manual_pdfs.py   # builds the synthetic v1/v2 fixtures
  demo_flow.py              # scripted end-to-end Python walkthrough (Windows-friendly)
  demo_flow.sh              # same as above in bash
postman/             # Postman collection mirroring demo_flow.sh
data/                # ct200_manual_v1.pdf / ct200_manual_v2.pdf
APPROACH.md          # data model, parsing/versioning rationale, LLM design, decision log
```

See `APPROACH.md` for the full engineering writeup: parsing approach and edge
cases, versioning strategy and failure modes, LLM prompt design, multi-provider
integration, and the required decision log.
