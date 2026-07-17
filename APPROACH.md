# Approach Document — Tri9T CT-200 Assignment

## 0. A note on the input data

The assignment references a `data/` package (`ct200_manual.pdf`,
`ct200_manual_v2.pdf`) that was not provided — only the assignment brief.
I built a synthetic stand-in manual for the fictional CT-200
(`scripts/generate_manual_pdfs.py`) that deliberately contains the
structural irregularities the brief calls out (duplicate headings,
unnumbered heading, numbering gaps, tables, a page break mid-section) plus a
v2 that changes a numeric threshold, renames a heading, removes a section,
and adds one — specifically so the versioning/staleness logic has real
signal to work against. Everything below describes the actual engineering
process against that data; nothing about the parser or matcher is
data-specific, so pointing it at the real files (same filenames) requires no
code changes.

---

## 1. Data model

```
Document (1) ──< DocumentVersion (1) ──< Node (self-referential tree via parent_id)
                                              │
Selection ──< SelectionNode (node_id, version_id, logical_key, content_hash_at_selection)
```

- **Document**: logical identity (`name`). Stable across re-ingestion.
- **DocumentVersion**: one row per ingested PDF, `version_number` auto-
  increments per document. Never mutated or deleted.
- **Node**: one row per (heading-section | table), scoped to exactly one
  `DocumentVersion`. Self-referential `parent_id` for the tree. Carries
  `content_hash` (sha256 of heading+numbering+body+table data) for
  staleness/change detection, and `logical_key` — a UUID that is **shared
  across versions** by the same logical node (see section 3). A node whose
  `logical_key` exists in version N but not in the latest version is,
  by construction, "removed as of the latest version" — no separate
  tombstone table needed.
- **Selection / SelectionNode**: `SelectionNode` pins the exact
  `(node_id, version_id)` pair *and* snapshots `content_hash_at_selection`
  at creation time. Because `Node` rows are never mutated after creation
  (a re-ingestion always creates new rows for new/changed content, never
  edits an old version's rows), a selection's referenced text is
  structurally immutable — re-ingestion literally cannot retro-change what
  a past selection resolves to.
- **Generations** (LLM output) live in a separate JSON-file store keyed by
  id, linked to `selection_id` and to an explicit `source_nodes` list of
  `(node_id, version_id, logical_key, content_hash_at_generation)` — the
  same snapshot pattern as `SelectionNode`, so staleness can be recomputed
  at any time by comparing the snapshot hash to the *current* latest node
  for that `logical_key`.

---

## 2. PDF parsing / hierarchy reconstruction

### Approach chosen and why

`pdfplumber`, using a **font-driven** heuristic rather than a
numbering-driven one: group characters into visual lines, find the
dominant "body text" font size across the document, and treat any line that
is both **larger than body size and bold** as a heading candidate. Distinct
heading sizes are rank-ordered into levels (largest non-title size = H1,
next = H2, ...). A numbering label (e.g. `"3.2.1"`) is extracted from the
heading text via regex *if present*, but detection of "is this a heading at
all" never depends on numbering being present.

This was a deliberate choice over a numbering-regex-first approach, because
the assignment explicitly calls out an unnumbered heading as an irregularity
to survive — a numbering-first parser would simply never see it as a
heading at all and silently fold it into the previous section's body. A
font-driven detector catches it for free, at the cost of being sensitive to
the source document's actual typesetting discipline (see failure modes
below).

Nesting is reconstructed with a simple **open-heading stack**: a new heading
of level L pops the stack until the top has level `< L`, then parents to
whatever remains. This is what lets a numbering *gap* (heading "6." followed
directly by "6.1.1" with no real "6.1" in between) still parent correctly —
parenting is driven by rendered visual level, not by interpreting the
numbering string, so a gap just means "skip straight to the nearest lower
visual level," which is exactly the right behavior instead of erroring or
guessing at the missing "6.1".

Tables are extracted separately via `page.find_tables()`, and — critically —
their bounding boxes are excluded from the general character stream *before*
line-grouping, so table cell text is never duplicated inside the
surrounding section's prose `body_text`. Each table becomes its own
`node_type="table"` child of whichever heading was open when the table
appeared, with parsed row data in `table_data_json`.

### Structural irregularities handled

(see `tests/test_parser.py` for the executable versions of each of these)

1. **Duplicate heading text** ("Safety Precautions" appears under both
   2.2 and 5.3, unrelated content). Handled for free at parse time:
   parenting is by position in the open-heading stack at the moment each
   heading is seen, not by any heading-text lookup, so the two instances
   simply become two nodes with distinct IDs and distinct parents. The
   *hard* part of this (see section 3) is not initial parsing but
   **cross-version matching** without accidentally treating the two
   same-named sections as interchangeable.
