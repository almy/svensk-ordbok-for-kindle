'Stratified sampling, editorial review, and release quality auditing.'

from __future__ import annotations
import collections
import json
import random
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from ordbok import transform

from ordbok.enrichment_common import (
    ContractError, REVIEW_SEED, digest_bytes, read_jsonl, write_jsonl,
)
from ordbok.contracts import _is_ranking, _source_examples


def _pos_group(row: dict[str, Any]) -> str:
    label = row.get("entry", {}).get("part_of_speech", "").strip().casefold()
    if re.match(r"se\b", label):
        return "redirect"
    if "artikel" in label:
        return "artikel"
    stem = re.sub(r"[\s.]", "", label.split(",")[0])
    for prefix in ("subst", "adj", "adv", "verb", "prep", "pron", "konj", "interj", "räkn", "förk",
                   "namn", "infinitivmärke", "partikel"):
        if stem.startswith(prefix):
            return prefix
    return "unknown"

def _secondary(row: dict[str, Any]) -> bool:
    return not row.get("is_primary_sense", row.get("sense_id", "-1").endswith("-1"))

def _stratified(rows: list[dict[str, Any]], size: int, seed: int, editorial: bool) -> list[dict[str, Any]]:
    """Shuffle within strata, then draw without replacement across strata."""
    rng = random.Random(seed)
    population = sorted(rows, key=lambda row: row.get("sense_key") or row["request_id"])
    rng.shuffle(population)
    selected = []
    seen = set()
    buckets: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    redirects = []
    for row in population:
        entry = row.get("entry", {})
        pos = _pos_group(row)
        if pos == "redirect":
            redirects.append(row)
            continue
        kind = entry.get("source_kind", "")
        if editorial:
            buckets["kind:" + kind].append(row)
            buckets["pos:" + pos].append(row)
            if _secondary(row):
                buckets["secondary"].append(row)
            if entry.get("homograph"):
                buckets["homograph"].append(row)
        labels = row.get("priorities") or (["idiom"] if kind == "idiom" else [])
        for label in labels:
            buckets[label].append(row)
        if not editorial and not labels:
            buckets["other:" + pos].append(row)

    def draw(keys: list[str], once: bool = False) -> None:
        while keys and len(selected) < size:
            for key in keys:
                bucket = buckets[key]
                while bucket and bucket[-1]["request_id"] in seen:
                    bucket.pop()
                if bucket:
                    row = bucket.pop()
                    selected.append(row)
                    seen.add(row["request_id"])
                    if len(selected) == size:
                        return
            if once:
                return
            keys = [key for key in keys if buckets[key]]

    if editorial:
        draw(["kind:idiom", "secondary", "homograph", "kind:compound", "kind:lexin"], once=True)
        keys = sorted(key for key in buckets if key not in {"kind:idiom", "kind:lexin", "pos:unknown"})
        rng.shuffle(keys)
        draw(keys)
        draw(["pos:unknown"])
    else:
        priority_order = ["idiom", "pragmatics", "particle", "phrasal_verb", "advanced", "contrast", "grammar"]
        draw(priority_order + sorted(key for key in buckets if key not in priority_order and not key.startswith("other:")))
        keys = sorted(key for key in buckets if key.startswith("other:"))
        rng.shuffle(keys)
        draw(keys)
    # A redirect names a target, not a distinct POS. Never crowd genuine
    # entries out of the review or make a batch start with the alphabet.
    remaining = size - len(selected)
    selected.extend(redirects[:min(remaining, 1) if editorial else remaining])
    return selected

def select_batch(rows: list[dict[str, Any]], limit: int | None, seed: int = REVIEW_SEED) -> list[dict[str, Any]]:
    """Choose pending work once, after filtering and before retrying batches."""
    if limit is not None and limit < 0:
        raise ContractError("limit must not be negative")
    return _stratified(rows, len(rows) if limit is None else limit, seed, editorial=False)

def _pinned_legacy_overlay(path: Path) -> bool:
    # The original pilot input and saved pre-review base predate per-sense IDs.
    manifest = json.loads(Path("data/overlays/approved-sha256.json").read_text(encoding="utf-8"))
    return manifest.get("schema_version") == 1 and digest_bytes(path.read_bytes()) in (
        manifest["overlays"]["enrichment-overlay.xml"], manifest["legacy_base_sha256"])


