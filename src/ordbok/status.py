'Report progress from persisted enrichment artifacts.'

from __future__ import annotations
import collections
from pathlib import Path

from ordbok.enrichment_common import read_jsonl
from ordbok.quality import _approved_senses


def _count(path: Path | None) -> int | None:
    return len(read_jsonl(path)) if path and path.exists() else None

def _matching_count(requests_path: Path, responses_path: Path | None) -> int:
    """Counts responses whose request_id is actually in requests_path, so
    stale leftovers from earlier rounds (different depth/schema, since-pruned
    candidates, etc.) don't inflate progress past the real completion state."""
    if not responses_path or not responses_path.exists():
        return 0
    required = {row["request_id"]: row for row in read_jsonl(requests_path)}
    done = set()
    for row in read_jsonl(responses_path):
        request = required.get(row.get("request_id"))
        if request is None:
            continue
        if any(row.get(field) != request[field] for field in
               ("run_id", "generation_run_id", "validation_run_id", "candidate_hash") if field in request):
            continue
        if request.get("run_id") and row.get("source_hash") != request.get("entry", {}).get("source_hash"):
            continue
        done.add(row["request_id"])
    return len(done)

def _fraction(done: int, total: int) -> str:
    pct = (done / total * 100) if total else 100
    return f"{done:,} / {total:,} ({pct:.0f}%)"

def report_status(catalog_path: Path, requests_path: Path | None, responses_path: Path | None, candidates_path: Path | None,
                   val_requests_path: Path | None, val_responses_path: Path | None, overlay_path: Path | None, gaps_path: Path | None) -> str:
    lines = []

    catalog = read_jsonl(catalog_path) if catalog_path.exists() else None
    if catalog is None:
        lines.append("catalog:      not built yet")
    else:
        depths = collections.Counter(row["depth"] for row in catalog)
        lines.append(f"catalog:      {len(catalog):,} senses  ({depths.get('full', 0):,} full, {depths.get('basic', 0):,} basic)")

    if overlay_path and overlay_path.exists() and catalog is not None:
        approved = len(_approved_senses(catalog, overlay_path))
        lines.append(f"overlay:      {approved:,} senses approved, {len(catalog) - approved:,} uncovered")
    elif overlay_path and overlay_path.exists():
        lines.append("overlay:      catalog unavailable; coverage unknown")
    else:
        lines.append("overlay:      not built yet")

    del catalog
    lines.append("run artifacts (separate from active-edition coverage):")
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

    if gaps_path and gaps_path.exists():
        states = collections.Counter(row.get("status", "unknown") for row in read_jsonl(gaps_path))
        details = ", ".join(f"{key}: {value:,}" for key, value in sorted(states.items()))
        lines.append(f"run gaps:     {sum(states.values()):,}" + (f" ({details})" if details else "") + f"; {gaps_path}")
    else:
        lines.append("run gaps:     report unavailable")

    return "\n".join(lines)