2. **Unnumbered heading** ("Battery Installation", no numeric prefix).
   Caught by the font-size+bold detector regardless of numbering.
3. **Numbering gap** ("6. Troubleshooting" then "6.1.1 ..." with no real
   "6.1" heading rendered). Handled by the stack-based parenting above.
4. **Tables**. Extracted as separate nodes, excluded from surrounding prose.
5. **Figure captions with no real image**. The synthetic manual's one
   "Figure 1: ..." caption has no embedded raster image behind it (only
   caption *text*, styled identically to body text) — this is realistic for
   plenty of real manuals where a figure reference exists but the actual
   image object is missing or wasn't OCR'd. The parser preserves the
   caption text as part of the enclosing section's body. A code path that
   inspects `page.images` and would create `node_type="figure"` children
   for real embedded raster images exists but is **untested** — documented
   here rather than silently shipped as if it were verified.
6. **Body text spanning a page break**. A forced page break sits in the
   middle of the fixture; block extraction is per-page but heading/body
   accumulation state (the open-heading stack) persists across the page
   boundary, so no content is lost or artificially split into a new node.

### What my initial implementation failed to handle, and how I found it

The single biggest bug, found by **manual inspection of the parsed output**
(printing the tree and eyeballing it against the source PDF), was: the
document title wraps across two lines at the same font size
("CardioTrack CT-200 Home Blood Pressure" / "Monitor"). My first version of
the heading-classification logic had a rule "any heading-styled text
appearing before the first *numbered* heading, with no numbering of its
own, is a subtitle — fold it into the title's body" (to handle a genuine
subtitle line like "User & Service Manual"). That rule incorrectly also
swallowed the wrapped second line of the *title itself*, truncating the
title to "CardioTrack CT-200 Home Blood Pressure" and losing "Monitor" into
the body text instead. Fix: track the exact font size of the first
heading-sized block (the title's own size) and treat any subsequent block
at *that exact size* as a title-wrap continuation (concatenate), only
falling through to the "fold as subtitle" rule for blocks at a *different*
heading size. Regression-tested in
`test_wrapped_title_is_concatenated_not_truncated`.

I also initially had the H1/H2/H3 rank include the title's own font size in
the level-ranking table, which pushed real top-level sections
("1. Introduction") to level 2 instead of level 1 — cosmetically confusing
(structurally still correct, since relative depth was preserved) but
inconsistent with "level 1 = H1" as a stated invariant. Fixed by excluding
the title's size from the rank before assigning levels.

### Known coverage gaps (honest, not fixed further given time)

- **Figure/image extraction** is implemented but unexercised (no real
  images in the available data) — see item 5 above.
- **Heading detection is purely font-driven**: a document that renders a
  heading in the *same* size/weight as body text (e.g. using only color or
  indentation to distinguish it) would not be detected at all.
- **Line-grouping tolerance** (rounding to 2pt) assumes a normal
  single-column layout; a genuinely multi-column PDF would produce garbled
  reading order. Not handled.

---

## 3. Version-matching strategy

**Two-pass: exact structural path, then fuzzy fallback.** (`app/versioning.py`)

- **Pass 1 (exact_path)**: a new node matches an unmatched node from the
  immediately preceding version if their full `structural_path` strings
  (numbering + heading text of every ancestor, root to self) are
  byte-identical. Cheap, unambiguous, and — importantly — this is what
  correctly disambiguates the duplicate "Safety Precautions" heading: the
  *leaf heading text* is identical for both instances, but the *path*
  (which includes each one's distinct parent chain and numbering label) is
  not, so each instance matches only its own true counterpart.
- **Pass 2 (fuzzy)**: for anything left unmatched (typically because a
  heading was reworded), score every remaining same-`node_type` candidate
  with a weighted blend — 0.7 × token_sort_ratio(own heading text) +
  0.3 × token_sort_ratio(parent heading text) — and accept the
  highest-scoring candidate above a 75-point threshold, consumed greedily
  in descending-score order (not a global optimal assignment — see failure
  modes). This is what catches "Cuff Placement" becoming "Cuff Fitting &
  Placement" (own-heading similarity alone is ~74, just under threshold;
  the identical-parent bonus pushes it to ~82).
- Anything from the previous version left unmatched after both passes is
  implicitly "removed as of this version" — not carried forward, but still
  fully queryable via its original version's node rows (nothing is deleted).

**Why this over a pure content-hash match or a pure fuzzy-everything
match?** A pure hash match can't detect *any* rename (hash changes the
instant heading text changes, even with identical body). A pure
fuzzy-everything match is exactly the mechanism that would misfire on the
duplicate-heading case, since "Safety Precautions" vs "Safety Precautions"
scores 100% on heading similarity regardless of which one you're comparing
against — you need the structural path (or an equivalently strong
disambiguator) as the first-class signal, with fuzzy matching only as a
fallback for the harder "structure moved" case.