def _approved_senses(catalog: list[dict[str, Any]], overlay_path: Path) -> dict[str, tuple[ET.Element, ET.Element]]:
    root = ET.parse(overlay_path).getroot()
    if root.tag != "enrichment-overlay" or root.get("schema-version") != "2":
        raise ContractError("unsupported enrichment overlay")
    requests = {(row["entry"]["source_hash"], row["entry"]["source_kind"], row["sense_id"]): row for row in catalog}
    if len(requests) != len(catalog):
        raise ContractError("duplicate catalog sense identity")
    approved = {}
    legacy = None
    for entry in root.findall("entry"):
        for sense in entry.findall("sense"):
            if sense.get("kind") != "enrichment":
                continue
            row = requests.get((entry.get("source-hash"), entry.get("source-kind"), sense.get("id")))
            if row is None:
                continue
            request_id = row["request_id"]
            if "sense-key" not in sense.attrib and "request-id" not in sense.attrib:
                if legacy is None:
                    legacy = _pinned_legacy_overlay(overlay_path)
                if legacy:
                    sense.set("sense-key", row["sense_key"])
                    sense.set("request-id", request_id)
            if (not row.get("sense_key") or not request_id
                    or sense.get("sense-key") != row["sense_key"]
                    or sense.get("request-id") != request_id
                    or not re.fullmatch(r"[0-9a-f]{64}", sense.get("approval-ref", ""))
                    or entry.get("headword") != row["entry"]["headword"]):
                raise ContractError(f"missing or invalid approval identity: {request_id}")
            if request_id in approved:
                raise ContractError(f"duplicate approved sense: {request_id}")
            approved[request_id] = (entry, sense)
    return approved

def _review_context(row: dict[str, Any], entry: ET.Element, sense: ET.Element) -> dict[str, str]:
    context = {"headword": row["entry"]["headword"], "content_hash": digest_bytes(
        ET.tostring(sense) + b"".join(ET.tostring(child) for child in entry if child.tag != "sense"))}
    if "sense_key" in row:
        context["sense_key"] = row["sense_key"]
    return context

def _quality_issues(population: list[dict[str, Any]], approved: dict[str, tuple[ET.Element, ET.Element]]) -> dict[str, int]:
    issues: collections.Counter[str] = collections.Counter()
    seen_examples: dict[str, set[str]] = collections.defaultdict(set)
    checked_entries = set()
    for row in population:
        entry, sense = approved[row["request_id"]]
        if entry not in checked_entries:
            checked_entries.add(entry)
            overviews = entry.findall("entry-overview")
            if len(overviews) > 1 or (overviews and row.get("sense_count") == 1):
                issues["invalid_overview"] += 1
            if any(_is_ranking(transform.text(node)) for node in [*overviews, *entry.findall("word-family/related")]):
                issues["unsupported_frequency"] += 1
        definition = transform.child_text(sense, "expanded-definition")
        if not definition or not transform.child_text(sense, "example"):
            issues["missing_definition_or_example"] += 1
        if any(_is_ranking(transform.text(node)) for node in sense if node.tag in {"expanded-definition", "usage-note", "nuance"}):
            issues["unsupported_frequency"] += 1
        source_examples = _source_examples(row)
        seen = seen_examples[row["entry"]["source_hash"]]
        for node in [*sense.findall("example"), *sense.findall("example-contrast")]:
            key = transform.example_key(transform.text(node))
            if not key or key in seen or key in source_examples:
                issues["duplicate_or_empty_example"] += 1
            seen.add(key)
    return dict(issues)

