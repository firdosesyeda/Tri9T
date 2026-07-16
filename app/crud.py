from __future__ import annotations

import difflib
import json

from sqlalchemy.orm import Session

from app.models import Node, DocumentVersion, Selection, SelectionNode


def node_has_children(db: Session, node_id: str) -> bool:
    return db.query(Node.id).filter(Node.parent_id == node_id).first() is not None


def node_to_summary_dict(db: Session, node: Node) -> dict:
    return {
        "id": node.id,
        "version_id": node.version_id,
        "logical_key": node.logical_key,
        "parent_id": node.parent_id,
        "level": node.level,
        "order_index": node.order_index,
        "heading": node.heading,
        "numbering_label": node.numbering_label,
        "node_type": node.node_type,
        "structural_path": node.structural_path,
        "content_hash": node.content_hash,
        "page_number": node.page_number,
        "has_children": node_has_children(db, node.id),
    }


def node_to_detail_dict(db: Session, node: Node) -> dict:
    d = node_to_summary_dict(db, node)
    children = (
        db.query(Node)
        .filter(Node.parent_id == node.id)
        .order_by(Node.order_index)
        .all()
    )
    d["body_text"] = node.body_text
    d["table_data"] = json.loads(node.table_data_json) if node.table_data_json else None
    d["children"] = [node_to_summary_dict(db, c) for c in children]
    return d


def get_version(db: Session, document_id: str, version_number: int | None) -> DocumentVersion | None:
    q = db.query(DocumentVersion).filter(DocumentVersion.document_id == document_id)
    if version_number is None:
        return q.order_by(DocumentVersion.version_number.desc()).first()
    return q.filter(DocumentVersion.version_number == version_number).first()


def latest_node_for_logical_key(db: Session, document_id: str, logical_key: str) -> Node | None:
    """Latest version's node for a given logical_key, or None if that logical
    node does not exist in the latest version (i.e. it was removed)."""
    latest = get_version(db, document_id, None)
    if latest is None:
        return None
    return (
        db.query(Node)
        .filter(Node.version_id == latest.id, Node.logical_key == logical_key)
        .first()
    )


def find_node_by_logical_key_in_version(db: Session, version_id: str, logical_key: str) -> Node | None:
    return (
        db.query(Node)
        .filter(Node.version_id == version_id, Node.logical_key == logical_key)
        .first()
    )


def text_diff_summary(old_text: str, new_text: str, context: int = 6) -> str:
    """Lightweight word-level diff summary, not a full unified diff -- good
    enough to show *what* changed at a glance without dumping the whole node."""
    if old_text == new_text:
        return "no textual change"
    old_words = old_text.split()
    new_words = new_text.split()
    sm = difflib.SequenceMatcher(a=old_words, b=new_words)
    parts = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        old_chunk = " ".join(old_words[i1:i2])[:80]
        new_chunk = " ".join(new_words[j1:j2])[:80]
        if tag == "replace":
            parts.append(f'"{old_chunk}" -> "{new_chunk}"')
        elif tag == "delete":
            parts.append(f'removed "{old_chunk}"')
        elif tag == "insert":
            parts.append(f'added "{new_chunk}"')
    if not parts:
        return "text changed (whitespace/formatting only)"
    return "; ".join(parts[:context])


def build_selection_excerpt(db: Session, selection: Selection) -> str:
    """Reconstructs the text that was selected, in a stable order, for
    handing to the LLM. Uses the exact node+version pinned at selection time,
    NOT whatever the latest version currently says."""
    chunks = []
    for item in sorted(selection.items, key=lambda i: i.node_id):
        node = db.query(Node).filter(Node.id == item.node_id).first()
        if node is None:
            continue
        label = f"{node.numbering_label} " if node.numbering_label else ""
        chunks.append(f"## {label}{node.heading}\n{node.body_text}")
    return "\n\n".join(chunks)
