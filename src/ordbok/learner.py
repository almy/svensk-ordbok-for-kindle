"""Assemble a shared lexical inventory for the reader, catalog, and pilot."""

from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

from ordbok import enrichment
from ordbok import lexin4
from ordbok import resources
from ordbok import transform as t


def verb_forms(path: Path) -> dict[str, list[str]]:
    paradigms: dict[str, set[tuple[str, ...]]] = defaultdict(set)
    for _, node in ET.iterparse(path):
        if node.tag != "Lemma":
            continue
        head = node.get("Value", "")
        if node.get("Type") == "verb" and head.isalpha():
            infinitive = node.findtext("Inflection[@Form='infinitiv']", "").strip()
            if infinitive.isalpha():
                forms = [t.text(f) for f in node.findall("Inflection")
                         if f.get("Form") in {"imperfekt", "supinum", "imperativ"} and t.text(f).isalpha()]
                paradigms[infinitive].add(tuple(t.unique([head, *forms])))
        node.clear()
    return {key: list(next(iter(groups))) for key, groups in paradigms.items() if len(groups) == 1}


def idiom_forms(lemma: ET.Element, paradigms: dict[str, list[str]]) -> None:
    verb, _, tail = t.child_text(lemma, "form").partition(" ")
    if not tail or verb not in paradigms or re.search(r"\b(el|eller|någon|något|någons|några)\b|[/()]", tail):
        return
    variants = paradigms[verb]
    if verb == "lägga" and "lade" in variants:
        variants = [*variants, "la"]
    for form in t.unique(f"{word} {tail}" for word in variants if word != verb):
        ET.SubElement(lemma, "lookup").text = form


def add_notes(lemmas: list[ET.Element], path: Path) -> int:
    """Match both the legacy form (including homograph) and definition, never an ordinal alone."""
    notes = json.loads(path.read_text(encoding="utf-8"))
    targets = defaultdict(list)
    for lemma in lemmas:
        for sense in lemma.findall("lexeme"):
            targets[t.child_text(lemma, "form"), t.child_text(sense, "definition")].append(sense)
    for form, definition, cue, comparison in notes:
        matches = targets[form, definition]
        if len(matches) != 1 or matches[0].find("cue") is not None:
            raise ValueError(f"Missing or ambiguous learner note: {form}: {definition}")
        ET.SubElement(matches[0], "cue").text = cue
        ET.SubElement(matches[0], "comparison").text = comparison
    return len(notes)


