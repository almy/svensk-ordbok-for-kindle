'Prepare generation/validation requests and import learner candidates.'

from __future__ import annotations
from pathlib import Path
from tempfile import TemporaryDirectory

from ordbok.enrichment_common import (
    CONTENT_FIELDS, ContractError, REQUEST_METADATA, REQUIRED_CHECKS, RESPONSE_FIELDS,
    SCHEMA_VERSION, digest_json, read_jsonl, write_jsonl,
)
from ordbok.contracts import content_schema, validate_content


def emit_requests(catalog: Path, output: Path, run_id: str, source_kinds: set[str] | None = None) -> None:
    result = []
    for row in read_jsonl(catalog):
        if source_kinds and row["entry"]["source_kind"] not in source_kinds:
            continue
        result.append({**row, "task_type": "learner-content", "run_id": run_id, "required_output_schema": content_schema()})
    write_jsonl(output, result)

def import_generation(requests_path: Path, responses_path: Path, output: Path, run_id: str, strict: bool = True) -> int:
    requests = {row["request_id"]: row for row in read_jsonl(requests_path)}
    accepted, errors = [], []
    for row in read_jsonl(responses_path):
        unknown = set(row) - RESPONSE_FIELDS
        request = requests.get(row.get("request_id"))
        try:
            if unknown:
                raise ContractError(f"unrecognized fields: {sorted(unknown)}")
            if request is None:
                raise ContractError("unknown request_id")
            if row.get("schema_version") != SCHEMA_VERSION or row.get("run_id") != run_id or request.get("run_id", run_id) != run_id:
                raise ContractError("schema or generation run mismatch")
            if row.get("source_hash") != request["entry"]["source_hash"]:
                raise ContractError("stale source hash")
            content = validate_content({key: row[key] for key in CONTENT_FIELDS if key in row}, request)
            candidate = {"schema_version": SCHEMA_VERSION, "request_id": row["request_id"], "generation_run_id": run_id,
                         **{key: request[key] for key in REQUEST_METADATA if key in request},
                         "entry": request["entry"], "sense_id": request["sense_id"], "depth": request.get("depth", "basic"),
                         "sense_count": request.get("sense_count", 1), "is_primary_sense": request.get("is_primary_sense", False),
                         "lexical_evidence": request.get("lexical_evidence", {}), "entry_evidence": request.get("entry_evidence", {}),
                         "accepted_inflections": request.get("accepted_inflections", []), "content": content}
            candidate["candidate_hash"] = digest_json(candidate)
            accepted.append(candidate)
        except ContractError as error:
            errors.append({"request_id": row.get("request_id"), "generation_run_id": run_id, "issue": str(error)})
    write_jsonl(output, accepted)
    write_jsonl(output.with_suffix(".errors.jsonl"), errors)
    if errors and strict:
        raise ContractError(f"rejected {len(errors)} generation responses; see {output.with_suffix('.errors.jsonl')}")
    return len(errors)

def emit_validation(candidates_path: Path, output: Path, generation_run: str, validation_run: str) -> None:
    if generation_run == validation_run:
        raise ContractError("generation and validation run IDs must differ")
    rows = []
    for candidate in read_jsonl(candidates_path):
        if candidate.get("generation_run_id") != generation_run:
            raise ContractError("generation run mismatch in candidate")
        rows.append({**candidate, "task_type": "blind-validation", "validation_run_id": validation_run,
                     "depth": candidate.get("depth", "basic"), "sense_count": candidate.get("sense_count", 1),
                     "is_primary_sense": candidate.get("is_primary_sense", False),
                     "lexical_evidence": candidate.get("lexical_evidence", {}), "entry_evidence": candidate.get("entry_evidence", {}),
                     "accepted_inflections": candidate.get("accepted_inflections", []), "checks_required": sorted(REQUIRED_CHECKS)})
    write_jsonl(output, rows)

ENTRY_LEVEL_ORDER = ("entry-overview", "pronunciation-hint", "word-family")

def _check_run_rows(rows: list[dict], path: Path, generation_run: str, validation_run: str,
                    *, generation_response: bool = False, validation: bool = False) -> None:
    for row in rows:
        if (not isinstance(row.get("request_id"), str) or not row["request_id"].strip()
                or row.get("run_id" if generation_response else "generation_run_id") != generation_run
                or (validation and row.get("validation_run_id") != validation_run)):
            raise ContractError(
                f"run identity mismatch in {path}; no responses changed. "
                "Use the generation/validation run IDs recorded in this cache, or explicitly copy "
                "verified responses to the matching run paths. Never delete paid caches to bypass this check.")

def verify_run_cache(generation_paths: list[Path], validation_paths: list[Path],
                     generation_run: str, validation_run: str) -> list[tuple[Path, list[dict], bool]]:
    if not generation_run or not validation_run or generation_run == validation_run:
        raise ContractError("distinct generation and validation run IDs are required")
    if {path.resolve() for path in generation_paths} & {path.resolve() for path in validation_paths}:
        raise ContractError("generation and validation response paths must differ")
    checked = []
    for paths, generation_response in ((generation_paths, True), (validation_paths, False)):
        for path in paths:
            if path.exists():
                rows = read_jsonl(path)
                _check_run_rows(rows, path, generation_run, validation_run,
                                generation_response=generation_response, validation=not generation_response)
                checked.append((path, rows, generation_response))
    return checked


def prune_rejected(gaps_path: Path, error_paths: list[Path], prune_paths: list[Path],
                   generation_paths: list[Path] | None = None, validation_paths: list[Path] | None = None,
                   *, generation_run: str, validation_run: str) -> int:
    """Drop only the artifacts needed to retry each explicit gap state."""
    gap_rows = read_jsonl(gaps_path) if gaps_path.exists() else []
    _check_run_rows(gap_rows, gaps_path, generation_run, validation_run, validation=True)
    regenerate = {row["request_id"] for row in gap_rows if row.get("status") in {"rejected", "generation-contract-error"}}
    revalidate = {row["request_id"] for row in gap_rows if row.get("status") == "stale-validation"}
    for path in error_paths:
        if path.exists():
            errors = read_jsonl(path)
            _check_run_rows(errors, path, generation_run, validation_run)
            regenerate.update(row["request_id"] for row in errors)
    # Preflight every input before touching any response file, including files
    # whose IDs happen not to intersect the current gaps.
    responses = verify_run_cache(prune_paths + (generation_paths or []), validation_paths or [],
                                 generation_run, validation_run)
    validation_stale = regenerate | revalidate
    for path, rows, generation in responses:
        stale = regenerate if generation else validation_stale
        if not stale or not any(row["request_id"] in stale for row in rows):
            continue
        with TemporaryDirectory(dir=path.parent) as directory:
            replacement = Path(directory) / path.name
            write_jsonl(replacement, (row for row in rows if row["request_id"] not in stale))
            replacement.replace(path)
    return len(validation_stale)
