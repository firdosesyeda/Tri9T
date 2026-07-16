from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ---------- Browse API ----------

class NodeSummary(BaseModel):
    id: str
    version_id: str
    logical_key: str
    parent_id: Optional[str]
    level: int
    order_index: int
    heading: str
    numbering_label: Optional[str]
    node_type: str
    structural_path: str
    content_hash: str
    page_number: Optional[int]
    has_children: bool

    model_config = ConfigDict(from_attributes=True)


class NodeDetail(NodeSummary):
    body_text: str
    table_data: Optional[list] = None
    children: list["NodeSummary"] = Field(default_factory=list)


class DiffResult(BaseModel):
    logical_key: str
    changed: bool
    exists_in_from: bool
    exists_in_to: bool
    from_version: Optional[int]
    to_version: Optional[int]
    from_content_hash: Optional[str]
    to_content_hash: Optional[str]
    summary: str


# ---------- Selection API ----------

class CreateSelectionRequest(BaseModel):
    name: str
    document_id: str
    node_ids: list[str] = Field(..., min_length=1)


class SelectionResponse(BaseModel):
    id: str
    name: str
    document_id: str
    created_at: datetime
    node_ids: list[str]

    model_config = ConfigDict(from_attributes=True)


# ---------- LLM structured output ----------

class TestCase(BaseModel):
    title: str
    preconditions: str = ""
    steps: list[str] = Field(..., min_length=1)
    expected_result: str
    severity: str = "medium"

    @field_validator("severity")
    @classmethod
    def _severity_ok(cls, v):
        v = (v or "medium").lower().strip()
        return v if v in {"low", "medium", "high", "critical"} else "medium"


class TestCaseList(BaseModel):
    test_cases: list[TestCase] = Field(..., min_length=1, max_length=8)


# ---------- Generation API ----------

class GenerateRequest(BaseModel):
    selection_id: str
    force_regenerate: bool = False


class SourceNodeStatus(BaseModel):
    node_id: str
    logical_key: str
    heading: str
    status: str  # "current" | "stale" | "deleted"
    diff_summary: Optional[str] = None


class GenerationResponse(BaseModel):
    id: str
    selection_id: str
    status: str
    created_at: str
    test_cases: list[TestCase] = Field(default_factory=list)
    error: Optional[str] = None
    reused_existing: bool = False
    source_node_status: list[SourceNodeStatus] = Field(default_factory=list)
