import io
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app import llm_client
from app.main import app
from app.schemas import TestCaseList, TestCase

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

client = TestClient(app)


def _ingest(doc_name, filename):
    with open(DATA_DIR / filename, "rb") as f:
        resp = client.post(f"/documents/{doc_name}/ingest", files={"file": (filename, f, "application/pdf")})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_full_flow_ingest_browse_search_diff_select_generate_retrieve(monkeypatch):
    doc_name = f"CT-200 API Test {uuid.uuid4()}"

    v1 = _ingest(doc_name, "ct200_manual_v1.pdf")
    document_id = v1["document_id"]
    assert v1["version_number"] == 1
    assert v1["node_count"] > 0

    v2 = _ingest(doc_name, "ct200_manual_v2.pdf")
    assert v2["version_number"] == 2
    assert v2["document_id"] == document_id

    # --- Browse: top-level sections, default = latest ---
    resp = client.get(f"/documents/{document_id}/sections")
    assert resp.status_code == 200
    top_level = resp.json()
    assert any(s["heading"].startswith("CardioTrack") for s in top_level)

    # explicit version=1 should still work
    resp_v1 = client.get(f"/documents/{document_id}/sections", params={"version": 1})
    assert resp_v1.status_code == 200

    # --- Search across headings/text ---
    resp = client.get(f"/documents/{document_id}/search", params={"q": "Error Codes", "version": 1})
    assert resp.status_code == 200
    results = resp.json()
    assert len(results) == 1
    node_id_v1 = results[0]["id"]

    # --- Node detail ---
    resp = client.get(f"/nodes/{node_id_v1}")
    assert resp.status_code == 200
    detail = resp.json()
    assert "300" in detail["body_text"]

    # --- Diff: node changed between v1 and v2 ---
    resp = client.get(f"/nodes/{node_id_v1}/diff")
    assert resp.status_code == 200
    diff = resp.json()
    assert diff["changed"] is True
    assert "300" in diff["summary"] and "320" in diff["summary"]

    # --- Selection: version-pinned ---
    resp = client.post("/selections", json={
        "name": "error-code-selection", "document_id": document_id, "node_ids": [node_id_v1],
    })
    assert resp.status_code == 200
    selection = resp.json()
    selection_id = selection["id"]
    assert selection["node_ids"] == [node_id_v1]

    # --- Generation, with the LLM call mocked (no real API key in CI) ---
    fake_result = TestCaseList(test_cases=[
        TestCase(title="Over-pressure triggers E3", preconditions="Cuff on test rig",
                 steps=["Exceed safe pressure", "Observe display"],
                 expected_result="E3 shown and cuff deflates within 2s", severity="high"),
    ])
    monkeypatch.setattr(
        llm_client, "generate_test_cases",
        lambda excerpt: (fake_result, "fake-prompt", "fake-raw"),
    )
    # main.py imported generate_test_cases by reference already; patch there too.
    import app.main as main_module
    monkeypatch.setattr(main_module, "generate_test_cases", lambda excerpt: (fake_result, "fake-prompt", "fake-raw"))

    resp = client.post("/generate", json={"selection_id": selection_id})
    assert resp.status_code == 200
    gen = resp.json()
    assert gen["status"] == "ok"
    assert len(gen["test_cases"]) == 1
    assert gen["reused_existing"] is False
    # This selection was pinned to v1's Error Codes node, whose text has
    # since changed in v2 -> must show as stale, not silently "current".
    assert gen["source_node_status"][0]["status"] == "stale"

    # --- Resubmitting the same selection returns the cached generation ---
    resp2 = client.post("/generate", json={"selection_id": selection_id})
    assert resp2.status_code == 200
    gen2 = resp2.json()
    assert gen2["reused_existing"] is True
    assert gen2["id"] == gen["id"]

    # --- force_regenerate=True creates a new record ---
    resp3 = client.post("/generate", json={"selection_id": selection_id, "force_regenerate": True})
    gen3 = resp3.json()
    assert gen3["id"] != gen["id"]

    # --- Retrieval by selection_id and by node_id ---
    resp = client.get("/generations", params={"selection_id": selection_id})
    assert resp.status_code == 200
    all_gens = resp.json()
    assert len(all_gens) == 2  # original + forced regeneration

    resp = client.get("/generations", params={"node_id": node_id_v1})
    assert resp.status_code == 200
    assert len(resp.json()) == 2


def test_ingest_rejects_non_pdf():
    resp = client.post(
        "/documents/whatever/ingest",
        files={"file": ("not_a_pdf.txt", io.BytesIO(b"hello"), "text/plain")},
    )
    assert resp.status_code == 400


def test_selection_rejects_unknown_node_id():
    resp = client.post("/selections", json={
        "name": "bad", "document_id": "doesnt-matter", "node_ids": ["nonexistent-id"],
    })
    assert resp.status_code == 404