### Known failure modes (deliberately not engineered further — see decision log)

- A heading rename **combined with** a substantial body-text rewrite in the
  same edit can push the blended score below threshold and get treated as
  delete+add instead of a single "changed" node — there's no semantic/
  embedding similarity fallback, only lexical (rapidfuzz).
- Fuzzy matching is **greedy, not globally optimal**: if two sibling
  sections both get reworded to headings that happen to be similar to *each
  other's* new text, the higher-scoring pairing wins first and could in
  theory steal a match that "belongs" to the other node. Mitigated by the
  parent-heading bonus but not eliminated in the general case.
- Moving a *subtree* to a different parent (not just renaming a heading) is
  indistinguishable, by this matcher, from "delete old subtree, add new
  identical-looking subtree elsewhere" unless the leaf-level fuzzy pass
  happens to catch it — there's no explicit "moved" detection.

---

## 4. LLM integration — multi-provider design + prompt + retry strategy

(`app/llm_client.py`, `app/config.py`)

### Multi-provider dispatcher

The LLM client is provider-agnostic. A single `_call_llm(messages)` dispatcher
routes to the active backend based on the `LLM_PROVIDER` environment variable:

| Provider | Environment variable | Default model |
|---|---|---|
| `groq` *(default)* | `GROQ_API_KEY` | `llama-3.3-70b-versatile` |
| `openai` | `OPENAI_API_KEY` | `gpt-4o-mini` |
| `anthropic` | `ANTHROPIC_API_KEY` | `claude-sonnet-4-6` |

All three providers share the same retry/validation pipeline beneath the
dispatcher, so test mocks that patch `_call_llm` are automatically
provider-agnostic — no test needs to know which provider is active.

**Groq is the production default** because it provides the Llama 3.3 70B
Versatile model free of charge at high speed, making it well-suited for a
local development environment without incurring API costs.

### API key guard

Before making any LLM call, the client checks that the active provider's key
is set and non-empty; if not, it raises `LLMGenerationError` immediately with
a clear message rather than letting the HTTP request fail with an unhelpful
auth error. This means `/generate` returns a `status: "failed"` generation
record (not a 500) even when no key is configured.

### Prompt design

A system prompt frames the model as a QA engineer for a regulated home
medical device, instructing 3–5 concrete/executable test cases, explicitly
telling it *not* to invent numeric thresholds or error codes beyond what the
excerpt supports (mitigates hallucinated safety claims in a medical-device
context), and specifying the exact JSON shape to return with no markdown
fences or commentary.

### Structured-output validation

The raw response is fence-stripped defensively (models routinely ignore
"no markdown fences" instructions), `json.loads`'d, then validated against a
Pydantic model (`schemas.TestCaseList` → `TestCase` with required
`steps`/`expected_result`, and a `severity` validator that coerces anything
outside the allowed enum to `"medium"` rather than rejecting the whole
response over one bad enum value — a deliberately lenient field-level
fallback vs. a strict all-or-nothing one).

### Retry policy

On `JSONDecodeError` or `ValidationError`, one corrective follow-up turn is
appended to the conversation quoting the actual validation error and re-asking
for corrected JSON-only output, up to `LLM_MAX_RETRIES` (default 2) attempts
total. On exhausted retries: the generation is persisted with `status="failed"`
and the validation error — not silently dropped, not papered over with
fabricated test cases, and not a bare 500 that loses the fact an attempt
happened.

### Resubmission / idempotency policy

Idempotent by default, keyed on a `dedup_key` = hash of
`(selection_id, sorted logical_key:content_hash pairs)`. Since a selection is
version-pinned and immutable after creation, this key never changes for a
given selection, so a plain resubmission returns the cached `status="ok"`
generation instead of re-spending an LLM call on a no-op. **Failed
generations are deliberately excluded from the dedup cache** — a transient
LLM/API failure shouldn't permanently block future attempts. `force_regenerate=true`
bypasses the cache entirely and creates a new generation record, keeping full
history (old generations are never deleted).

### Rate-limit handling

HTTP 429 responses from any provider are caught explicitly and surfaced as
`LLMGenerationError` with a clear message instead of a confusing JSON parse
error.

---

## 5. Dashboard UI

(`dashboard.html`, served at `GET /`)

A single-file interactive dashboard is served directly by FastAPI at `/`, so
no separate frontend build step or static server is required. Key design
decisions:

