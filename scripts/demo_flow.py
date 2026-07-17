"""
Windows-friendly Python demo of the full versioning + staleness flow.
Usage: python scripts/demo_flow.py [base_url]
Assumes the server is already running on http://127.0.0.1:8000
"""
import json
import sys
import time
import urllib.request
import urllib.parse
import urllib.error

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
DOC_NAME = f"CT-200 Manual Demo {int(time.time())}"


def pretty(data):
    print(json.dumps(data, indent=2))


def get(path):
    url = f"{BASE}{path}"
    with urllib.request.urlopen(url) as r:
        return json.loads(r.read())


def post_json(path, payload):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        f"{BASE}{path}", data=data,
        headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        print(f"  HTTP {e.code}: {body}")
        return json.loads(body)


def post_pdf(path, pdf_path):
    boundary = "------BoundaryXYZ1234567"
    with open(pdf_path, "rb") as f:
        file_bytes = f.read()
    filename = pdf_path.split("\\")[-1].split("/")[-1]
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: application/pdf\r\n\r\n"
    ).encode() + file_bytes + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        f"{BASE}{path}", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        print(f"  HTTP {e.code}: {body}")
        return json.loads(body)


sep = lambda title: print(f"\n{'='*60}\n{title}\n{'='*60}")

# ── 1) Ingest v1 ─────────────────────────────────────────────
sep("1) Ingest v1")
enc = urllib.parse.quote(DOC_NAME)
v1 = post_pdf(f"/documents/{enc}/ingest", "data/ct200_manual_v1.pdf")
pretty(v1)
DOC_ID = v1["document_id"]
print(f"\n  ✅ DOC_ID = {DOC_ID}")

# ── 2) Browse top-level sections ──────────────────────────────
sep("2) Browse: top-level sections (v1)")
sections = get(f"/documents/{DOC_ID}/sections")
for s in sections[:8]:
    indent = "  " * s["level"]
    label = s.get("numbering_label") or ""
    print(f"  {indent}[L{s['level']}] {label} {s['heading']}")

# ── 3) Search for Error Codes ─────────────────────────────────
sep("3) Search v1 for 'Error Codes'")
search = get(f"/documents/{DOC_ID}/search?q=Error%20Codes&version=1")
for n in search:
    print(f"  -> [{n['numbering_label']}] {n['heading']}  id={n['id']}")
NODE_ID = search[0]["id"]
print(f"\n  ✅ NODE_ID = {NODE_ID}")

# ── 4) Create selection ───────────────────────────────────────
sep("4) Create a version-pinned selection")
sel = post_json("/selections", {
    "name": "error-code-qa",
    "document_id": DOC_ID,
    "node_ids": [NODE_ID]
})
pretty(sel)
SEL_ID = sel["id"]
print(f"\n  ✅ SEL_ID = {SEL_ID}")

# ── 5) Generate test cases ────────────────────────────────────
sep("5) Generate QA test cases\n   (no ANTHROPIC_API_KEY → graceful-failure path)")
gen = post_json("/generate", {"selection_id": SEL_ID})
pretty(gen)
GEN_ID = gen["id"]

# ── 6) Re-ingest v2 ───────────────────────────────────────────
sep("6) Re-ingest v2  (Error Codes threshold 300 → 320 mmHg)")
v2 = post_pdf(f"/documents/{enc}/ingest", "data/ct200_manual_v2.pdf")
pretty(v2)

# ── 7) Diff the node v1 → v2 ─────────────────────────────────
sep("7) Diff the original node: v1 → latest (v2)")
diff = get(f"/nodes/{NODE_ID}/diff")
pretty(diff)

# ── 8) Retrieve generation — now stale ───────────────────────
sep("8) Retrieve generation → source_node_status should show 'stale'")
gens = get(f"/generations?selection_id={SEL_ID}")
pretty(gens)

# ── 9) Idempotent resubmission ────────────────────────────────
sep("9) Resubmit same selection → returns CACHED result (reused_existing=true)")
gen2 = post_json("/generate", {"selection_id": SEL_ID})
pretty(gen2)

print(f"\n{'='*60}")
print(f"  DONE")
print(f"  document_id  = {DOC_ID}")
print(f"  node_id      = {NODE_ID}")
print(f"  selection_id = {SEL_ID}")
print(f"  generation_id= {GEN_ID}")
print(f"{'='*60}")
