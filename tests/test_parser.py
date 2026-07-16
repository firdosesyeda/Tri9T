import os
from pathlib import Path

from app.pdf_parser import parse_pdf

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
V1 = str(DATA_DIR / "ct200_manual_v1.pdf")


def _tree():
    return parse_pdf(V1)


def _by_heading(nodes, heading, numbering=None):
    matches = [n for n in nodes if n["heading"] == heading and (numbering is None or n["numbering_label"] == numbering)]
    return matches


def test_duplicate_heading_produces_two_distinct_nodes_with_correct_parents():
    """'Safety Precautions' appears twice (2.2 and 5.3), under different
    parents. The parser must not merge or misattribute them."""
    nodes = _tree()
    dupes = _by_heading(nodes, "Safety Precautions")
    assert len(dupes) == 2

    temp_ids = {n["temp_id"] for n in dupes}
    assert len(temp_ids) == 2, "duplicate heading collapsed into a single node"

    by_temp = {n["temp_id"]: n for n in nodes}
    parents = {by_temp[n["parent_temp"]]["heading"] for n in dupes}
    assert parents == {"Safety Information", "Maintenance"}

    numbering_labels = {n["numbering_label"] for n in dupes}
    assert numbering_labels == {"2.2", "5.3"}


def test_unnumbered_heading_detected_by_font_styling_alone():
    """'Battery Installation' has no numeric prefix; it must still be
    detected as a real heading (via font size + bold) and correctly nested
    under 'Getting Started', not swallowed into a neighboring section's body."""
    nodes = _tree()
    matches = _by_heading(nodes, "Battery Installation")
    assert len(matches) == 1
    node = matches[0]
    assert node["numbering_label"] is None
    assert node["node_type"] == "section"

    by_temp = {n["temp_id"]: n for n in nodes}
    parent = by_temp[node["parent_temp"]]
    assert parent["heading"] == "Getting Started"

    # And it must NOT have leaked into 3.2.1's or 3.1's body text.
    sibling = _by_heading(nodes, "Correct Positioning")[0]
    assert "Battery Installation" not in sibling["body_text"]
    assert "batteries" in node["body_text"].lower()


def test_numbering_gap_still_parents_correctly():
    """Section 6 jumps straight from '6. Troubleshooting' to '6.1.1 Cuff
    Won't Inflate' with no real '6.1' heading rendered. Parenting is driven
    by visual heading level (stack-based), so the child must still attach
    directly under '6. Troubleshooting' rather than being silently dropped,
    orphaned, or attached to the wrong ancestor."""
    nodes = _tree()
    by_temp = {n["temp_id"]: n for n in nodes}
    child = _by_heading(nodes, "Cuff Won't Inflate", numbering="6.1.1")
    assert len(child) == 1
    parent = by_temp[child[0]["parent_temp"]]
    assert parent["heading"] == "Troubleshooting"
    assert parent["numbering_label"] == "6"


def test_table_extracted_as_separate_node_not_merged_into_body_text():
    """The error-code table under 4.3 must become its own table node (with
    parseable row data), and its cell text must not be duplicated inside the
    surrounding section's prose body_text."""
    nodes = _tree()
    error_codes = _by_heading(nodes, "Error Codes")[0]
    assert "E1" not in error_codes["body_text"]  # table content must not leak into prose

    by_temp = {n["temp_id"]: n for n in nodes}
    table_children = [n for n in nodes if n["parent_temp"] == error_codes["temp_id"] and n["node_type"] == "table"]
    assert len(table_children) == 1
    import json
    rows = json.loads(table_children[0]["table_data_json"])
    assert rows[0] == ["Code", "Meaning", "User Action"]
    assert any(row[0] == "E3" for row in rows[1:])


def test_wrapped_title_is_concatenated_not_truncated():
    """The document title wraps across two lines at the same font size; it
    must be reconstructed as a single title, not truncated to the first
    line with the remainder silently swallowed as unrelated body text."""
    nodes = _tree()
    title = nodes[0]
    assert title["level"] == 0
    assert title["heading"] == "CardioTrack CT-200 Home Blood Pressure Monitor"


def test_body_text_survives_a_mid_section_page_break():
    """Section 4 starts on a new page (forced PageBreak in the fixture);
    confirm its body text was still captured, i.e. the page boundary did not
    truncate or drop the section's content."""
    nodes = _tree()
    measurement = _by_heading(nodes, "Taking a Measurement")[0]
    assert "START/STOP" in measurement["body_text"]
    assert len(measurement["body_text"]) > 100
