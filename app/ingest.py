from sqlalchemy.orm import Session

from app.models import Document, DocumentVersion, Node
from app.pdf_parser import parse_pdf
from app.versioning import match_new_nodes


def get_or_create_document(db: Session, name: str) -> Document:
    doc = db.query(Document).filter(Document.name == name).first()
    if doc is None:
        doc = Document(name=name)
        db.add(doc)
        db.flush()
    return doc


def latest_version(db: Session, document_id: str) -> DocumentVersion | None:
    return (
        db.query(DocumentVersion)
        .filter(DocumentVersion.document_id == document_id)
        .order_by(DocumentVersion.version_number.desc())
        .first()
    )


def ingest_pdf(db: Session, document_name: str, pdf_path: str, source_filename: str) -> DocumentVersion:
    raw_nodes = parse_pdf(pdf_path)
    by_temp = {n["temp_id"]: n for n in raw_nodes}
    for n in raw_nodes:
        parent = by_temp.get(n["parent_temp"]) if n["parent_temp"] is not None else None
        n["parent_heading"] = parent["heading"] if parent else ""

    document = get_or_create_document(db, document_name)
    prev_version = latest_version(db, document.id)
    new_version_number = (prev_version.version_number + 1) if prev_version else 1

    version = DocumentVersion(
        document_id=document.id,
        version_number=new_version_number,
        source_filename=source_filename,
    )
    db.add(version)
    db.flush()

    prev_nodes = []
    if prev_version is not None:
        prev_nodes = db.query(Node).filter(Node.version_id == prev_version.id).all()

    match_results = match_new_nodes(prev_nodes, raw_nodes)

    temp_to_dbid: dict[int, str] = {}
    order_counters: dict[int | None, int] = {}

    for n in raw_nodes:
        parent_db_id = temp_to_dbid.get(n["parent_temp"]) if n["parent_temp"] is not None else None
        order_key = n["parent_temp"]
        order_counters[order_key] = order_counters.get(order_key, -1) + 1
        mr = match_results[n["temp_id"]]

        node = Node(
            version_id=version.id,
            logical_key=mr.logical_key,
            parent_id=parent_db_id,
            level=n["level"],
            order_index=order_counters[order_key],
            heading=n["heading"],
            numbering_label=n["numbering_label"],
            node_type=n["node_type"],
            body_text=n["body_text"],
            table_data_json=n["table_data_json"],
            page_number=n["page_number"],
            structural_path=n["structural_path"],
            content_hash=n["content_hash"],
            match_method=mr.method,
            match_score=mr.score,
        )
        db.add(node)
        db.flush()
        temp_to_dbid[n["temp_id"]] = node.id

    db.commit()
    db.refresh(version)
    return version
