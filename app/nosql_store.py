"""
JSON-file store standing in for MongoDB (see APPROACH.md, "Why a JSON store
instead of MongoDB" -- short version: this sandbox has no network path to a
Mongo instance/Atlas, and the document shape here is simple/append-mostly,
so a single JSON file behind a lock gives the same "schemaless document
store" semantics the assignment is testing for, without an unreachable
dependency. Swapping this module for a real `pymongo` client is a
same-shaped, low-risk change -- see APPROACH.md for the migration note).

Each generation record:
{
  "id": str,
  "selection_id": str,
  "document_id": str,
  "created_at": iso8601 str,
  "status": "ok" | "failed",
  "dedup_key": str,          # hash(selection_id + sorted node content hashes)
  "prompt": str,
  "raw_llm_response": str | None,
  "error": str | None,
  "test_cases": [ {title, preconditions, steps, expected_result, severity} ],
  "source_nodes": [ {node_id, version_id, logical_key, content_hash_at_generation} ]
}
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.config import GENERATIONS_FILE

_lock = threading.Lock()


def _load() -> list[dict]:
    if not Path(GENERATIONS_FILE).exists():
        return []
    with open(GENERATIONS_FILE, "r") as f:
        content = f.read().strip()
        return json.loads(content) if content else []


def _save(records: list[dict]) -> None:
    with open(GENERATIONS_FILE, "w") as f:
        json.dump(records, f, indent=2)


def add_generation(record: dict) -> dict:
    record = dict(record)
    record.setdefault("id", str(uuid.uuid4()))
    record.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    with _lock:
        records = _load()
        records.append(record)
        _save(records)
    return record


def get_generation(generation_id: str) -> dict | None:
    with _lock:
        for r in _load():
            if r["id"] == generation_id:
                return r
    return None


def get_generations_by_selection(selection_id: str) -> list[dict]:
    with _lock:
        return [r for r in _load() if r["selection_id"] == selection_id]


def get_generations_by_node(node_id: str = None, logical_key: str = None) -> list[dict]:
    with _lock:
        records = _load()
    out = []
    for r in records:
        for sn in r.get("source_nodes", []):
            if node_id and sn.get("node_id") == node_id:
                out.append(r)
                break
            if logical_key and sn.get("logical_key") == logical_key:
                out.append(r)
                break
    return out


def find_by_dedup_key(dedup_key: str) -> dict | None:
    with _lock:
        for r in _load():
            if r.get("dedup_key") == dedup_key and r.get("status") == "ok":
                return r
    return None
