"""Prepare, validate, and publish provider-neutral dictionary enrichments."""

from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

from ordbok.enrichment_common import (
    SCHEMA_VERSION, REQUEST_VERSION, REVIEW_SEED, SOURCE_HASH_VERSION, REGISTER_VALUES,
    CONTENT_FIELDS, FULL_DEPTH_ONLY_FIELDS, RESPONSE_FIELDS, VALIDATION_FIELDS, REQUIRED_CHECKS,
    CONTROL_RE, MARKUP_RE, SENTENCE_END_RE, CROSS_REFERENCE_RE, REQUEST_METADATA, ContractError,
    canonical, digest_bytes, digest_json, read_jsonl, write_jsonl, append_jsonl, source_hash,
    identity_for,
)
from ordbok.catalog import lexeme_motsats, _values, _lexical_evidence, _priorities, catalog_lexin
from ordbok.contracts import (
    content_schema, _validate_text, _sentence_count, _contains_accepted_form, _example_matches,
    _source_examples, _is_ranking, validate_content,
)
from ordbok.requests import (
    emit_requests, import_generation, emit_validation, ENTRY_LEVEL_ORDER, prune_rejected, verify_run_cache,
)
from ordbok.overlay import _insert_entry_level, _run_metadata_attributes, build_overlay
from ordbok.quality import (
    _pos_group, _secondary, _stratified, select_batch, _approved_senses, _review_context,
    _quality_issues, audit_release, prepare_editorial_review,
)
from ordbok.source_fetch import update_sources
from ordbok.status import _count, _matching_count, _fraction, report_status


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sources = sub.add_parser("sources"); sources.add_argument("--manifest", type=Path, default=Path("data/sources/source-lock.json")); sources.add_argument("--directory", type=Path, default=Path("data/sources")); sources.add_argument("--update-lock", action="store_true")
    prepare = sub.add_parser("prepare"); prepare.add_argument("--lexin", type=Path, required=True); prepare.add_argument("--output", type=Path, required=True)
    emit = sub.add_parser("emit-generation"); emit.add_argument("--catalog", type=Path, required=True); emit.add_argument("--output", type=Path, required=True); emit.add_argument("--run-id", required=True); emit.add_argument("--source-kind", action="append", choices=("lexin", "compound", "idiom"))
    imp = sub.add_parser("import-generation"); imp.add_argument("--requests", type=Path, required=True); imp.add_argument("--responses", type=Path, required=True); imp.add_argument("--output", type=Path, required=True); imp.add_argument("--run-id", required=True)
    val = sub.add_parser("emit-validation"); val.add_argument("--candidates", type=Path, required=True); val.add_argument("--output", type=Path, required=True); val.add_argument("--generation-run", required=True); val.add_argument("--validation-run", required=True)
    overlay = sub.add_parser("build-overlay"); overlay.add_argument("--catalog", type=Path); overlay.add_argument("--candidates", type=Path, required=True); overlay.add_argument("--validations", type=Path, required=True); overlay.add_argument("--output", type=Path, default=Path("data/overlays/enrichment-overlay.xml")); overlay.add_argument("--gap-report", type=Path, default=Path("build/gaps.jsonl")); overlay.add_argument("--generation-run", required=True); overlay.add_argument("--validation-run", required=True); overlay.add_argument("--generation-metadata", type=Path); overlay.add_argument("--validation-metadata", type=Path)
    audit = sub.add_parser("audit-release"); audit.add_argument("--catalog", type=Path, required=True); audit.add_argument("--overlay", type=Path, required=True); audit.add_argument("--editorial-review", type=Path, required=True); audit.add_argument("--report", type=Path, default=Path("build/release-audit.json"))
    review = sub.add_parser("prepare-editorial-review"); review.add_argument("--catalog", type=Path, required=True); review.add_argument("--overlay", type=Path, required=True); review.add_argument("--output", type=Path, default=Path("build/editorial-review.jsonl")); review.add_argument("--sample-size", type=int, default=200)
    review.add_argument("--seed", type=int, default=REVIEW_SEED)
    prune = sub.add_parser("prune-rejected"); prune.add_argument("--gaps", type=Path, required=True); prune.add_argument("--errors", type=Path, action="append", default=[]); prune.add_argument("--prune", type=Path, action="append", default=[]); prune.add_argument("--generation-response", type=Path, action="append", default=[]); prune.add_argument("--validation-response", type=Path, action="append", default=[])
    prune.add_argument("--generation-run", required=True); prune.add_argument("--validation-run", required=True)
    cache = sub.add_parser("verify-run-cache")
    cache.add_argument("--generation-run", required=True); cache.add_argument("--validation-run", required=True)
    cache.add_argument("--generation-response", type=Path, action="append", default=[])
    cache.add_argument("--validation-response", type=Path, action="append", default=[])
    status = sub.add_parser("status"); status.add_argument("--catalog", type=Path, default=Path("build/catalog.jsonl")); status.add_argument("--requests", type=Path); status.add_argument("--responses", type=Path); status.add_argument("--candidates", type=Path); status.add_argument("--val-requests", type=Path); status.add_argument("--val-responses", type=Path); status.add_argument("--overlay", type=Path, default=Path("data/overlays/enrichment-overlay.xml")); status.add_argument("--gaps", type=Path, default=Path("build/gaps.jsonl"))
    return parser.parse_args(argv)

def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.command == "sources": update_sources(args.manifest, args.directory, args.update_lock)
    elif args.command == "prepare":
        write_jsonl(args.output, catalog_lexin(args.lexin))
    elif args.command == "emit-generation": emit_requests(args.catalog, args.output, args.run_id, set(args.source_kind or []))
    elif args.command == "import-generation":
        rejected_count = import_generation(args.requests, args.responses, args.output, args.run_id, strict=False)
        if rejected_count:
            print(f"warning: {rejected_count} generation responses failed contracts and remain eligible for retry", file=sys.stderr)
    elif args.command == "emit-validation": emit_validation(args.candidates, args.output, args.generation_run, args.validation_run)
    elif args.command == "build-overlay": build_overlay(args.candidates, args.validations, args.output, args.generation_run, args.validation_run, args.gap_report, args.catalog, args.generation_metadata, args.validation_metadata)
    elif args.command == "verify-run-cache":
        verify_run_cache(args.generation_response, args.validation_response, args.generation_run, args.validation_run)
    elif args.command == "prune-rejected":
        pruned = prune_rejected(args.gaps, args.errors, args.prune, args.generation_response, args.validation_response,
                                generation_run=args.generation_run, validation_run=args.validation_run)
        print(f"pruned {pruned} stale responses; rerun the batch to regenerate them")
    elif args.command == "status":
        print(report_status(args.catalog, args.requests, args.responses, args.candidates, args.val_requests, args.val_responses, args.overlay, args.gaps))
    elif args.command == "audit-release":
        report = audit_release(args.catalog, args.overlay, args.editorial_review)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not report["release_ready"]:
            raise ContractError("release audit failed: " + "; ".join(report["failures"]))
    elif args.command == "prepare-editorial-review":
        prepare_editorial_review(args.catalog, args.overlay, args.output, args.sample_size, args.seed)
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ContractError as error:
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(2)
