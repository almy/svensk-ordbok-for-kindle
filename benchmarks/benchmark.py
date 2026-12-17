r"""Measure exact EPUB lookups and collect Swedish examples for manual review.

    PYTHONPATH=src python3 -m benchmarks.benchmark --epub dist/svsv.epub --baseline build/baseline/svsv.epub \
        --cache build/corpora --output build/benchmark.json

Omit --baseline to evaluate one dictionary. Each edition in the JSON report
has its own corpus results, context candidates, duplicate rate, and visibility
proxy. Rates are fractions or null for an empty denominator. Compare the
candidate previews with expected_sense by hand. The benchmark doesn't infer
the intended sense or simulate Kindle's selection, ranking, or display.
"""

import argparse
from collections import Counter, defaultdict
import hashlib
import heapq
import json
from pathlib import Path
import re
from statistics import median
import unicodedata
from urllib.request import urlopen
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile


BASE_URL = "https://svn.spraakbanken.gu.se/sb-arkiv/pub/frekvens/"
CORPORA = {
    "ROMI": ("fiction", "stats_ROMI.txt.zip",
             "a538248e4bbfdf0fdf08a38c8db9ae56c6d8c3880a5ebd3bfa2bdff5b18b7700"),
    "ROM99": ("fiction", "stats_ROM99.txt.zip",
              "1e26e0143406a605996fbd84a3604d235e8871b7315952b1581cbe93a89e55ad"),
    "attasidor": ("news", "stats_attasidor.csv.zip",
                  "591a87afe46aa2b3ff3ff1b69c1bddc91f220e1280fa293ac90359a2f2138356"),
}
MAX_DOWNLOAD = 8 * 1024 * 1024
PREVIEW = 500
TOKEN = re.compile("[a-zåäöé]+")
CONTENT = {"VB", "NN", "JJ", "AB"}


def normalize(text):
    return unicodedata.normalize("NFC", text.lower())


def cached_archive(cache, filename, digest):
    path = cache / filename
    cached = path.exists()
    with (path.open("rb") if cached else urlopen(BASE_URL + filename, timeout=30)) as stream:
        data = stream.read(MAX_DOWNLOAD + 1)
    if len(data) > MAX_DOWNLOAD or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"{path}: unexpected size or SHA-256; verify the archive before use")
    if not cached:
        cache.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return path


def frequencies(rows, news):
    """Both exports use tabs. A literal double quote is a token in the fiction lists."""
    if news and next(rows, b"").strip().split(b"\t") != [
        b"token", b"POS", b"lemma", b"SALDO sense", b"lemgram", b"compound", b"count"
    ]:
        raise ValueError("Unexpected news frequency header")
    all_words, content = Counter(), Counter()
    for raw in rows:
        fields = raw.decode("utf-8").rstrip("\r\n").split("\t")
        if len(fields) != (7 if news else 6):
            raise ValueError(f"Unexpected frequency row: {raw[:80]!r}")
        word = normalize(fields[0])
        pos = fields[1].partition(".")[0]
        if pos == "PM" or not TOKEN.fullmatch(word):
            continue
        count = int(fields[-1] if news else fields[4])
        all_words[word] += count
        if pos in CONTENT:
            content[word] += count
    return {"all": all_words, "content": content}


def metric(hits, total):
    return {"hits": hits, "total": total, "rate": hits / total if total else None}


def coverage(counts, index):
    misses = {word: n for word, n in counts.items() if word not in index}
    total = sum(counts.values())
    top = heapq.nsmallest(20, misses, key=lambda word: (-misses[word], word))
    return {
        "unique": metric(len(counts) - len(misses), len(counts)),
        "weighted": metric(total - sum(misses.values()), total),
        "top_misses": [{"word": word, "count": misses[word]} for word in top],
    }


def examples(sections, css):
    for section in sections:
        for node in section.findall(f'.//{{*}}li[@class="{css}"]'):
            words = re.findall(r"\w+", normalize("".join(node.itertext())))
            if words:
                yield words


def sense_sections(entry, senses):
    if not senses:
        yield [entry]
        return
    details = {node.get("id"): node for node in entry.findall('{*}div[@class="sense-detail"]')}
    for number, sense in enumerate(senses, 1):
        detail = details.get(f"detail-{entry.get('id')}-{number}")
        yield [sense, detail] if detail is not None else [sense]


def second_offset(entry, senses):
    """Count text before the second numbered sense, not tags or list numbers."""
    before = []
    for child in entry:
        if child.tag.rsplit("}", 1)[-1] == "ol":
            before.extend(senses[0].itertext())
            break
        before.extend(child.itertext())
    return len(" ".join("".join(before).split()))


