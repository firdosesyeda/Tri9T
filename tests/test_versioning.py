from pathlib import Path

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.ingest import ingest_pdf
from app.models import Document, DocumentVersion, Node

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
V1 = str(DATA_DIR / "ct200_manual_v1.pdf")
V2 = str(DATA_DIR / "ct200_manual_v2.pdf")

DOC_NAME = "CT-200 Manual (versioning test)"


def _fresh_db() -> Session:
    return SessionLocal()


def _ingest_both_versions():
    db = _fresh_db()
    # Use a unique doc name per test run to avoid clashing with a previous
    # run's rows in the shared test sqlite file.
    import uuid
    name = f"{DOC_NAME}-{uuid.uuid4()}"
    v1 = ingest_pdf(db, name, V1, "ct200_manual_v1.pdf")
    v2 = ingest_pdf(db, name, V2, "ct200_manual_v2.pdf")
    return db, v1, v2


def test_unchanged_node_keeps_same_logical_key_across_versions():
    db, v1, v2 = _ingest_both_versions()
    n1 = {n.structural_path: n for n in db.query(Node).filter(Node.version_id == v1.id).all()}
    n2 = {n.structural_path: n for n in db.query(Node).filter(Node.version_id == v2.id).all()}

    path = "CardioTrack CT-200 Home Blood Pressure Monitor > 3 Getting Started > 3.1 Package Contents"
    assert path in n1 and path in n2
    assert n1[path].logical_key == n2[path].logical_key
    assert n1[path].content_hash == n2[path].content_hash


def test_reworded_heading_is_fuzzy_matched_not_treated_as_new():
    db, v1, v2 = _ingest_both_versions()
    v1_nodes = db.query(Node).filter(Node.version_id == v1.id).all()
    v2_nodes = db.query(Node).filter(Node.version_id == v2.id).all()

    v1_cuff = next(n for n in v1_nodes if n.heading == "Cuff Placement")
    v2_cuff = next(n for n in v2_nodes if n.heading == "Cuff Fitting & Placement")

    assert v1_cuff.logical_key == v2_cuff.logical_key
    assert v2_cuff.match_method == "fuzzy"
    assert v2_cuff.content_hash != v1_cuff.content_hash  # heading text itself changed


def test_content_change_flagged_via_exact_path_match():
    """4.3 Error Codes keeps the exact same heading/path but the pressure
    threshold text changes 300 -> 320; must match via exact_path and be
    detectable as changed via content_hash."""
    db, v1, v2 = _ingest_both_versions()
    v1_err = next(n for n in db.query(Node).filter(Node.version_id == v1.id) if n.heading == "Error Codes")
    v2_err = next(n for n in db.query(Node).filter(Node.version_id == v2.id) if n.heading == "Error Codes")

    assert v1_err.logical_key == v2_err.logical_key
    assert v2_err.match_method == "exact_path"
    assert v1_err.content_hash != v2_err.content_hash
    assert "320" in v2_err.body_text
    assert "320" not in v1_err.body_text


def test_removed_section_not_present_in_latest_but_recoverable_from_old_version():
    db, v1, v2 = _ingest_both_versions()
    v1_headings = {n.heading for n in db.query(Node).filter(Node.version_id == v1.id)}
    v2_headings = {n.heading for n in db.query(Node).filter(Node.version_id == v2.id)}

    assert "Warranty" in v1_headings
    assert "Warranty" not in v2_headings


def test_new_section_gets_new_logical_key():
    db, v1, v2 = _ingest_both_versions()
    v1_headings = {n.heading for n in db.query(Node).filter(Node.version_id == v1.id)}
    v2_nodes = list(db.query(Node).filter(Node.version_id == v2.id))
    reg = next(n for n in v2_nodes if n.heading == "Regulatory Compliance")

    assert "Regulatory Compliance" not in v1_headings
    assert reg.match_method == "new"


def test_duplicate_heading_disambiguated_correctly_across_versions():
    """Both 'Safety Precautions' sections are unchanged in v2. The matcher
    must map each to its own v1 counterpart (by full structural path, not
    just heading text) rather than cross-wiring them or merging them."""
    db, v1, v2 = _ingest_both_versions()
    v1_dupes = {n.numbering_label: n for n in db.query(Node).filter(Node.version_id == v1.id) if n.heading == "Safety Precautions"}
    v2_dupes = {n.numbering_label: n for n in db.query(Node).filter(Node.version_id == v2.id) if n.heading == "Safety Precautions"}

    assert set(v1_dupes) == {"2.2", "5.3"}
    assert set(v2_dupes) == {"2.2", "5.3"}
    assert v1_dupes["2.2"].logical_key == v2_dupes["2.2"].logical_key
    assert v1_dupes["5.3"].logical_key == v2_dupes["5.3"].logical_key
    assert v1_dupes["2.2"].logical_key != v1_dupes["5.3"].logical_key
    # Both are byte-identical between versions -> unchanged.
    assert v1_dupes["2.2"].content_hash == v2_dupes["2.2"].content_hash
    assert v1_dupes["5.3"].content_hash == v2_dupes["5.3"].content_hash
