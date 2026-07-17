from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path

from fastapi.responses import HTMLResponse

from fastapi import FastAPI, Depends, HTTPException, UploadFile, File, Form, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import or_

from app.database import get_db, init_db
from app.models import Document, DocumentVersion, Node, Selection, SelectionNode
from app import crud, schemas, nosql_store
from app.ingest import ingest_pdf
from app.llm_client import generate_test_cases, LLMGenerationError

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Tri9T CT-200 Document Intelligence API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------- Dashboard

DASHBOARD_FILE = Path(__file__).resolve().parent.parent / "dashboard.html"

@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def dashboard():
    if DASHBOARD_FILE.exists():
        return HTMLResponse(content=DASHBOARD_FILE.read_text(encoding="utf-8"))
    return HTMLResponse(content="<h2>dashboard.html not found next to app/</h2>", status_code=404)


# ---------------------------------------------------------------- Ingestion

@app.post("/documents/{document_name}/ingest", tags=["ingestion"])
def ingest_document(document_name: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only .pdf files are supported.")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp) / file.filename
        with open(tmp_path, "wb") as f:
            shutil.copyfileobj(file.file, f)
        version = ingest_pdf(db, document_name, str(tmp_path), file.filename)
    node_count = db.query(Node).filter(Node.version_id == version.id).count()
    return {
        "document_id": version.document_id,
        "version_id": version.id,
        "version_number": version.version_number,
        "node_count": node_count,
    }


@app.get("/documents", tags=["ingestion"])
def list_documents(db: Session = Depends(get_db)):
    docs = db.query(Document).all()
    out = []
    for d in docs:
        versions = [
            {"version_id": v.id, "version_number": v.version_number,
             "source_filename": v.source_filename, "ingested_at": v.ingested_at.isoformat()}
            for v in d.versions
        ]
        out.append({"document_id": d.id, "name": d.name, "versions": versions})
    return out


# ---------------------------------------------------------------- Browse API

@app.get("/documents/{document_id}/sections", response_model=list[schemas.NodeSummary], tags=["browse"])
def list_top_level_sections(document_id: str, version: int | None = Query(None), db: Session = Depends(get_db)):
    doc_version = crud.get_version(db, document_id, version)
    if doc_version is None:
        raise HTTPException(404, "Document or version not found.")
    nodes = (
        db.query(Node)
        .filter(Node.version_id == doc_version.id, Node.parent_id.is_(None))
        .order_by(Node.order_index)
        .all()
    )
    return [crud.node_to_summary_dict(db, n) for n in nodes]


@app.get("/nodes/{node_id}", response_model=schemas.NodeDetail, tags=["browse"])
def get_node(node_id: str, db: Session = Depends(get_db)):
    node = db.query(Node).filter(Node.id == node_id).first()
    if node is None:
        raise HTTPException(404, "Node not found.")
    return crud.node_to_detail_dict(db, node)


@app.get("/documents/{document_id}/search", response_model=list[schemas.NodeSummary], tags=["browse"])
def search_nodes(document_id: str, q: str = Query(..., min_length=1),
                  version: int | None = Query(None), db: Session = Depends(get_db)):
    doc_version = crud.get_version(db, document_id, version)
    if doc_version is None:
        raise HTTPException(404, "Document or version not found.")
    like = f"%{q}%"
    nodes = (
        db.query(Node)
        .filter(Node.version_id == doc_version.id, or_(Node.heading.ilike(like), Node.body_text.ilike(like)))
        .order_by(Node.order_index)
        .all()
    )
    return [crud.node_to_summary_dict(db, n) for n in nodes]


@app.get("/nodes/{node_id}/diff", response_model=schemas.DiffResult, tags=["browse"])
def diff_node(node_id: str, to_version: int | None = Query(None, description="defaults to latest"),
              db: Session = Depends(get_db)):
    node = db.query(Node).filter(Node.id == node_id).first()
    if node is None:
        raise HTTPException(404, "Node not found.")
    version = db.query(DocumentVersion).filter(DocumentVersion.id == node.version_id).first()
    target_version = crud.get_version(db, version.document_id, to_version)
    if target_version is None:
        raise HTTPException(404, "Target version not found.")

    to_node = crud.find_node_by_logical_key_in_version(db, target_version.id, node.logical_key)
    if to_node is None:
        return schemas.DiffResult(
            logical_key=node.logical_key, changed=True,
            exists_in_from=True, exists_in_to=False,
            from_version=version.version_number, to_version=target_version.version_number,
            from_content_hash=node.content_hash, to_content_hash=None,
            summary=f"This node does not exist in version {target_version.version_number} (removed).",
        )
    changed = to_node.content_hash != node.content_hash
    summary = "unchanged" if not changed else crud.text_diff_summary(node.body_text, to_node.body_text)
    return schemas.DiffResult(
        logical_key=node.logical_key, changed=changed,
        exists_in_from=True, exists_in_to=True,
        from_version=version.version_number, to_version=target_version.version_number,
        from_content_hash=node.content_hash, to_content_hash=to_node.content_hash,
        summary=summary,
    )


# ---------------------------------------------------------------- Selection API

@app.post("/selections", response_model=schemas.SelectionResponse, tags=["selection"])
def create_selection(req: schemas.CreateSelectionRequest, db: Session = Depends(get_db)):
    nodes = db.query(Node).filter(Node.id.in_(req.node_ids)).all()
    found_ids = {n.id for n in nodes}
    missing = set(req.node_ids) - found_ids
    if missing:
        raise HTTPException(404, f"Node ids not found: {sorted(missing)}")

    for n in nodes:
        version = db.query(DocumentVersion).filter(DocumentVersion.id == n.version_id).first()
        if version.document_id != req.document_id:
            raise HTTPException(400, f"Node {n.id} does not belong to document {req.document_id}.")

    selection = Selection(name=req.name, document_id=req.document_id)
    db.add(selection)
    db.flush()
    for n in nodes:
        db.add(SelectionNode(
            selection_id=selection.id, node_id=n.id, version_id=n.version_id,
            logical_key=n.logical_key, content_hash_at_selection=n.content_hash,
        ))
    db.commit()
    db.refresh(selection)
    return {
        "id": selection.id, "name": selection.name, "document_id": selection.document_id,
        "created_at": selection.created_at, "node_ids": [n.id for n in nodes],
    }


@app.get("/selections/{selection_id}", response_model=schemas.SelectionResponse, tags=["selection"])
def get_selection(selection_id: str, db: Session = Depends(get_db)):
    selection = db.query(Selection).filter(Selection.id == selection_id).first()
    if selection is None:
        raise HTTPException(404, "Selection not found.")
    return {
        "id": selection.id, "name": selection.name, "document_id": selection.document_id,
        "created_at": selection.created_at, "node_ids": [i.node_id for i in selection.items],
    }


# ---------------------------------------------------------------- Generation API

def _dedup_key(selection: Selection) -> str:
    parts = sorted(f"{i.logical_key}:{i.content_hash_at_selection}" for i in selection.items)
    return hashlib.sha256((selection.id + "|" + "|".join(parts)).encode()).hexdigest()


@app.post("/generate", response_model=schemas.GenerationResponse, tags=["generation"])
def generate(req: schemas.GenerateRequest, db: Session = Depends(get_db)):
    selection = db.query(Selection).filter(Selection.id == req.selection_id).first()
    if selection is None:
        raise HTTPException(404, "Selection not found.")

    dedup_key = _dedup_key(selection)

    # Idempotency policy (see APPROACH.md decision log): resubmitting the
    # same selection returns the previously-generated, still-valid result
    # unless force_regenerate=true is explicitly passed. The selection is
    # version-pinned and therefore immutable, so its dedup_key never changes
    # -- this is a pure "don't re-spend LLM calls on a no-op resubmission"
    # optimization, not a correctness mechanism.
    if not req.force_regenerate:
        existing = nosql_store.find_by_dedup_key(dedup_key)
        if existing:
            return _generation_to_response(db, existing, reused_existing=True)

    excerpt = crud.build_selection_excerpt(db, selection)
    if not excerpt.strip():
        raise HTTPException(400, "Selection has no text content to generate from.")

    source_nodes = [
        {"node_id": i.node_id, "version_id": i.version_id, "logical_key": i.logical_key,
         "content_hash_at_generation": i.content_hash_at_selection}
        for i in selection.items
    ]

    try:
        validated, prompt, raw = generate_test_cases(excerpt)
        record = nosql_store.add_generation({
            "selection_id": selection.id, "document_id": selection.document_id,
            "status": "ok", "dedup_key": dedup_key, "prompt": prompt,
            "raw_llm_response": raw, "error": None,
            "test_cases": [tc.model_dump() for tc in validated.test_cases],
            "source_nodes": source_nodes,
        })
    except LLMGenerationError as e:
        record = nosql_store.add_generation({
            "selection_id": selection.id, "document_id": selection.document_id,
            "status": "failed", "dedup_key": dedup_key, "prompt": None,
            "raw_llm_response": e.last_raw_response, "error": str(e),
            "test_cases": [], "source_nodes": source_nodes,
        })
        return _generation_to_response(db, record, reused_existing=False)

    return _generation_to_response(db, record, reused_existing=False)


def _generation_to_response(db: Session, record: dict, reused_existing: bool) -> schemas.GenerationResponse:
    source_status = []
    for sn in record.get("source_nodes", []):
        node = db.query(Node).filter(Node.id == sn["node_id"]).first()
        document_id = record["document_id"]
        latest = crud.latest_node_for_logical_key(db, document_id, sn["logical_key"])
        if latest is None:
            status_, summary = "deleted", "source section no longer exists in the latest version"
        elif latest.content_hash != sn["content_hash_at_generation"]:
            status_, summary = "stale", crud.text_diff_summary(
                node.body_text if node else "", latest.body_text)
        else:
            status_, summary = "current", None
        source_status.append(schemas.SourceNodeStatus(
            node_id=sn["node_id"], logical_key=sn["logical_key"],
            heading=node.heading if node else "(unknown)", status=status_, diff_summary=summary,
        ))
    return schemas.GenerationResponse(
        id=record["id"], selection_id=record["selection_id"], status=record["status"],
        created_at=record["created_at"], test_cases=record.get("test_cases", []),
        error=record.get("error"), reused_existing=reused_existing, source_node_status=source_status,
    )


# ---------------------------------------------------------------- Retrieval API

@app.get("/generations/{generation_id}", response_model=schemas.GenerationResponse, tags=["retrieval"])
def get_generation(generation_id: str, db: Session = Depends(get_db)):
    record = nosql_store.get_generation(generation_id)
    if record is None:
        raise HTTPException(404, "Generation not found.")
    return _generation_to_response(db, record, reused_existing=False)


@app.get("/generations", response_model=list[schemas.GenerationResponse], tags=["retrieval"])
def list_generations(selection_id: str | None = Query(None), node_id: str | None = Query(None),
                      db: Session = Depends(get_db)):
    if selection_id:
        records = nosql_store.get_generations_by_selection(selection_id)
    elif node_id:
        records = nosql_store.get_generations_by_node(node_id=node_id)
    else:
        raise HTTPException(400, "Provide selection_id or node_id.")
    return [_generation_to_response(db, r, reused_existing=False) for r in records]