def build(source: Path, sources: Path, supplements: Path, output: Path) -> None:
    build_dir = output.parent
    build_dir.mkdir(parents=True, exist_ok=True)
    fourth = sources / "swe_swe.xml"
    english = sources / "swe_eng.xml"
    old = list(ET.parse(source).iter("lemma-entry"))
    lemmas = lexin4.upgrade(old, fourth, build_dir / "migration.json")
    for lemma in lemmas:
        if not lemma.get("legacy-hash"):
            lemma.set("legacy-hash", t.lemma_source_hash(lemma))
    if ET.parse(supplements).getroot().get("lock_sha256") != enrichment.digest_bytes(resources.LOCK.read_bytes()):
        raise ValueError("Supplement sources changed. Rebuild with make supplements.")
    counts = resources.apply(lemmas, supplements)
    # Selected index and source-example aliases. A particle verb's first token is
    # only useful here when it doesn't hide another standalone entry.
    aliases = {
        ("beror på", "verb"): ("beror", "berodde", "berott"),
        ("bryr sig", "verb"): ("bryr", "brydde", "brytt"),
        ("er", "pron."): ("ert",),
        ("behöver", "verb"): ("behövs", "behövas"),
        ("tvingar", "verb"): ("tvingas", "tvingades", "tvingats"),
        ("använder", "verb"): ("användas",),
    }
    occupied = {t.lookup_form(t.child_text(x, "form")) for x in lemmas}
    for lemma in lemmas:
        name = t.lookup_form(t.child_text(lemma, "form")), t.child_text(lemma, "pos")
        for form in aliases.get(name, ()):
            if form not in occupied and form not in {t.text(x) for x in lemma.findall("lookup")}:
                ET.SubElement(lemma, "lookup").text = form
                counts["additional_forms"] += 1
    enrichment.write_jsonl(build_dir / "resource-candidates.jsonl", (
        {"headword": t.child_text(lemma, "form"), "lexin4_id": lemma.get("lexin4-id"), **ref.attrib}
        for lemma in lemmas for ref in lemma.findall("evidence")
    ))
    counts["editorial_patterns"] = add_notes(lemmas, Path("data/linguistic/learner-notes.json"))
    aligned = t.align_lexin_english_glosses(lemmas, english, build_dir / "english-alignment.json")
    for lemma in lemmas:
        glosses = aligned.get(t._gloss_key(lemma), {})
        for lexeme, gloss in zip(lemma.findall("lexeme"), glosses.get("per_sense") or []):
            if gloss:
                ET.SubElement(lexeme, "english").text = gloss
        if glosses.get("entry_level"):
            ET.SubElement(lemma, "fallback").text = glosses["entry_level"]

    # A new edition can change the parent description used to synthesize a
    # compound. Only retain approvals for an unchanged derivation and meaning.
    legacy, _ = t.lexical_groups(old)
    groups, translations = t.lexical_groups(lemmas, t.load_lexin_english_idiom_glosses(english))
    paradigms = verb_forms(fourth)
    inventory = ET.Element("inventory")
    for kind, group in groups.items():
        previous = {
            (t.child_text(x, "form"), x.findtext("lexeme/definition")): t.lemma_source_hash(x)
            for x in legacy[kind]
        } if kind != "lexin" else {}
        for item in group:
            word = t.child_text(item, "form")
            key = (word, item.findtext("lexeme/definition"))
            digest = previous.get(key) or t.lemma_source_hash(item)
            entry = t.reader_lemma(item)
            entry.set("legacy-hash", digest)
            entry.set("source-kind", kind)
            if kind == "idiom":
                idiom_forms(entry, paradigms)
                gloss = translations.get((word.casefold(), "uttryck"))
                if gloss:
                    ET.SubElement(entry.find("lexeme"), "english").text = ", ".join(gloss[0])
            inventory.append(entry)
        counts[kind] = len(group)
    ET.ElementTree(inventory).write(output, encoding="utf-8", xml_declaration=True)
    (build_dir / "evidence.json").write_text(json.dumps(dict(counts), indent=2, sort_keys=True) + "\n", encoding="utf-8")


