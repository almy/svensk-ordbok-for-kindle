"""Build a self-contained preview from public inputs, never from the working build tree."""

from __future__ import annotations

import json
import argparse
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

from ordbok import enrichment


PROJECT_FILES = (
    ".gitignore", ".gitattributes", "README.md", "LICENSE", "LICENSE-DATA", "ATTRIBUTION.md",
    "ENRICHMENT-ROADMAP.md",
    "Makefile", "src/ordbok/__init__.py", "src/ordbok/transform.py",
    "src/ordbok/transform_common.py", "src/ordbok/lexical.py", "src/ordbok/pronunciation.py",
    "src/ordbok/alignment.py", "src/ordbok/rendering.py", "src/ordbok/expressions.py", "src/ordbok/enrichment.py",
    "src/ordbok/enrichment_common.py", "src/ordbok/catalog.py", "src/ordbok/contracts.py",
    "src/ordbok/requests.py", "src/ordbok/overlay.py", "src/ordbok/quality.py",
    "src/ordbok/source_fetch.py", "src/ordbok/status.py", "src/ordbok/codex_batch.py",
    "src/ordbok/providers.py", "src/ordbok/workflows.py",
    "src/ordbok/learner.py", "src/ordbok/pilot.py", "src/ordbok/linguistic.py",
    "src/ordbok/lexin4.py", "src/ordbok/resources.py", "src/ordbok/collocations.py",
    "src/ordbok/expression_frequency.py",
    "src/ordbok/context.py", "scripts/__init__.py", "scripts/package_preview.py",
    "benchmarks/__init__.py", "benchmarks/benchmark.py", "tests/__init__.py",
    "tests/test_benchmark.py", "tests/test_lexin4.py", "tests/test_resources.py",
    "tests/test_learner.py", "tests/test_transform.py", "tests/test_enrichment.py",
    "tests/test_workflows.py",
    "data/sources/source-lock.json", "data/sources/resources-lock.json",
    "data/overlays/enrichment-overlay.xml", "data/linguistic/collocations.json",
    "data/linguistic/expression-frequency.json",
    "data/overlays/approved-sha256.json",
    "data/linguistic/learner-notes.json", "data/linguistic/context-cases.json",
    "schemas/codex-generation-batch.schema.json", "schemas/codex-validation-batch.schema.json",
    "schemas/enrichment-contracts.schema.json",
)
DATASETS = ("data/sources/LEXIN.zip", "data/sources/swe_eng.xml",
            "data/sources/swe_swe.xml", "data/sources/supplements.xml")
OUTPUTS = (
    "book/svsv.epub", "public-data/english-alignment.json", "public-data/catalog.jsonl",
    "public-data/coverage.json", "public-data/gaps.jsonl",
)
DEFAULT_OVERLAYS = ("data/overlays/pilot-approved.xml", "data/overlays/quality-overlay.xml")


def public_reports(root: Path) -> None:
    public = root / "public-data"
    public.mkdir()
    shutil.copyfile(root / "build/english-alignment.json", public / "english-alignment.json")
    catalog = enrichment.read_jsonl(root / "build/catalog-v4.jsonl")
    overlay = enrichment._approved_senses(catalog, root / "build/active-overlay.xml")
    totals: Counter[str] = Counter()
    matches: Counter[str] = Counter()
    gaps = []
    for row in catalog:
        entry = row["entry"]
        kind = entry["source_kind"]
        totals[kind] += 1
        key = row["request_id"]
        if key in overlay:
            matches[kind] += 1
        else:
            gaps.append({"request_id": row["request_id"], "source_kind": kind, "sense_id": row["sense_id"]})
    if len(overlay) != len(ET.parse(root / "build/active-overlay.xml").findall("entry/sense")):
        raise ValueError("Overlay senses do not match the packaged sources")
    enrichment.write_jsonl(public / "catalog.jsonl", catalog)
    enrichment.write_jsonl(public / "gaps.jsonl", gaps)
    counts = {kind: {"total": total, "automatically_approved": matches[kind]} for kind, total in totals.items()}
    (public / "coverage.json").write_text(json.dumps(counts, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_archive(root: Path, output: Path, extra: tuple[str, ...] = DEFAULT_OVERLAYS) -> None:
    with zipfile.ZipFile(output, "w") as archive:
        hashes = []
        for name in (*PROJECT_FILES, *DATASETS, *OUTPUTS, *extra):
            data = (root / name).read_bytes()
            hashes.append(f"{enrichment.digest_bytes(data)}  {name}\n")
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr(zipfile.ZipInfo("SHA256SUMS"), "".join(hashes))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development-no-overlays", action="store_true",
                        help="Explicit development-only opt-out from the default pilot and quality editions")
    args = parser.parse_args()
    destination = Path("releases/kindle-svensk-ordbok-preview.zip")
    destination.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        root = Path(directory)
        extra = () if args.development_no_overlays else DEFAULT_OVERLAYS
        for name in (*PROJECT_FILES, *DATASETS, *extra):
            source = Path(name)
            if source.resolve() != Path.cwd() / name or not source.is_file():
                raise ValueError(f"Expected a regular project file: {name}")
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, root / name)
        enrichment.update_sources(root / "data/sources/source-lock.json", root / "data/sources", update_lock=False)
        subprocess.run(
            ["make", "all", f"PYTHON={sys.executable}", "SOURCE_DIR=data/sources", "BUILD_DIR=build", "DIST_DIR=book",
             "DELTA=" + ("data/overlays/pilot-approved.xml" if "data/overlays/pilot-approved.xml" in extra else ""),
             "QUALITY=" + ("data/overlays/quality-overlay.xml" if "data/overlays/quality-overlay.xml" in extra else "")],
            cwd=root, check=True,
        )
        public_reports(root)
        archive = root / destination.name
        write_archive(root, archive, extra)
        archive.replace(destination)
    print(f"Preview only (not a release audit): {destination}")


if __name__ == "__main__":
    main()
