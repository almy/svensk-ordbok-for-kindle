'Report progress from persisted enrichment artifacts.'

from __future__ import annotations
import collections
import xml.etree.ElementTree as ET
from pathlib import Path

from ordbok.enrichment_common import read_jsonl


def _count(path: Path | None) -> int | None:
    return len(read_jsonl(path)) if path and path.exists() else None

def _matching_count(requests_path: Path, responses_path: Path | None) -> int:
    """Counts responses whose request_id is actually in requests_path, so
    stale leftovers from earlier rounds (different depth/schema, since-pruned
    candidates, etc.) don't inflate progress past the real completion state."""
    if not responses_path or not responses_path.exists():
        return 0
    required = {row["request_id"] for row in read_jsonl(requests_path)}
    done = {row.get("request_id") for row in read_jsonl(responses_path)}
    return len(required & done)

def _fraction(done: int, total: int) -> str:
    pct = (done / total * 100) if total else 100
    return f"{done:,} / {total:,} ({pct:.0f}%)"

def report_status(catalog_path: Path, requests_path: Path | None, responses_path: Path | None, candidates_path: Path | None,
                   val_requests_path: Path | None, val_responses_path: Path | None, overlay_path: Path | None, gaps_path: Path | None) -> str:
    lines = []

    catalog_count = _count(catalog_path)
    if catalog_count is None:
        lines.append("catalog:      not built yet")
    else:
        depths = collections.Counter(row["depth"] for row in read_jsonl(catalog_path))
        lines.append(f"catalog:      {catalog_count:,} senses  ({depths.get('full', 0):,} full, {depths.get('basic', 0):,} basic)")

    requests_count = _count(requests_path)
    if requests_count is None:
        lines.append("generation:   requests not emitted yet")
    else:
        lines.append(f"generation:   {_fraction(_matching_count(requests_path, responses_path), requests_count)} responses saved")

    if candidates_path and candidates_path.exists():
        accepted = _count(candidates_path) or 0
        rejected = _count(candidates_path.with_suffix(".errors.jsonl")) or 0
        lines.append(f"candidates:   {accepted:,} accepted, {rejected:,} rejected")
    else:
        lines.append("candidates:   not imported yet")

    val_requests_count = _count(val_requests_path)
    if val_requests_count is None:
        lines.append("validation:   requests not emitted yet")
    else:
        lines.append(f"validation:   {_fraction(_matching_count(val_requests_path, val_responses_path), val_requests_count)} responses saved")

    if overlay_path and overlay_path.exists():
        metadata = ET.parse(overlay_path).getroot().find("metadata")
        approved = metadata.get("approved-count", "?") if metadata is not None else "?"
        gaps_count = _count(gaps_path) or 0
        lines.append(f"overlay:      {approved} senses approved, {gaps_count:,} rejected/missing (see {gaps_path})")
    else:
        lines.append("overlay:      not built yet")

    return "\n".join(lines)