def merge(build_dir: Path, original: Path, delta: Path | None, quality: Path | None = None,
          *, catalog_path: Path | None = None, quality_manifest: Path = Path("data/overlays/approved-sha256.json")) -> None:
    source = catalog_path or build_dir / "catalog-v4.jsonl"
    build_dir.mkdir(parents=True, exist_ok=True)
    output = build_dir / "active-overlay.xml"
    lock = build_dir / "active-overlay.sha256"
    manifest = json.loads(quality_manifest.read_text(encoding="utf-8")) if quality_manifest.exists() else {}
    pinned_legacy = (manifest.get("schema_version") == 1 and
                     manifest.get("overlays", {}).get("enrichment-overlay.xml") == enrichment.digest_bytes(original.read_bytes()))
    if quality is not None:
        if delta is not None and delta.name == "pilot-approved.xml":
            if manifest.get("overlays", {}).get(delta.name) != enrichment.digest_bytes(delta.read_bytes()):
                raise ValueError("Pilot overlay SHA256 does not match the approved manifest")
        expected = manifest.get("overlays", {}).get(quality.name)
        if (manifest.get("schema_version") != 1 or not isinstance(expected, str)
                or not re.fullmatch(r"[0-9a-f]{64}", expected)
                or enrichment.digest_bytes(quality.read_bytes()) != expected):
            raise ValueError("Quality overlay SHA256 does not match the approved manifest")
    inputs = (source, original, Path(__file__), Path(__file__).with_name("quality.py"),
              delta, quality, quality_manifest if quality_manifest.exists() else None)
    signature = enrichment.digest_json([enrichment.digest_bytes(path.read_bytes()) if path else None for path in inputs])
    if (output.exists() and lock.exists() and lock.read_text(encoding="utf-8") ==
            signature + ":" + enrichment.digest_bytes(output.read_bytes())):
        return
    catalog = enrichment.read_jsonl(source)
    records = {(r["entry"]["source_hash"], r["entry"]["source_kind"], r["sense_id"]): r for r in catalog}
    if len(records) != len(catalog):
        raise ValueError("Nonunique catalog identities")
    root = ET.parse(original).getroot()
    metadata = root.find("metadata")
    if metadata is None or root.get("schema-version") != "2":
        raise ValueError("Expected a versioned overlay with metadata")
    unmatched = []
    entries = {}
    for entry in root.findall("entry"):
        key = entry.attrib["source-hash"], entry.attrib["source-kind"]
        for sense in entry.findall("sense"):
            row = records.get((*key, sense.attrib["id"]))
            if row is None:
                unmatched.append({"headword": entry.attrib["headword"], "source_kind": key[1],
                                  "source_hash": key[0], "sense_id": sense.attrib["id"]})
                entry.remove(sense)
            elif (sense.get("kind") != "enrichment"
                  or not re.fullmatch(r"[0-9a-f]{64}", sense.get("approval-ref", ""))
                  or entry.get("headword") != row["entry"]["headword"]
                  or (not pinned_legacy and (not row.get("sense_key")
                      or sense.get("request-id") != row["request_id"] or sense.get("sense-key") != row["sense_key"]))):
                raise ValueError(f"Stale or unapproved original sense: {entry.get('headword')}")
        if not entry.findall("sense"):
            root.remove(entry)
        else:
            entries[key] = entry
    added = 0
    if delta is not None:
        new = ET.parse(delta).getroot()
        info = new.find("metadata")
        if info is None or new.get("schema-version") != "2":
            raise ValueError("Expected a versioned pilot overlay with metadata")
        for field in ("generation-run", "validation-run", "generation-providers", "validation-providers", "generation-models"):
            if info.get(field):
                metadata.set("additional-" + field, info.attrib[field])
        seen = set()
        for entry in new.findall("entry"):
            key = entry.attrib["source-hash"], entry.attrib["source-kind"]
            current = entries.get(key)
            for sense in entry.findall("sense"):
                row = records.get((*key, sense.attrib["id"]))
                if (row is None or sense.get("request-id") != row["request_id"] or sense.get("sense-key") != row["sense_key"]
                        or not re.fullmatch(r"[0-9a-f]{64}", sense.get("approval-ref", "")) or sense.get("kind") != "enrichment"
                        or row["request_id"] in seen or row["entry"]["headword"] != entry.get("headword")):
                    raise ValueError(f"Stale or unapproved pilot sense: {entry.get('headword')}")
                seen.add(row["request_id"])
                if current is not None:
                    previous = current.find(f"sense[@id='{sense.attrib['id']}']")
                    if previous is not None:
                        current.remove(previous)
                    current.append(sense)
                added += 1
            if current is None:
                root.append(entry)
                entries[key] = entry
            else:
                for tag in ("entry-overview", "word-family"):
                    if entry.find(tag) is not None and current.find(tag) is None:
                        current.insert(0, entry.find(tag))
        if added != int(info.attrib["approved-count"]):
            raise ValueError("Pilot approval count does not match the overlay")
    metadata.set("approved-count", str(len(root.findall("entry/sense"))))
    metadata.set("source", "LEXIN 2, LEXIN 4, Lexin English and Språkbanken resources; see ATTRIBUTION.md")
    enrichment.write_jsonl(build_dir / "unmatched-approvals.jsonl", unmatched)
    ET.indent(root)
    base_digest = enrichment.digest_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
    if pinned_legacy and base_digest != manifest.get("legacy_base_sha256"):
        # Preserve the exact pre-review base for the published quality edition.
        # Other development editions need explicit IDs for future review.
        for entry in root.findall("entry"):
            for sense in entry.findall("sense"):
                row = records[(entry.get("source-hash"), entry.get("source-kind"), sense.get("id"))]
                sense.set("request-id", row["request_id"])
                sense.set("sense-key", row["sense_key"])
        base_digest = enrichment.digest_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
    if quality is not None:
        # This edition is a complete replacement. Merging a delta here would
        # accidentally restore rejected senses from the historical overlay.
        replacement = ET.parse(quality).getroot()
        info = replacement.find("metadata")
        if (info is None or info.get("catalog-sha256") != enrichment.digest_bytes(source.read_bytes())
                or info.get("base-sha256") != base_digest):
            raise ValueError("Quality edition does not match the catalog and original overlays")
        active = enrichment._approved_senses(catalog, quality)
        if not active or len(active) != len(replacement.findall("entry/sense")) or len(active) != int(info.attrib["approved-count"]):
            raise ValueError("Quality overlay contains stale, duplicate, or missing approvals")
        root, metadata = replacement, info
    tmp = output.with_suffix(".tmp")
    ET.ElementTree(root).write(tmp, encoding="utf-8", xml_declaration=True)
    tmp.replace(output)
    lock.write_text(signature + ":" + enrichment.digest_bytes(output.read_bytes()), encoding="utf-8")
    print(f"Active senses: {metadata.get('approved-count')}; supplementary: {added}; retained only in original: {len(unmatched)}")


