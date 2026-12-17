"""Run resumable enrichment batches through Claude Code (or Copilot/Codex)."""

from __future__ import annotations
import argparse
from pathlib import Path
from ordbok.providers import (
    RETRY_DELAYS, MAX_OUTER_ROUNDS, BATCH_TOOL_VERSION, filter_depth, filter_source_kind,
    project_row, prompt_for, batch_schema, run_fingerprint, ensure_run_metadata, check_response,
    copilot_result, run_batch, PROVIDERS, DEFAULT_PROVIDER,
)
from ordbok.workflows import run_all


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("generate", "validate"))
    parser.add_argument("--provider", choices=PROVIDERS, default=DEFAULT_PROVIDER)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chunk-size", type=int, default=20)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--depth", choices=("full", "basic"))
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--model")
    parser.add_argument("--reasoning-effort", choices=("low", "medium", "high"), default="low")
    parser.add_argument("--source-kind", action="append", choices=("lexin", "compound", "idiom"), dest="source_kinds")
    args = parser.parse_args()
    run_all(args.mode, args.input, args.output, args.chunk_size, args.limit, args.depth, args.parallel, args.model, args.reasoning_effort, args.source_kinds, args.provider)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
