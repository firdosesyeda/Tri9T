"""
PDF -> hierarchy tree parser for the CT-200 manual.

Design (see APPROACH.md for full rationale + failure modes):

1. Read every page with pdfplumber. Extract tables first (via
   page.find_tables()) and remember their bounding boxes so their text is
   excluded from the general character stream -- otherwise table cell text
   would double up inside the body text of whatever section surrounds it.

2. Group remaining characters into visual "lines" (by rounded `top`
   coordinate), and compute each line's dominant font size and whether it's
   bold.

3. The single most common font size across the whole document is treated as
   "body text" size. Any line that is BOTH larger than body size AND bold is
   a heading candidate. This is deliberately font-driven, not
   numbering-driven -- it is what lets us detect the unnumbered "Battery
   Installation" heading, which has no numeric prefix at all.

4. Distinct heading candidate sizes are rank-ordered (largest = level 1,
   next = level 2, ...). The very first heading-sized block in the document
   is treated as the document Title (level 0); any further heading-sized
   blocks that appear before the first *numbered* heading (e.g. a subtitle
   like "User & Service Manual") are folded into the title's body text
   rather than becoming siblings -- see APPROACH.md, "title-page subtitle"
   edge case.

5. Nesting is reconstructed with a simple open-heading stack: when a new
   heading of level L arrives, pop the stack until its top has level < L,
   then the new node's parent is the stack top. This correctly handles
   *numbering gaps* (e.g. "6. Troubleshooting" followed directly by
   "6.1.1 Cuff Won't Inflate" with no real "6.1" heading in between) because
   parenting is driven by rendered visual level, not by parsing the
   numbering string.

6. A numbering label (e.g. "3.2.1") is extracted from the heading text via
   regex IF present, and stripped from the stored heading text; if absent,
   numbering_label is None (this is the unnumbered-heading case).

7. Tables become their own child nodes (node_type="table") positioned in
   document reading order under whichever heading was open when the table's
   top-of-bbox occurred.

8. Any embedded raster images (page.images) would become node_type="figure"
   children matched to the nearest preceding caption-like line -- this code
   path exists but is UNTESTED, because the manual in this environment (a
   synthetic stand-in; see scripts/generate_manual_pdfs.py) contains no
   embedded raster images, only caption *text*. Documented as a known
   coverage gap in APPROACH.md.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

import pdfplumber

NUMBERING_RE = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+(.*)$")


@dataclass
class RawNode:
    temp_id: int
    parent_temp: Optional[int]
    level: int
    heading: str
    numbering_label: Optional[str]
    node_type: str
    page_number: Optional[int]
    body_lines: list = field(default_factory=list)
    table_data: Optional[list] = None
    children: list = field(default_factory=list)


def _line_key(top: float, tol: float = 2.0) -> float:
    return round(top / tol) * tol


def _extract_page_blocks(page):
    """Return list of blocks in reading order: {'kind': 'text'|'table', ...}."""
    tables = page.find_tables()
    table_bboxes = [t.bbox for t in tables]

    def in_table(x0, top, x1, bottom):
        for (tx0, ttop, tx1, tbottom) in table_bboxes:
            if x0 >= tx0 - 1 and x1 <= tx1 + 1 and top >= ttop - 1 and bottom <= tbottom + 1:
                return True
        return False

    chars = [c for c in page.chars if not in_table(c["x0"], c["top"], c["x1"], c["bottom"])]

    lines = {}
    for c in chars:
        key = _line_key(c["top"])
        lines.setdefault(key, []).append(c)

    text_blocks = []
    for top, cs in lines.items():
        cs.sort(key=lambda c: c["x0"])
        text = "".join(c["text"] for c in cs).strip()
        if not text:
            continue
        sizes = Counter(round(c["size"], 1) for c in cs)
        dominant_size = sizes.most_common(1)[0][0]
        bold = any("Bold" in (c.get("fontname") or "") for c in cs)
        text_blocks.append({
            "kind": "text", "top": top, "text": re.sub(r"\s+", " ", text),
            "size": dominant_size, "bold": bold,
        })

    table_blocks = []
    for t in tables:
        data = t.extract()
        data = [[(cell or "").strip() for cell in row] for row in data]
        table_blocks.append({"kind": "table", "top": t.bbox[1], "data": data})

    blocks = text_blocks + table_blocks
    blocks.sort(key=lambda b: b["top"])
    return blocks


def _hash(*parts: str) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def parse_pdf(path: str) -> list[dict]:
    """Returns a flat list of node dicts (with parent_temp/temp_id linkage
    and computed structural_path/content_hash), in document order, ready to
    be persisted."""
    all_blocks = []
    with pdfplumber.open(path) as pdf:
        for pno, page in enumerate(pdf.pages, start=1):
            for b in _extract_page_blocks(page):
                b["page"] = pno
                all_blocks.append(b)

    body_size = Counter(
        b["size"] for b in all_blocks if b["kind"] == "text" and not b["bold"]
    ).most_common(1)[0][0]

    def is_heading_candidate(b):
        return b["kind"] == "text" and b["bold"] and b["size"] > body_size + 0.5

    # The single largest heading-candidate size is reserved for the document
    # title (handled specially below as level 0) and excluded from the
    # H1/H2/H3... rank so real sections start cleanly at level 1.
    all_heading_sizes = sorted({b["size"] for b in all_blocks if is_heading_candidate(b)}, reverse=True)
    title_size_guess = all_heading_sizes[0] if all_heading_sizes else None
    heading_sizes = [sz for sz in all_heading_sizes if sz != title_size_guess]
    size_to_level = {sz: i + 1 for i, sz in enumerate(heading_sizes)}

    nodes: list[RawNode] = []
    temp_counter = [0]

    def new_temp_id():
        temp_counter[0] += 1
        return temp_counter[0]

    title_node: Optional[RawNode] = None
    title_size: Optional[float] = None
    first_numbered_seen = False
    stack: list[RawNode] = []  # open headings, ascending level

    def current_leaf():
        return stack[-1] if stack else None

    for b in all_blocks:
        if b["kind"] == "table":
            parent = current_leaf()
            tnode = RawNode(
                temp_id=new_temp_id(),
                parent_temp=parent.temp_id if parent else (title_node.temp_id if title_node else None),
                level=(parent.level + 1) if parent else 1,
                heading=f"Table ({len(b['data'])} rows)",
                numbering_label=None,
                node_type="table",
                page_number=b["page"],
                table_data=b["data"],
            )
            nodes.append(tnode)
            if parent:
                parent.children.append(tnode)
            elif title_node:
                title_node.children.append(tnode)
            continue

        if is_heading_candidate(b):
            m = NUMBERING_RE.match(b["text"])
            numbering_label, heading_text = (m.group(1), m.group(2)) if m else (None, b["text"])

            if title_node is None:
                # First heading-sized block in the doc = the Title (level 0).
                title_node = RawNode(
                    temp_id=new_temp_id(), parent_temp=None, level=0,
                    heading=heading_text, numbering_label=numbering_label,
                    node_type="section", page_number=b["page"],
                )
                title_size = b["size"]
                nodes.append(title_node)
                continue

            if title_size is not None and b["size"] == title_size and not first_numbered_seen:
                # Wrapped title continuation: a second line rendered at the
                # exact same font size as the title, before any real content
                # has started. Concatenate rather than treating as a
                # sibling/subtitle node.
                title_node.heading = (title_node.heading + " " + heading_text).strip()
                continue

            if numbering_label is None and not first_numbered_seen:
                # Subtitle-on-title-page edge case: heading-styled text that
                # appears before any numbered heading, with no numbering of
                # its own -> fold into the title's body rather than treat as
                # a sibling section (see module docstring, step 4).
                title_node.body_lines.append(heading_text)
                continue

            if numbering_label is not None:
                first_numbered_seen = True

            level = size_to_level[b["size"]]
            while stack and stack[-1].level >= level:
                stack.pop()
            parent = stack[-1] if stack else title_node

            node = RawNode(
                temp_id=new_temp_id(),
                parent_temp=parent.temp_id if parent else None,
                level=level, heading=heading_text, numbering_label=numbering_label,
                node_type="section", page_number=b["page"],
            )
            nodes.append(node)
            if parent:
                parent.children.append(node)
            stack.append(node)
        else:
            # Body text line -> append to the currently open heading (or the
            # title, if nothing has opened yet -- covers a title-page byline).
            target = current_leaf() or title_node
            if target is not None:
                target.body_lines.append(b["text"])

    # Finalize: compute body_text, table_data_json, structural_path, content_hash.
    by_temp = {n.temp_id: n for n in nodes}

    def ancestor_chain(n: RawNode):
        chain = []
        cur = n
        while cur is not None:
            chain.append(cur)
            cur = by_temp.get(cur.parent_temp) if cur.parent_temp is not None else None
        return list(reversed(chain))

    out = []
    for n in nodes:
        body_text = " ".join(n.body_lines).strip()
        table_json = json.dumps(n.table_data) if n.table_data is not None else None
        label = f"{n.numbering_label} " if n.numbering_label else ""
        chain = ancestor_chain(n)
        structural_path = " > ".join(
            (f"{c.numbering_label} " if c.numbering_label else "") + c.heading for c in chain
        ) or n.heading
        content_hash = _hash(label + n.heading, body_text, table_json or "")
        out.append({
            "temp_id": n.temp_id,
            "parent_temp": n.parent_temp,
            "level": n.level,
            "heading": n.heading,
            "numbering_label": n.numbering_label,
            "node_type": n.node_type,
            "body_text": body_text,
            "table_data_json": table_json,
            "page_number": n.page_number,
            "structural_path": structural_path,
            "content_hash": content_hash,
        })
    return out