def render(inventory: Path, overlay: Path, directory: Path, *, build_dir: Path | None = None,
           sources: Path = Path("data/sources")) -> None:
    lemmas = list(ET.parse(inventory).getroot())
    news = json.loads(Path("data/linguistic/collocations.json").read_text(encoding="utf-8"))["by_lemgram"]
    ids = Counter(lemma.get("saldo_lemgram") for lemma in lemmas)
    glosses = {}
    for lemma in lemmas:
        key = lemma.get("saldo_lemgram")
        if key and ids[key] == 1:
            for item in news.get(key, []):
                ET.SubElement(lemma, "news-pair").text = item["phrase"]
        values = [t.child_text(x, "english") for x in lemma.findall("lexeme")]
        if any(values) or lemma.find("fallback") is not None:
            glosses[t._gloss_key(lemma)] = {"per_sense": values, "entry_level": t.child_text(lemma, "fallback")}
    paths = t.render_dictionary_files(
        lemmas, directory, overlay, english_glosses=glosses,
        omission_report=(build_dir or inventory.parent) / "rendering-omissions.json",
        alias_source=sources / "swe_eng.xml",
    )
    opf = directory / "svsv.opf"
    with opf.open("w", encoding="utf-8") as stream:
        t.render_opf(paths, stream)
    t.write_epub(paths, opf, directory / "svsv.epub")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "merge", "render"))
    parser.add_argument("--delta", type=Path)
    parser.add_argument("--quality", type=Path)
    parser.add_argument("--quality-manifest", type=Path, default=Path("data/overlays/approved-sha256.json"))
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--build", type=Path, default=Path("build"))
    parser.add_argument("--sources", type=Path, default=Path("data/sources"))
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    parser.add_argument("--overlay", type=Path, default=Path("data/overlays/enrichment-overlay.xml"))
    args = parser.parse_args()
    inventory = args.inventory or args.build / "inventory.xml"
    if args.mode == "prepare":
        enrichment.update_sources(Path("data/sources/source-lock.json"), args.sources, update_lock=False)
        build(args.build / "lexin_utf8.xml", args.sources, args.sources / "supplements.xml", inventory)
    elif args.mode == "merge":
        merge(args.build, args.overlay, args.delta, args.quality, catalog_path=args.catalog, quality_manifest=args.quality_manifest)
    else:
        render(inventory, args.overlay, args.dist, build_dir=args.build, sources=args.sources)


if __name__ == "__main__":
    main()