def audit_release(catalog_path: Path, overlay_path: Path, editorial_path: Path) -> dict[str, Any]:
    catalog = read_jsonl(catalog_path)
    approved = _approved_senses(catalog, overlay_path)
    population = [row for row in catalog if row["request_id"] in approved]
    catalog_by_request = {row["request_id"]: row for row in catalog}
    existing = [row for row in catalog if row["entry"]["source_kind"] in {"lexin", "compound"}]
    existing_approved = sum(row["request_id"] in approved for row in existing)
    reviews = read_jsonl(editorial_path)
    review_failures: list[str] = []
    review_issue_counts: collections.Counter[str] = collections.Counter()
    required_review_fields = {"request_id", "source_kind", "part_of_speech", "homograph", "sense_id", "reviewed", "meaning_error", "part_of_speech_error", "minor_style_issue"}
    sampled = []
    for review in reviews:
        if not required_review_fields <= set(review) or set(review) - required_review_fields - {"headword", "sense_key", "content_hash"}:
            review_issue_counts["have invalid fields"] += 1
            continue
        catalog_row = catalog_by_request.get(review["request_id"])
        if catalog_row is None:
            review_issue_counts["have unknown request IDs"] += 1
            continue
        if review["request_id"] not in approved:
            review_issue_counts["are not approved in the overlay"] += 1
            continue
        context = _review_context(catalog_row, *approved[review["request_id"]])
        if any(review.get(key) != value for key, value in context.items() if key in review or "sense_key" in catalog_row):
            review_issue_counts["have stale or missing content identities"] += 1
        sampled.append(catalog_row)
        expected = {
            "source_kind": catalog_row["entry"]["source_kind"],
            "part_of_speech": catalog_row["entry"]["part_of_speech"],
            "homograph": catalog_row["entry"]["homograph"],
            "sense_id": catalog_row["sense_id"],
        }
        if any(review[field] != value for field, value in expected.items()):
            review_issue_counts["have identities that do not match the catalog"] += 1
        if review["reviewed"] is not True or any(not isinstance(review[field], bool) for field in ("meaning_error", "part_of_speech_error", "minor_style_issue")):
            review_issue_counts["are incomplete"] += 1
    review_failures.extend(f"{count} editorial rows {issue}" for issue, count in sorted(review_issue_counts.items()))
    meaning_errors = sum(row.get("meaning_error") is True for row in reviews)
    pos_errors = sum(row.get("part_of_speech_error") is True for row in reviews)
    minor_style = sum(row.get("minor_style_issue") is True for row in reviews)
    represented_kinds = {row["entry"]["source_kind"] for row in sampled}
    available_kinds = {row["entry"]["source_kind"] for row in population}
    if not available_kinds.issubset(represented_kinds):
        review_failures.append("editorial sample does not cover every approved source kind")
    pos_groups = {_pos_group(row) for row in population} - {"unknown", "redirect"}
    sampled_pos = {_pos_group(row) for row in sampled} - {"unknown", "redirect"}
    if len(sampled_pos) < min(5, len(pos_groups)):
        review_failures.append("editorial sample covers too few parts of speech")
    if sum(_pos_group(row) == "redirect" for row in sampled) > 1:
        review_failures.append("editorial sample contains multiple cross-reference redirects")
    eligible = [row for row in population if _pos_group(row) != "redirect"]
    if any(row["entry"].get("homograph") for row in eligible) and not any(row["entry"].get("homograph") for row in sampled):
        review_failures.append("editorial sample contains no homographs")
    if any(map(_secondary, eligible)) and not any(map(_secondary, sampled)):
        review_failures.append("editorial sample contains no secondary senses")
    if any(row["entry"]["source_kind"] == "idiom" for row in catalog) and "idiom" not in represented_kinds:
        review_failures.append("editorial sample contains no approved idioms")
    priorities = collections.Counter(label for row in eligible for label in row.get("priorities", []))
    sampled_priorities = collections.Counter(label for row in sampled for label in row.get("priorities", []))
    for label in sorted(priorities.keys() - sampled_priorities.keys()):
        review_failures.append(f"editorial sample omits priority: {label}")
    quality = _quality_issues(population, approved)
    review_failures.extend(f"{count} overlay quality issues: {issue}" for issue, count in sorted(quality.items()))
    report = {
        "existing_total": len(existing), "existing_approved": existing_approved,
        "existing_coverage": existing_approved / len(existing) if existing else 1.0,
        "editorial_sample": len(reviews),
        "quality_issues": quality, "editorial_pos": sorted(sampled_pos),
        "approved_priorities": dict(priorities), "editorial_priorities": dict(sampled_priorities),
        "editorial_secondary": sum(map(_secondary, sampled)),
        "editorial_homographs": sum(bool(row["entry"].get("homograph")) for row in sampled),
        "approved_by_kind": dict(collections.Counter(row["entry"]["source_kind"] for row in population)),
        "total_by_kind": dict(collections.Counter(row["entry"]["source_kind"] for row in catalog)),
        "meaning_errors": meaning_errors, "part_of_speech_errors": pos_errors,
        "minor_style_rate": minor_style / len(reviews) if reviews else 1.0,
    }
    failures = list(dict.fromkeys(review_failures))
    if report["existing_coverage"] < 0.99: failures.append("existing enrichment coverage is below 99%")
    if len(reviews) < 200: failures.append("editorial sample contains fewer than 200 entries")
    if meaning_errors or pos_errors: failures.append("editorial sample contains meaning/POS errors")
    if report["minor_style_rate"] > 0.02: failures.append("minor style issue rate exceeds 2%")
    report["release_ready"] = not failures
    report["failures"] = failures
    return report

def prepare_editorial_review(catalog_path: Path, overlay_path: Path, output: Path, sample_size: int = 200, seed: int = REVIEW_SEED) -> None:
    """Write a deterministic, stratified review template without approving it."""
    if sample_size < 1:
        raise ContractError("sample size must be positive")
    catalog = read_jsonl(catalog_path)
    approved = _approved_senses(catalog, overlay_path)
    population = [row for row in catalog if row["request_id"] in approved]
    selected = _stratified(population, sample_size, seed, editorial=True)
    rows = [{
        "request_id": row["request_id"],
        **_review_context(row, *approved[row["request_id"]]),
        "source_kind": row["entry"]["source_kind"],
        "part_of_speech": row["entry"]["part_of_speech"],
        "homograph": row["entry"]["homograph"],
        "sense_id": row["sense_id"],
        "reviewed": False,
        "meaning_error": False,
        "part_of_speech_error": False,
        "minor_style_issue": False,
    } for row in selected]
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with output.open("x", encoding="utf-8", newline="\n") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    except FileExistsError as error:
        raise ContractError(f"refusing to overwrite existing review: {output}") from error
    cards = []
    for row in selected:
        entry, sense = approved[row["request_id"]]
        cards.append({
            "request_id": row["request_id"], "headword": row["entry"]["headword"],
            "sense_id": row["sense_id"], "part_of_speech": row["entry"]["part_of_speech"],
            "source": row.get("lexical_evidence", {}),
            "siblings": row.get("entry_evidence", {}).get("sense_definitions", []),
            "overview": transform.child_text(entry, "entry-overview"),
            "enrichment": ET.tostring(sense, encoding="unicode").strip(),
        })
    write_jsonl(output.with_suffix(".cards.jsonl"), cards)
