#!/usr/bin/env bash
# End-to-end demo of the versioning + staleness flow.
# Usage: ./scripts/demo_flow.sh [base_url]
# Assumes the server is already running (see README.md) and
# data/ct200_manual_v1.pdf + v2.pdf exist.
set -euo pipefail
BASE="${1:-http://127.0.0.1:8000}"
DOC_NAME="CT-200 Manual Demo $(date +%s)"
ENC_DOC_NAME=$(python3 -c "import urllib.parse,sys; print(urllib.parse.quote(sys.argv[1]))" "$DOC_NAME")

echo "=== 1) Ingest v1 ==="
V1=$(curl -s -X POST "$BASE/documents/$ENC_DOC_NAME/ingest" -F "file=@data/ct200_manual_v1.pdf")
echo "$V1" | python3 -m json.tool
DOC_ID=$(echo "$V1" | python3 -c "import json,sys;print(json.load(sys.stdin)['document_id'])")

echo -e "\n=== 2) Browse: top-level sections (latest = v1) ==="
curl -s "$BASE/documents/$DOC_ID/sections" | python3 -m json.tool | head -30

echo -e "\n=== 3) Search v1 for 'Error Codes', grab node id ==="
SEARCH=$(curl -s "$BASE/documents/$DOC_ID/search?q=Error%20Codes&version=1")
echo "$SEARCH" | python3 -m json.tool
NODE_ID=$(echo "$SEARCH" | python3 -c "import json,sys;print(json.load(sys.stdin)[0]['id'])")

echo -e "\n=== 4) Create a version-pinned selection from that v1 node ==="
SEL=$(curl -s -X POST "$BASE/selections" -H "Content-Type: application/json" \
  -d "{\"name\":\"error-code-qa\",\"document_id\":\"$DOC_ID\",\"node_ids\":[\"$NODE_ID\"]}")
echo "$SEL" | python3 -m json.tool
SEL_ID=$(echo "$SEL" | python3 -c "import json,sys;print(json.load(sys.stdin)['id'])")

echo -e "\n=== 5) Generate QA test cases from the selection ==="
echo "(requires ANTHROPIC_API_KEY in the server's environment; if unset this"
echo " will demonstrate the graceful-failure path instead of a hard crash)"
curl -s -X POST "$BASE/generate" -H "Content-Type: application/json" \
  -d "{\"selection_id\":\"$SEL_ID\"}" | python3 -m json.tool

echo -e "\n=== 6) Re-ingest v2 (the manual's Error Codes threshold changed 300 -> 320 mmHg) ==="
curl -s -X POST "$BASE/documents/$ENC_DOC_NAME/ingest" -F "file=@data/ct200_manual_v2.pdf" | python3 -m json.tool

echo -e "\n=== 7) Diff the original node: v1 -> latest(v2) ==="
curl -s "$BASE/nodes/$NODE_ID/diff" | python3 -m json.tool

echo -e "\n=== 8) Retrieve the earlier generation again -- it must now report 'stale' ==="
curl -s "$BASE/generations?selection_id=$SEL_ID" | python3 -m json.tool

echo -e "\n=== 9) Resubmitting the same selection returns the cached generation (idempotent) ==="
curl -s -X POST "$BASE/generate" -H "Content-Type: application/json" \
  -d "{\"selection_id\":\"$SEL_ID\"}" | python3 -m json.tool

echo -e "\nDone. document_id=$DOC_ID selection_id=$SEL_ID node_id=$NODE_ID"
