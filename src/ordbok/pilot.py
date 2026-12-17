"""Run a bounded, resumable learner pilot. Only separately approved senses enter the preview."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from ordbok import providers as batch
from ordbok import enrichment as en
from ordbok.workflows import collect_pilot


def select(catalog: list[dict], original: Path, count: int) -> list[dict]:
    approved = en._approved_senses(catalog, original)
    pending = {}
    for row in catalog:
        entry = row["entry"]
        evidence = row["lexical_evidence"]
        if (row["depth"] != "full" or not evidence.get("definition")
                or entry["part_of_speech"].startswith("se ") or row["request_id"] in approved):
            continue
        rank = evidence.get("kelly_rank", "")
        score = (bool(evidence.get("cue")), "particle" in row["priorities"],
                 len(row["priorities"]), -int(rank) if rank.isdecimal() else -100000)
        word = entry["headword"]
        if word not in pending or score > pending[word][0]:
            pending[word] = score, row
    ordered = sorted(pending.values(), key=lambda item: item[0], reverse=True)
    anchors = [row for score, row in ordered if score[0] or score[1]]
    remaining = [row for score, row in ordered if not score[0] and not score[1]]
    return anchors[:count] + en.select_batch(remaining, max(0, count - len(anchors)))


def run(catalog: Path, original: Path, directory: Path, provider: str, model: str | None,
        count: int, size: int, parallel: int, smoke_only: bool) -> None:
    if not (1 <= count <= 500 and 1 <= size <= 20 and 1 <= parallel <= 4):
        raise ValueError("Expected 1-500 entries, 1-20 per batch, and 1-4 workers")
    model = batch.resolve_model(model, provider)
    directory.mkdir(parents=True, exist_ok=True)
    rows = select(en.read_jsonl(catalog), original, count)
    if len(rows) != count:
        raise ValueError(f"Only {len(rows)} eligible headwords for requested {count}")
    run_id = f"{provider}-pilot-{en.digest_json([r['request_id'] for r in rows])[:12]}"
    generation, validation = run_id + "-g", run_id + "-v"
    requests = [{**r, "run_id": generation, "task_type": "learner-content",
                 "required_output_schema": en.content_schema()} for r in rows]
    lock = directory / "run.json"
    config = {"id": run_id, "count": count, "provider": provider, "model": model,
              "source": en.digest_bytes(original.read_bytes()),
              "tiers": [batch.run_fingerprint(mode, "full", model, "low", provider)
                        for mode in ("generate", "validate")]}
    if lock.exists():
        if json.loads(lock.read_text(encoding="utf-8")) != config:
            raise ValueError("Pilot inputs changed. Choose a different pilot directory.")
    elif any(directory.glob("*.jsonl")) or (directory / "smoke.json").exists():
        raise ValueError("Pilot files without a run manifest. Choose a different pilot directory.")
    lock.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    en.write_jsonl(directory / "requests.jsonl", requests)

    def collect(mode: str, inputs: list[dict]) -> Path:
        return collect_pilot(mode, inputs, directory, provider, model, size, parallel)

    def cycle(subset: list[dict]) -> int:
        generated = collect("generate", subset)
        candidates = directory / "candidates.jsonl"
        en.import_generation(directory / "requests.jsonl", generated, candidates, generation, strict=False)
        validation_input = directory / "validation-requests.jsonl"
        en.emit_validation(candidates, validation_input, generation, validation)
        eligible = en.read_jsonl(validation_input)
        if not eligible:
            raise ValueError("No valid pilot candidates. Inspect candidates.errors.jsonl.")
        validated = collect("validate", eligible)
        delta = directory / "approved.xml"
        en.build_overlay(candidates, validated, delta, generation, validation,
                         directory / "gaps.jsonl", directory / "requests.jsonl",
                         generated.with_suffix(".metadata.json"), validated.with_suffix(".metadata.json"))
        return len(ET.parse(delta).findall("entry/sense"))

    smoke = directory / "smoke.json"
    if smoke.exists():
        result = json.loads(smoke.read_text(encoding="utf-8"))
        if (result["run"] != run_id or result["tested"] != min(10, size, count)
                or result["approved"] * 5 < result["tested"] * 4):
            raise ValueError("No valid smoke approval for this run")
    else:
        first = requests[:min(10, size)]
        accepted = cycle(first)
        if accepted * 5 < len(first) * 4:
            raise ValueError(f"Smoke batch: only {accepted}/{len(first)} approved; stopped before scaling")
        smoke.write_text(json.dumps({"approved": accepted, "tested": len(first), "run": run_id}) + "\n", encoding="utf-8")
    if not smoke_only:
        accepted = cycle(requests)
        print(f"Pilot: {accepted}/{len(requests)} approved; original overlay unchanged")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--original", type=Path, default=Path("data/overlays/enrichment-overlay.xml"))
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--provider", choices=batch.PROVIDERS, default=batch.DEFAULT_PROVIDER)
    parser.add_argument("--model")
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--size", type=int, default=10)
    parser.add_argument("--parallel", type=int, default=2)
    parser.add_argument("--smoke-only", action="store_true")
    args = parser.parse_args()
    if args.directory is None:
        args.directory = Path("build") / f"pilot-{args.provider}-v4"
    run(**vars(args))


if __name__ == "__main__":
    main()