def context_report(cases, candidates):
    results = []
    hits = collisions = 0
    for case in cases:
        found = candidates[normalize(case["lookup"])]
        expected = [item for item in found
                    if item["headword"] == normalize(case["expected_headword"])
                    and item["pos"] == case["expected_pos"]]
        hits += bool(expected)
        collisions += len(found) > 1
        results.append({
            **case, "expected_candidate": bool(expected), "collision": len(found) > 1,
            "candidates": found,
        })
    return {
        "headword_and_pos": metric(hits, len(cases)),
        "cases_with_collisions": collisions,
        "cases": results,
    }


def dictionary_entries(path):
    with ZipFile(path) as epub:
        for member in epub.infolist():
            if not member.filename.endswith((".html", ".xhtml")):
                continue
            with epub.open(member) as stream:
                for _, entry in ET.iterparse(stream):
                    if entry.tag.rsplit("}", 1)[-1] == "entry":
                        yield entry
                        entry.clear()


def read_epub(path, cases):
    index = Counter()
    candidates = defaultdict(list)
    lookups = {normalize(case["lookup"]) for case in cases}
    offsets = []
    entries = duplicates = paired = guides = 0
    for entry in dictionary_entries(path):
        orth = entry.find("{*}orth")
        if orth is None or not orth.get("value"):
            raise ValueError(f"Missing orthographic key in entry {entry.get('id')}")
        headword = normalize(orth.get("value"))
        forms = {normalize(node.attrib["value"]) for node in orth.findall(".//{*}iform")}
        forms.add(headword)
        index.update(forms)
        entries += 1
        for word in lookups.intersection(forms):
            pos = next((p.findtext("{*}i") for p in entry.findall("{*}p")
                        if not p.get("class") and p.find("{*}i") is not None), None)
            candidates[word].append({
                "id": entry.get("id"), "headword": headword, "pos": pos,
                "preview": " ".join(" ".join(entry.itertext()).split())[:PREVIEW],
            })
        senses = entry.findall("{*}ol/{*}li")
        if len(senses) > 1:
            offsets.append(second_offset(entry, senses))
            guides += entry.find('{*}p[@class="sense-guide"]') is not None
        for sections in sense_sections(entry, senses):
            primary = next(examples(sections, "learner-example"), None)
            if primary:
                source = list(examples(sections, "example"))
                if source:
                    paired += 1
                    duplicates += primary in source
    if not entries:
        raise ValueError("No dictionary entries in EPUB")
    return index, {
        "entries": entries, "unique_keys": len(index),
        "keys_with_collisions": sum(count > 1 for count in index.values()),
        "context": context_report(cases, candidates),
        "duplicate_primary_examples": metric(duplicates, paired),
        "visibility": {
            "median_characters_before_second_sense": median(offsets) if offsets else None,
            "second_sense_after_500_characters": metric(sum(n > PREVIEW for n in offsets), len(offsets)),
            "multi_sense_entries_with_guide": metric(guides, len(offsets)),
        },
        "corpora": {},
    }


def benchmark(epub, baseline, cache):
    cases = json.loads((Path(__file__).resolve().parents[1] / "data/linguistic/context-cases.json").read_text(encoding="utf-8"))
    report = {
        "method": {
            "coverage": "Exact lowercase NFC orth/iform keys. Full [a-zåäöé]+ tokens except PM. "
                        "Content includes VB, NN, JJ, AB. Weighted counts occurrences.",
            "context": "An expected headword and POS among all candidates counts as a hit. "
                       "Review the first 500 characters manually. Sense and device behavior are untested.",
            "duplicates": "Among senses with both kinds of example, the first learner example "
                          "matches any source example in that sense after lowercasing and tokenization.",
            "visibility": "Characters before the second numbered sense, with tags removed and "
                          "whitespace collapsed. This is not a Kindle screen measurement.",
        },
        "sources": {},
    }
    indexes = {}
    for label, path in (("current", epub), ("baseline", baseline)):
        if path is not None:
            indexes[label], report[label] = read_epub(path, cases)
            report[label]["epub"] = str(path)
            with path.open("rb") as stream:
                digest = hashlib.sha256()
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            report[label]["sha256"] = digest.hexdigest()
    for name, (genre, filename, digest) in CORPORA.items():
        report["sources"][name] = {"genre": genre, "url": BASE_URL + filename, "sha256": digest}
        archive = cached_archive(cache, filename, digest)
        with ZipFile(archive) as z:
            member, = z.namelist()
            with z.open(member) as rows:
                groups = frequencies(rows, genre == "news")
        for label, index in indexes.items():
            report[label]["corpora"][name] = {
                group: coverage(counts, index) for group, counts in groups.items()
            }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--epub", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--cache", type=Path, default=Path("build/corpora"))
    parser.add_argument("--output", type=Path, default=Path("build/benchmark.json"))
    args = parser.parse_args()
    try:
        report = benchmark(args.epub, args.baseline, args.cache)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, BadZipFile, ET.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