- **Zero manual ID copy-paste**: the dashboard is designed so the user never
  needs to know or copy any internal ID (document ID, node ID, selection ID,
  generation ID). The "⚡ Auto Generate Test Cases" button in the sidebar
  automatically creates a selection from the user's chosen sections and
  triggers generation in one click. The "🔀 Diff" button next to each section
  automatically loads the diff view for that node without requiring the user
  to locate or paste a Node ID.
- **Auto-tab switching**: after generation, the dashboard automatically
  switches to the "Test Cases" tab; after clicking a Diff button, it
  automatically switches to the "Diff" tab.
- **CORS configured**: `CORSMiddleware` is registered in `app/main.py` to
  allow the dashboard to call the API even when loaded from a `file://` URL
  (useful for local development before the `/` route was added).
- **`document_id` field consistency**: the `GET /documents` endpoint returns
  `document_id` (not `id`) for document objects; the dashboard JavaScript
  correctly uses `d.document_id` throughout (a bug where `d.id` was used
  instead was identified and fixed).

---

## 6. What I'd do differently with more time

- Replace the greedy fuzzy-match consumption in `versioning.py` with a
  proper optimal-assignment solve (e.g. Hungarian algorithm over the score
  matrix) to remove the "two similarly-reworded siblings" failure mode.
- Add an embedding-similarity fallback for the case where heading text
  *and* body both change substantially in the same edit — pure lexical
  fuzzy matching has a real ceiling there.
- Wire up and actually test the `page.images`-based figure extraction path
  against a manual that has real embedded raster images.
- Swap `nosql_store.py`'s JSON-file backend for real `pymongo` — the
  document shape (flat records, no relational query needs) was chosen so
  this is a same-shaped, low-risk swap; only `app/nosql_store.py`'s
  function bodies would need to change, not its callers.
- Add a proper Alembic migration setup instead of `create_all`-on-startup,
  since the latter silently no-ops on schema changes to existing tables
  rather than erroring — fine for a from-scratch assignment DB, not fine
  for anything with real data in it already.
- Add streaming support to the LLM client so long generations render
  progressively in the dashboard rather than blocking until completion.

---

## 7. Decision log (required)

**1. What's the one part of this system most likely to silently give wrong
results without erroring? How would you catch it?**

The fuzzy version-matcher's threshold (75) and its greedy consumption
order. If a heading is reworded just enough to drop below threshold, the
system doesn't error — it just quietly creates a "new" node and treats the
old one as "removed," and every previously-generated test case tied to that
logical node permanently shows as `status: "deleted"` in the retrieval API
even though a human would recognize it as "the same section, renamed." This
never throws an exception; it just produces a plausible-looking but wrong
version history. I'd catch it by adding an offline validation pass over
real re-ingestion history: for every `match_method="new"` node adjacent
(by order_index / structural_path prefix) to a removed logical node in the
same version, flag it for human review as a *possible* missed match rather
than silently accepting it — essentially a "confidence below a second,
higher bar" queue, distinct from the accept/reject threshold used for
actual matching.

**2. Where did you choose simplicity over correctness because of time, and
what would break first if this went to production as-is?**

The JSON-file NoSQL store. It's correct for a single process (protected by
a `threading.Lock`), but it does a full read-modify-write of the *entire*
generations file on every write — no per-document locking, no
concurrent-writer safety across multiple processes/workers, and writing a
growing file gets slower linearly with total generation count. The first
thing to break in production would be concurrent write loss/corruption the
moment this runs behind more than one uvicorn worker process (each with its
own in-memory lock that doesn't coordinate with the others) — i.e. exactly
what a normal production ASGI deployment looks like. The real fix is what
section 6 already names: swap it for actual MongoDB, where this is a solved
problem.

**3. Name one input (to your parser, your versioning matcher, or your LLM
call) that you did not handle, and what your system does when it sees it.**

A PDF where a heading is styled with the *same* font size and weight as
body text (distinguished only by, say, being on its own line and in a
different color, or by extra whitespace before it). My parser's heading
detector is purely `bold AND size > body_size`; such a heading would not be
detected as a heading at all. My system's actual behavior: it silently
folds that heading's text into the body of whatever the *previous* real
heading was, with no error, no warning, and no node created for it — the
content isn't lost, but the hierarchy is wrong and nothing surfaces that.
This is the same class of risk named in decision-log item 1 (silent
wrongness, not a crash), just at the parsing stage instead of the
versioning stage.

**4. Why Groq / Llama 3.3 instead of the originally-planned Anthropic Claude?**

The Anthropic API key provided during development had exhausted its credits,
and Anthropic's free tier is not available without a valid payment method.
Groq provides Llama 3.3 70B Versatile free of charge with generous rate
limits, making it the practical choice for a local development and evaluation
environment. The system is architected for easy provider swapping — setting
`LLM_PROVIDER=anthropic` and a valid `ANTHROPIC_API_KEY` reverts to the
original design with no code changes.
