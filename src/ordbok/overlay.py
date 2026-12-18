'Construct approved XML overlays and gap reports.'

from __future__ import annotations
import collections
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from ordbok import transform

from ordbok.enrichment_common import (
    ContractError, REQUEST_METADATA, REQUIRED_CHECKS, SCHEMA_VERSION, VALIDATION_FIELDS,
    digest_json, read_jsonl, write_jsonl,
)
from ordbok.requests import ENTRY_LEVEL_ORDER


def _insert_entry_level(entry: ET.Element, tag: str, element: ET.Element) -> None:
    """Entry-level elements (from whichever sense's candidate carries them) must
    always precede the <sense> children, in a fixed order, regardless of the
    order candidates are processed in."""
    existing_tags = {child.tag for child in entry}
    position = sum(1 for name in ENTRY_LEVEL_ORDER[:ENTRY_LEVEL_ORDER.index(tag)] if name in existing_tags)
    entry.insert(position, element)

def _run_metadata_attributes(prefix: str, path: Path | None) -> dict[str, str]:
    if path is None or not path.exists():
        return {}
    metadata = json.loads(path.read_text(encoding="utf-8"))
    tiers = metadata.get("tiers", {})
    values = lambda name: sorted({str(tier.get(name, "")) for tier in tiers.values() if tier.get(name)})
    return {
        f"{prefix}-providers": ",".join(values("provider")),
        f"{prefix}-models": ",".join(values("model")),
        f"{prefix}-prompt-sha256": ",".join(values("prompt_sha256")),
        f"{prefix}-reasoning": ",".join(values("reasoning_effort")),
        f"{prefix}-tool-version": str(metadata.get("tool_version", "")),
    }

