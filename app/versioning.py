"""
Cross-version node matching strategy.

Chosen strategy: exact structural-path match first, fuzzy heading-similarity
fallback second. Justification and known failure modes are in APPROACH.md
("Version-matching strategy"), summarized here:

- PASS 1 (exact_path): a new node matches a not-yet-matched node from the
  immediately preceding version if their `structural_path` strings
  (numbering label + heading text of every ancestor, root to self) are
  byte-identical. This is cheap, unambiguous, and correctly disambiguates
  the duplicate-heading case ("Safety Precautions" appears twice in this
  manual, under different parents) because the *path*, not just the leaf
  heading, must match.

- PASS 2 (fuzzy): for anything left unmatched (typically because a heading
  was reworded, e.g. "Cuff Placement" -> "Cuff Fitting & Placement"), we
  score every remaining candidate of the same node_type and same parent-ish
  neighborhood using a weighted blend of rapidfuzz token_sort_ratio on (a)
  the node's own heading text and (b) its immediate parent's heading text.
  The highest-scoring candidate above MATCH_THRESHOLD is accepted as the
  same logical node; below threshold, the node is treated as new.

- Anything from the previous version left unmatched after both passes is
  implicitly "removed as of this version" -- we do not carry it forward,
  but it remains queryable in its original version's node set.

Known failure modes (deliberately not over-engineered further, see
APPROACH.md decision log):
  * A heading rename combined with a large body-text rewrite in the same
    edit can drop below MATCH_THRESHOLD and get treated as delete+add
    instead of a single "changed" node -- there is no semantic/embedding
    similarity fallback, only lexical.
  * Two sibling nodes that both get reworded to very similar new headings
    in the same version could in theory be matched to each other
    (score competition) rather than to their true counterparts; we mitigate
    this by picking matches in descending score order and consuming
    candidates greedily, but do not run global optimal assignment.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from rapidfuzz import fuzz

MATCH_THRESHOLD = 75.0


@dataclass
class MatchResult:
    logical_key: str
    method: str  # "exact_path" | "fuzzy" | "new"
    score: float | None


def match_new_nodes(prev_nodes: list, new_nodes: list) -> dict[int, MatchResult]:
    """
    prev_nodes: list of ORM Node rows from the immediately preceding version.
    new_nodes: list of dicts (as produced by pdf_parser.parse_pdf, PLUS a
               resolved 'structural_path' and 'parent_heading' key) keyed by
               temp_id.

    Returns: {temp_id: MatchResult} for every new node.
    """
    if not prev_nodes:
        return {n["temp_id"]: MatchResult(logical_key=str(uuid.uuid4()), method=None, score=None)
                for n in new_nodes}

    remaining_prev = {p.id: p for p in prev_nodes}
    prev_by_path = {}
    for p in prev_nodes:
        prev_by_path.setdefault(p.structural_path, []).append(p.id)

    results: dict[int, MatchResult] = {}
    unmatched_new = []

    # Pass 1: exact structural path.
    for n in new_nodes:
        candidates = [pid for pid in prev_by_path.get(n["structural_path"], []) if pid in remaining_prev]
        if candidates:
            pid = candidates[0]
            p = remaining_prev.pop(pid)
            results[n["temp_id"]] = MatchResult(logical_key=p.logical_key, method="exact_path", score=1.0)
        else:
            unmatched_new.append(n)

    # Pass 2: fuzzy, highest score wins, greedy consumption, same node_type only.
    scored = []
    for n in unmatched_new:
        for pid, p in remaining_prev.items():
            if p.node_type != n["node_type"]:
                continue
            own_score = fuzz.token_sort_ratio(n["heading"], p.heading)
            parent_score = fuzz.token_sort_ratio(n.get("parent_heading", ""), _parent_heading_of(p))
            blended = 0.7 * own_score + 0.3 * parent_score
            scored.append((blended, n["temp_id"], pid))

    scored.sort(key=lambda t: t[0], reverse=True)
    matched_temp_ids = set()
    for blended, temp_id, pid in scored:
        if temp_id in matched_temp_ids or pid not in remaining_prev:
            continue
        if blended < MATCH_THRESHOLD:
            continue
        p = remaining_prev.pop(pid)
        results[temp_id] = MatchResult(logical_key=p.logical_key, method="fuzzy", score=blended / 100.0)
        matched_temp_ids.add(temp_id)

    # Anything still unmatched is a genuinely new node.
    for n in unmatched_new:
        if n["temp_id"] not in results:
            results[n["temp_id"]] = MatchResult(logical_key=str(uuid.uuid4()), method="new", score=None)

    return results


def _parent_heading_of(node) -> str:
    return node.parent.heading if node.parent is not None else ""
