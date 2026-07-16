import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Column, String, Integer, Text, ForeignKey, DateTime, Float, UniqueConstraint
)
from sqlalchemy.orm import relationship

from app.database import Base


def now_utc():
    return datetime.now(timezone.utc)


def gen_uuid():
    return str(uuid.uuid4())


class Document(Base):
    """A logical document identity (e.g. 'CT-200 Manual'). Versions hang off this."""
    __tablename__ = "documents"

    id = Column(String, primary_key=True, default=gen_uuid)
    name = Column(String, nullable=False, unique=True)
    created_at = Column(DateTime, default=now_utc)

    versions = relationship("DocumentVersion", back_populates="document",
                             order_by="DocumentVersion.version_number")


class DocumentVersion(Base):
    __tablename__ = "document_versions"

    id = Column(String, primary_key=True, default=gen_uuid)
    document_id = Column(String, ForeignKey("documents.id"), nullable=False)
    version_number = Column(Integer, nullable=False)
    source_filename = Column(String, nullable=False)
    ingested_at = Column(DateTime, default=now_utc)

    document = relationship("Document", back_populates="versions")
    nodes = relationship("Node", back_populates="version", cascade="all, delete-orphan")

    __table_args__ = (UniqueConstraint("document_id", "version_number", name="uq_doc_version"),)


class Node(Base):
    """
    A single hierarchy node (heading + its own body text, up to but not
    including the next heading of >= its level).

    logical_key: stable identifier shared by the "same" node across document
    versions, assigned by the version-matching strategy at ingestion time.
    Two Node rows (different `version_id`) with the same `logical_key` are
    considered the same logical node. A logical_key that only appears in an
    older version and not the latest one means that node was removed.
    """
    __tablename__ = "nodes"

    id = Column(String, primary_key=True, default=gen_uuid)
    version_id = Column(String, ForeignKey("document_versions.id"), nullable=False)
    logical_key = Column(String, nullable=False, index=True)

    parent_id = Column(String, ForeignKey("nodes.id"), nullable=True)
    level = Column(Integer, nullable=False)  # 0 = title, 1 = H1, 2 = H2, 3 = H3, ...
    order_index = Column(Integer, nullable=False)  # sibling order, for stable listing

    heading = Column(Text, nullable=False)
    numbering_label = Column(String, nullable=True)  # e.g. "3.2.1", None if unnumbered
    node_type = Column(String, nullable=False, default="section")  # section|table|figure
    body_text = Column(Text, nullable=False, default="")
    table_data_json = Column(Text, nullable=True)  # JSON-encoded rows, if node_type=table
    page_number = Column(Integer, nullable=True)

    structural_path = Column(Text, nullable=False)  # "Root > 4. Operation > 4.3 Error Codes"
    content_hash = Column(String, nullable=False, index=True)  # hash of heading+body (+table)

    # Populated only for nodes ingested as part of a re-ingestion (version > 1),
    # for transparency / debugging of the matching strategy.
    match_method = Column(String, nullable=True)  # exact_path|fuzzy|new
    match_score = Column(Float, nullable=True)

    version = relationship("DocumentVersion", back_populates="nodes")
    children = relationship("Node", backref="parent", remote_side=[id])


class Selection(Base):
    """A named, version-pinned set of nodes submitted for QA test-case generation."""
    __tablename__ = "selections"

    id = Column(String, primary_key=True, default=gen_uuid)
    name = Column(String, nullable=False)
    document_id = Column(String, ForeignKey("documents.id"), nullable=False)
    created_at = Column(DateTime, default=now_utc)

    items = relationship("SelectionNode", back_populates="selection", cascade="all, delete-orphan")


class SelectionNode(Base):
    """
    Version-pinned reference: (node_id, version_id) captured at selection time,
    plus the content_hash at that moment so we can always tell later whether
    the underlying text has since changed -- even if node_id/version_id still
    resolve to *a* row (they always will; SQLite rows aren't mutated in place).
    """
    __tablename__ = "selection_nodes"

    id = Column(String, primary_key=True, default=gen_uuid)
    selection_id = Column(String, ForeignKey("selections.id"), nullable=False)
    node_id = Column(String, ForeignKey("nodes.id"), nullable=False)
    version_id = Column(String, ForeignKey("document_versions.id"), nullable=False)
    logical_key = Column(String, nullable=False)
    content_hash_at_selection = Column(String, nullable=False)

    selection = relationship("Selection", back_populates="items")