def build_overlay(candidates_path: Path, validations_path: Path, output: Path, generation_run: str, validation_run: str, gap_report: Path | None = None, catalog_path: Path | None = None, generation_metadata_path: Path | None = None, validation_metadata_path: Path | None = None) -> None:
    if generation_run == validation_run:
        raise ContractError("generation and validation run IDs must differ")
    candidates = {}
    for row in read_jsonl(candidates_path):
        if row.get("generation_run_id") != generation_run or row.get("candidate_hash") != digest_json(
                {field: value for field, value in row.items() if field != "candidate_hash"}):
            raise ContractError("candidate hash or generation run mismatch")
        candidates[row["candidate_hash"]] = row
    candidates_by_request = {row["request_id"]: row for row in candidates.values()}
    approved: list[dict[str, Any]] = []
    validation_status: dict[str, str] = {}
    for validation in read_jsonl(validations_path):
        unknown = set(validation) - VALIDATION_FIELDS
        if unknown:
            raise ContractError(f"validation contains unrecognized fields: {sorted(unknown)}")
        if validation.get("schema_version") != SCHEMA_VERSION:
            raise ContractError("validation schema mismatch")
        if validation.get("generation_run_id") != generation_run or validation.get("validation_run_id") != validation_run:
            raise ContractError("validation run mismatch")
        candidate = candidates.get(validation.get("candidate_hash"))
        if candidate is not None and candidate.get("request_id") != validation.get("request_id"):
            # The model echoed a candidate_hash that belongs to a different
            # request_id (a sibling-item mixup within the same batch) - treat
            # as no match rather than trusting the hash at face value, or two
            # different senses could collide on the same identity below.
            candidate = None
        checks = validation.get("checks")
        okay = validation.get("decision") == "approve" and isinstance(checks, dict) and set(checks) == REQUIRED_CHECKS and all(value is True for value in checks.values()) and validation.get("issue_codes") == []
        request_id = str(validation.get("request_id", ""))
        if candidate and okay:
            approved.append(candidate)
            validation_status[request_id] = "approved"
        else:
            validation_status[request_id] = "rejected" if candidate else "stale-validation"
    # Keep the lowest numbered approved overview and example, even when
    # concurrent workers deliver the validation batches out of order.
    def sense_order(item: dict[str, Any]) -> tuple[str, int, str]:
        suffix = item["sense_id"].rsplit("-", 1)[-1]
        return (item["entry"]["source_hash"], int(suffix) if suffix.isdecimal() else sys.maxsize, item["sense_id"])

    approved.sort(key=sense_order)
    examples: dict[str, set[str]] = collections.defaultdict(set)
    unique_approved = []
    for candidate in approved:
        seen = examples[candidate["entry"]["source_hash"]]
        keys = {transform.example_key(candidate["content"][field]) for field in ("example", "example_contrast")
                if candidate["content"].get(field)}
        if keys.intersection(seen):
            validation_status[candidate["request_id"]] = "rejected"
            continue
        seen.update(keys)
        unique_approved.append(candidate)
    approved = unique_approved
    root = ET.Element("enrichment-overlay", {"schema-version": str(SCHEMA_VERSION)})
    metadata_attributes = {
        "generation-run": generation_run, "validation-run": validation_run, "approved-count": str(len(approved)),
        "adaptation": transform.ADAPTER, "license": transform.DATA_LICENSE,
        "source": "Språkbanken, Göteborgs universitet: Svenska ord, LEXIN https://doi.org/10.23695/zkzz-bm37",
        "changes": "AI-generated learner notes and examples; see ATTRIBUTION.md",
    }
    metadata_attributes.update(_run_metadata_attributes("generation", generation_metadata_path))
    metadata_attributes.update(_run_metadata_attributes("validation", validation_metadata_path))
    ET.SubElement(root, "metadata", metadata_attributes)
    identities: set[tuple[str, str]] = set()
    overlay_entries: dict[tuple[str, str, str, str, str], ET.Element] = {}
    for candidate in approved:
        key = (candidate["entry"]["source_hash"], candidate["sense_id"])
        if key in identities:
            raise ContractError(f"duplicate generated identity: {key}")
        identities.add(key)
        entry_identity = tuple(str(candidate["entry"].get(name, "")) for name in ("headword", "homograph", "part_of_speech", "source_kind", "source_hash"))
        entry = overlay_entries.get(entry_identity)
        if entry is None:
            entry = ET.SubElement(root, "entry", {**{name.replace("_", "-"): str(value) for name, value in candidate["entry"].items()}, "request-id": candidate["request_id"]})
            overlay_entries[entry_identity] = entry
        content = candidate["content"]
        if content.get("entry_overview") and entry.find("entry-overview") is None:
            overview = ET.Element("entry-overview")
            overview.text = content["entry_overview"]
            _insert_entry_level(entry, "entry-overview", overview)
        if content.get("word_family"):
            family = ET.Element("word-family")
            for member in content["word_family"]:
                ET.SubElement(family, "related", {"word": member["word"]}).text = member["note"]
            _insert_entry_level(entry, "word-family", family)
        sense = ET.SubElement(entry, "sense", {"id": candidate["sense_id"], "kind": "enrichment", "approval-ref": candidate["candidate_hash"]})
        if "sense_key" in candidate:
            sense.set("sense-key", candidate["sense_key"])
            sense.set("request-id", candidate["request_id"])
        for field in ("expanded_definition", "example"):
            ET.SubElement(sense, field.replace("_", "-")).text = content[field]
        for field in ("example_contrast", "usage_note"):
            if content.get(field):
                ET.SubElement(sense, field.replace("_", "-")).text = content[field]
        for nuance in content.get("nuances", []):
            ET.SubElement(sense, "nuance", {"word": nuance["word"]}).text = nuance["difference"]
        for field, item_tag in (("contrasts", "contrast"), ("collocations", "collocation")):
            for value in content.get(field, []):
                ET.SubElement(sense, item_tag).text = value
        if content.get("register"):
            ET.SubElement(sense, "register").text = content["register"]
    ET.indent(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(output, encoding="utf-8", xml_declaration=True)
    if gap_report:
        approved_ids = {item["request_id"] for item in approved}
        attempted = read_jsonl(catalog_path) if catalog_path else list(candidates.values())
        errors_path = candidates_path.with_suffix(".errors.jsonl")
        errors = read_jsonl(errors_path) if errors_path.exists() else []
        if any(item.get("generation_run_id") != generation_run for item in errors):
            raise ContractError("generation run mismatch in errors report")
        generation_error_ids = {item.get("request_id") for item in errors}
        gaps = []
        for item in attempted:
            request_id = item.get("request_id")
            if request_id in approved_ids:
                continue
            if request_id in generation_error_ids:
                status = "generation-contract-error"
            elif request_id not in candidates_by_request:
                status = "missing-generation-response"
            else:
                status = validation_status.get(str(request_id), "validation-pending")
            gaps.append({"request_id": request_id, "generation_run_id": generation_run, "validation_run_id": validation_run,
                         "status": status, "entry": item.get("entry"), "sense_id": item.get("sense_id"),
                         **{key: item[key] for key in REQUEST_METADATA if key in item}})
        write_jsonl(gap_report, gaps)
