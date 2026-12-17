"""Resumable orchestration for full-catalog and pilot provider batches."""

from __future__ import annotations
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from ordbok import enrichment
from ordbok import providers
from ordbok.providers import (
    MAX_OUTER_ROUNDS, filter_depth, filter_source_kind, batch_schema, ensure_run_metadata,
    run_batch, DEFAULT_PROVIDER,
)


def pending_chunks(rows: list[dict], done: set[str], size: int) -> list[list[dict]]:
    remaining = [row for row in rows if row["request_id"] not in done]
    return [remaining[offset:offset + size] for offset in range(0, len(remaining), size)]


def collect_pilot(mode: str, rows: list[dict], directory: Path, provider: str,
                  model: str | None, size: int, parallel: int) -> Path:
    output = directory / f"{mode}.jsonl"
    providers.ensure_run_metadata(output, mode, "full", model, "low", provider)
    done = {row["request_id"] for row in enrichment.read_jsonl(output)} if output.exists() else set()
    chunks = pending_chunks(rows, done, size)

    def call(chunk):
        return providers.run_batch(mode, chunk, providers.batch_schema(mode), model, "low",
                                   provider=provider, retries=False)

    with ThreadPoolExecutor(max_workers=parallel) as pool:
        for offset in range(0, len(chunks), parallel):
            for responses in pool.map(call, chunks[offset:offset + parallel]):
                enrichment.append_jsonl(output, responses)
                done.update(row["request_id"] for row in responses)
                print(f"{provider} {mode}: {len(done)}/{len(rows)}", flush=True)
    return output


def run_all(mode: str, input_path: Path, output_path: Path, chunk_size: int, limit: int | None, depth: str | None,
            parallel: int, model: str | None, reasoning_effort: str, source_kinds: list[str] | None = None,
            provider: str = DEFAULT_PROVIDER) -> None:
    """Drives one depth tier to completion. A chunk that exhausts run_batch's
    retries no longer kills sibling chunks or the whole process - it's logged
    and picked up again in the next outer round, up to MAX_OUTER_ROUNDS, so a
    single flaky chunk can't force a manual restart of everything else."""
    schema = batch_schema(mode)
    label = f"{mode} [{depth or 'all'}]"
    rows = filter_source_kind(filter_depth(enrichment.read_jsonl(input_path), depth), source_kinds)
    if limit is not None:
        rows = enrichment.select_batch(rows, limit)
    row_ids = {row["request_id"] for row in rows}
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ensure_run_metadata(output_path, mode, depth, model, reasoning_effort, provider)

    for outer_round in range(1, MAX_OUTER_ROUNDS + 1):
        existing = enrichment.read_jsonl(output_path) if output_path.exists() else []
        done = {row["request_id"] for row in existing}
        chunks = pending_chunks(rows, done, chunk_size)
        if not chunks:
            return
        lock = threading.Lock()
        any_chunk_failed = False

        def process(batch: list[dict[str, Any]]) -> None:
            nonlocal any_chunk_failed
            try:
                responses = run_batch(mode, batch, schema, model, reasoning_effort, label, provider)
            except SystemExit as error:
                if provider == "copilot":
                    raise
                print(f"{label}: {error}; deferring this chunk to the next round")
                any_chunk_failed = True
                return
            with lock:
                existing.extend(responses)
                enrichment.append_jsonl(output_path, responses)
                done_for_depth = len(row_ids & {row.get("request_id") for row in existing})
                pct = done_for_depth / len(row_ids) * 100 if row_ids else 100
                print(f"{label}: {done_for_depth:,}/{len(row_ids):,} saved ({pct:.0f}%)")

        if parallel > 1:
            with ThreadPoolExecutor(max_workers=parallel) as executor:
                for future in [executor.submit(process, batch) for batch in chunks]:
                    future.result()
        else:
            for batch in chunks:
                process(batch)

        if not any_chunk_failed:
            return
        print(f"{label}: round {outer_round}/{MAX_OUTER_ROUNDS} had failed chunks; retrying remaining work")

    raise SystemExit(f"{label}: still incomplete after {MAX_OUTER_ROUNDS} rounds; see output above for repeated failures")
