# Tri9T CT-200 Document Intelligence API

A backend that turns the CardioTrack CT-200 device manual into a browsable,
structured, **versioned** hierarchy tree, and generates LLM-powered QA
test-case ideas from user-selected sections — while keeping traceability
valid (and honestly flagged) as the document changes.

Built for the Tri9T AI Engineering Internship assignment.

## ⚠️ About the input data

The assignment references a `data/` package (`ct200_manual.pdf`,
`ct200_manual_v2.pdf`) that was **not provided** to me — only the assignment
brief PDF was. To build and test against something real, I generated a
synthetic stand-in CT-200 manual (`data/ct200_manual_v1.pdf` and
`data/ct200_manual_v2.pdf`, via `scripts/generate_manual_pdfs.py`) that
deliberately contains the structural irregularities the assignment expects
the parser to survive: duplicate heading text under different parents, an
unnumbered heading, a numbering gap, real tables, a page break mid-section,
and a wrapped multi-line title. v2 changes a numeric threshold, renames a
heading, removes a section, and adds a new one, specifically to exercise
versioning/staleness. Full details and rationale are in
`scripts/generate_manual_pdfs.py`'s module docstring and in `APPROACH.md`.
**The parsing/versioning/staleness code does not know or care that this data
is synthetic** — point it at the real files under the same names and it
works unchanged.

## Stack

- FastAPI + Pydantic + SQLAlchemy + SQLite — document tree, versions, selections
- A local JSON file (`nosql_store/generations.json`) standing in for MongoDB
  — this sandbox had no network path to a Mongo instance/Atlas; see
  `app/nosql_store.py` docstring and APPROACH.md for the justification and
  the (small) migration path to real `pymongo` if needed
- `pdfplumber` for PDF parsing, `rapidfuzz` for fuzzy version matching
- Anthropic Messages API for QA test-case generation (bring your own key)

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### Environment variables

| Var | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./ct200.db` | SQLAlchemy DB URL |
| `NOSQL_STORE_DIR` | `./nosql_store` | Directory for the JSON generation store |
| `ANTHROPIC_API_KEY` | *(unset)* | Required for `/generate` to actually call the LLM |
| `ANTHROPIC_MODEL` | `claude-sonnet-4-6` | Model used for generation |
| `LLM_MAX_RETRIES` | `2` | Retries on malformed/invalid structured LLM output |

Without `ANTHROPIC_API_KEY` set, `/generate` still works end-to-end and
returns a `status: "failed"` generation record with a clear error message
instead of crashing — this is deliberate (see APPROACH.md decision log #1).

### (Re-)generate the demo manual PDFs

Already committed under `data/`, but to regenerate:

```bash
python3 scripts/generate_manual_pdfs.py
```

### Run the API

```bash
uvicorn app.main:app --reload --port 8000
```

Interactive docs: `http://127.0.0.1:8000/docs`

### Run tests

```bash
pytest tests/ -v
```

19 tests covering: parser irregularities (duplicate headings, unnumbered
heading, numbering gaps, table extraction, wrapped title, page-break
survival), cross-version matching (unchanged/renamed/content-changed/
removed/added/duplicate-disambiguation), LLM retry/failure paths (mocked,
no API key required), and a full API integration flow.

## Triggering the v1 → v2 re-ingestion flow specifically

```bash
curl -X POST "http://127.0.0.1:8000/documents/CT-200%20Manual/ingest" \
  -F "file=@data/ct200_manual_v1.pdf"

curl -X POST "http://127.0.0.1:8000/documents/CT-200%20Manual/ingest" \
  -F "file=@data/ct200_manual_v2.pdf"
```

Same `document_name` in the URL path ⇒ same `Document` row, new
`DocumentVersion` (`version_number` auto-increments). v1 is never deleted or
mutated. Or just run the scripted version:

```bash
uvicorn app.main:app --port 8000 &
./scripts/demo_flow.sh
```

This exercises the entire flow end to end: ingest v1 → browse → search →
select → generate → **re-ingest v2** → diff → **retrieve the earlier
generation again and watch it flip to `stale`** → idempotent resubmission.
A Postman collection with the same steps is in `postman/`.

## API surface

| Method | Path | Purpose |
|---|---|---|
| POST | `/documents/{name}/ingest` | Ingest a PDF as a new version of `{name}` |
| GET | `/documents` | List documents + their versions |
| GET | `/documents/{id}/sections?version=` | Top-level sections (default: latest) |
| GET | `/nodes/{id}` | Node detail: body, table data, children, content_hash |
| GET | `/documents/{id}/search?q=&version=` | Search headings/body text |
| GET | `/nodes/{id}/diff?to_version=` | Has this node changed? Diff summary. |
| POST | `/selections` | Create a version-pinned named selection |
| GET | `/selections/{id}` | Fetch a selection |
| POST | `/generate` | Generate 3-5 QA test cases from a selection |
| GET | `/generations/{id}` | Fetch one generation, with live staleness status |
| GET | `/generations?selection_id=` / `?node_id=` | Retrieve generations, with live staleness status |

## Repository layout

```
app/
  pdf_parser.py     # PDF -> hierarchy tree (font/boldness/numbering heuristics)
  versioning.py     # cross-version node matching (exact path + fuzzy)
  ingest.py         # ties parser + matcher together, persists Node tree
  models.py         # SQLAlchemy: Document, DocumentVersion, Node, Selection, SelectionNode
  crud.py           # node serialization, diffing, staleness, selection-text reconstruction
  llm_client.py     # Anthropic call, structured-output validation, retries
  nosql_store.py    # JSON-file store for generations (Mongo stand-in)
  schemas.py        # Pydantic request/response + LLM output schema
  main.py           # FastAPI routes
tests/               # 19 tests: parser, versioning, LLM, full API flow
scripts/
  generate_manual_pdfs.py  # builds the synthetic v1/v2 fixtures
  demo_flow.sh             # scripted end-to-end curl walkthrough
postman/             # Postman collection mirroring demo_flow.sh
data/                # the synthetic ct200_manual_v1.pdf / v2.pdf
APPROACH.md          # data model, parsing/versioning rationale, decision log
```

See `APPROACH.md` for the full engineering writeup: parsing approach and
edge cases found/fixed, versioning strategy and its known failure modes,
LLM prompt design, and the required decision log.
