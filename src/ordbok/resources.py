"""Build and apply compact, offline Språkbanken evidence for LEXIN.

Run `PYTHONPATH=src python3 -m ordbok.resources --output build/supplements.xml` after fetching
data/sources/swe_swe.xml. Ship the derived file and resources-lock.json, not the
LMF downloads. Call apply(lemmas, path) after the LEXIN 4 upgrade and before
building synthetic entries. The function returns counters and updates lemmas:

* lookup: an additional, unambiguous SALDO WordForm, never a compound stem.
* saldo_lemgram and optional saldo_gender (en/ett): morphological evidence.
* kelly_rank and kelly_cefr: learner-list priority, not sense frequency.
* evidence: candidate frame or construction IDs for editorial review only.
  Never display them as definitions, examples, or claims about a LEXIN sense.

The standalone review rows in supplements.xml have no safe join. apply skips
them. SALDO lemgram numbers and SALDO sense numbers are distinct identifiers.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

from ordbok import transform


LOCK = Path(__file__).resolve().parents[2] / "data/sources/resources-lock.json"
CACHE = Path("data/sources/extra")
LEXIN4 = Path("data/sources/swe_swe.xml")
POS = {"subst.": "nn", "verb": "vb", "adj.": "av", "adv.": "ab",
       "prep.": "pp", "konj.": "kn", "interj.": "in"}
CEFR = dict(zip("123456", ("A1", "A2", "B1", "B2", "C1", "C2")))
GENDER = {"u": "en", "n": "ett"}
ATTRIBUTES = ("saldo_lemgram", "saldo_gender", "kelly_rank", "kelly_cefr")


def verify(path: Path, expected: str) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f"{path}: SHA-256 differs from {LOCK.name}; check the source version")


def fetch(item: dict[str, str], cache: Path | None = None) -> Path:
    if cache is None:
        cache = CACHE
    path = cache / item["filename"]
    if path.exists():
        verify(path, item["sha256"])
    else:
        cache.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        try:
            with urllib.request.urlopen(item["download_url"], timeout=120) as source:
                with partial.open("wb") as target:
                    shutil.copyfileobj(source, target)
            verify(partial, item["sha256"])
            partial.replace(path)
        finally:
            partial.unlink(missing_ok=True)
    return path


def entries(path: Path):
    # SALDO has nearly two million WordForms. Discard each parsed entry.
    for _, node in ET.iterparse(path):
        if node.tag == "LexicalEntry":
            yield node
            node.clear()


def features(node: ET.Element) -> dict[str, str]:
    return {f.attrib["att"]: f.attrib["val"] for f in node.findall("feat")}


def review_index(paths: dict[str, Path]) -> dict[str, list[dict[str, str]]]:
    links = defaultdict(list)
    for source, field in (("swefn", "LU"), ("konstruktikon", "cee")):
        for entry in entries(paths[source]):
            for sense in entry.findall("Sense"):
                ref = {"source": source, "ref": sense.attrib["id"], "status": "candidate"}
                if source == "konstruktikon":
                    structure = features(sense).get("structure")
                    if structure:
                        ref["structure"] = structure
                # Only explicit lexical anchors. Ignore suggestions and examples.
                for anchor in sense.findall(f"feat[@att='{field}']"):
                    key = anchor.attrib["val"]
                    if ".." in key and ref not in links[key]:
                        links[key].append(ref)
    return links


def kelly_index(path: Path):
    by_key = defaultdict(list)
    for entry in entries(path):
        info = features(entry.find("Lemma/FormRepresentation"))
        key = info["writtenForm"], info["partOfSpeech"]
        senses = {f.attrib["val"] for f in entry.findall("Sense/feat[@att='saldoSense']")}
        by_key[key].append((info, senses))
    return by_key


def lexin_index(path: Path):
    by_key = defaultdict(list)
    occupied = set()
    for lemma in ET.parse(path).iter("Lemma"):
        word = lemma.attrib["Value"].replace("|", "").strip()
        occupied.add(word.casefold())
        occupied.update(f.attrib["Value"].casefold() for f in lemma.findall("Index"))
        pos = POS.get(lemma.get("Type"))
        if not pos or not word.isalpha() or not word.islower():
            continue
        slots = {f.get("Form"): f.text.replace("|", "") for f in lemma.findall("Inflection")
                 if f.text and f.text.replace("|", "").isalpha()}
        # LEXIN lists verbs under the present; SALDO and Kelly use the infinitive.
        base = slots.get("infinitiv") if pos == "vb" else word
        if base:
            by_key[base, pos].append((lemma.attrib["ID"], word, lemma.get("Variant", ""), slots))
    return by_key, occupied


def matched_forms(pos: str, word: str, slots: dict, forms: dict[str, set[str]]):
    """Return a non-headword witness and allowed surface forms, or no match."""
    if pos == "nn":
        required = {"sg indef nom": word, "sg def nom": slots.get("best.f.sing."),
                    "pl indef nom": slots.get("obest.f.pl."), "pl def nom": slots.get("best.f.pl.")}
        allowed = {tag for tag, value in required.items() if value}
        # Don't override LEXIN's missing plural with a generated SALDO plural.
        allowed |= {tag.replace(" nom", " gen") for tag in allowed}
    elif pos == "av":
        required = {"pos indef sg u nom": word, "pos indef sg n nom": slots.get("tform"),
                    "pos indef pl nom": slots.get("aform")}
        # A positive form doesn't establish that a comparative is appropriate.
        allowed = {tag for tag in forms if tag.startswith("pos ") and tag.endswith(" nom")}
    elif pos == "vb":
        voice = "s-form" if slots["infinitiv"].endswith("s") else "aktiv"
        required = {f"pres ind {voice}": word, f"inf {voice}": slots["infinitiv"],
                    f"pret ind {voice}": slots.get("imperfekt"), f"sup {voice}": slots.get("supinum")}
        # A productive s-form doesn't prove a passive reading. Respect the
        # upgrade's valency checks rather than adding new passive forms.
        allowed = {*required, "pres_part nom"}
        if slots.get("imperativ"):
            allowed.add("imper")
        if slots.get("perf.part.") in forms.get("pret_part indef sg u nom", ()):
            allowed.update(tag for tag in forms if tag.startswith("pret_part ") and tag.endswith(" nom"))
    else:
        return ("", set()) if word in forms.get("invar", ()) else None

    if any(value and value not in forms.get(tag, ()) for tag, value in required.items()):
        return None
    witness = next((value for value in required.values() if value and value != word), None)
    if not witness:
        return None
    # Skip competing variants within one slot, including archaic verb forms.
    return witness, {value for tag in allowed if len(forms.get(tag, ())) == 1 for value in forms[tag]
                     if value.isalpha() and value.islower()}


def add_priority(row: ET.Element, key: tuple[str, str], kelly, links) -> None:
    if len(kelly) != 1:
        return
    info, senses = kelly[0]
    if info.get("gram") in ("en", "ett") and info["gram"] != row.get("saldo_gender"):
        return
    row.set("kelly_rank", info["kellyID"])
    row.set("kelly_cefr", CEFR[info["cefr"]])
    for sense in sorted(senses):
        if sense.rpartition("..")[0] == key[0]:
            for ref in links.get(sense, ()):
                ET.SubElement(row, "evidence", ref, saldo_sense=sense)


def build(lexin: Path, paths: dict[str, Path]) -> ET.Element:
    targets, occupied = lexin_index(lexin)
    kelly = kelly_index(paths["kelly"])
    links = review_index(paths)
    candidates = defaultdict(list)
    for entry in entries(paths["saldom"]):
        info = features(entry.find("Lemma/FormRepresentation"))
        occupied.add(info["writtenForm"].casefold())
        key = info["writtenForm"], info["partOfSpeech"]
        if key not in targets:
            continue
        forms = defaultdict(set)
        for form in entry.findall("WordForm"):
            fields = features(form)
            forms[fields["msd"]].add(fields["writtenForm"])
        candidates[key].append((info, forms))

    root = ET.Element("supplements", schema="1")
    extras = defaultdict(list)
    for key, paradigms in sorted(candidates.items()):
        # A shared headword/POS alone cannot disambiguate same-POS homographs.
        if len(targets[key]) != 1 or len(paradigms) != 1:
            ET.SubElement(root, "review", base=key[0], pos=key[1], reason="ambiguous",
                          ids=" ".join(item[0] for item in targets[key]),
                          lemgrams=" ".join(info["lemgram"] for info, _ in paradigms))
            continue
        ident, word, number, slots = targets[key][0]
        info, forms = paradigms[0]
        match = matched_forms(key[1], word, slots, forms)
        if match is None:
            ET.SubElement(root, "review", id=ident, lemgram=info["lemgram"], reason="inflection")
            continue
        witness, values = match
        row = ET.SubElement(root, "entry", id=ident, word=word, pos=key[1], saldo_lemgram=info["lemgram"])
        if number:
            row.set("variant", number)
        if witness:
            row.set("witness", witness)
        if key[1] == "nn" and info.get("inherent") in GENDER:
            row.set("saldo_gender", GENDER[info["inherent"]])
        add_priority(row, key, kelly.get(key, ()), links)
        for value in values:
            if value.casefold() not in occupied:
                extras[value].append(row)
    for value, rows in sorted(extras.items()):
        if len(rows) == 1:
            ET.SubElement(rows[0], "lookup").text = value
    return root


def apply(lemmas: list[ET.Element], path: Path) -> Counter:
    """Apply supplements once per unique upgraded lemma; return coverage counts."""
    root = ET.parse(path).getroot()
    if root.tag != "supplements" or root.get("schema") != "1":
        raise ValueError(f"{path}: unsupported supplement format")
    rows = {row.attrib["id"]: row for row in root.findall("entry")}
    counts = Counter(review=len(root.findall("review")))
    ids = Counter(lemma.get("lexin4-id") for lemma in lemmas)
    occupied = set()
    for lemma in lemmas:
        raw = transform.child_text(lemma, "form")
        occupied.update(x.casefold() for x in transform.headword_variants(raw))
        occupied.update(transform.text(x).casefold() for x in lemma.findall("lookup"))
        occupied.update(x.casefold() for x in transform.inflection_forms(
            transform.child_text(lemma, "inflection"), raw, transform.child_text(lemma, "pos")))

    for lemma in lemmas:
        ident = lemma.get("lexin4-id")
        row = rows.get(ident)
        if row is None:
            continue
        word, number = transform.split_headword(transform.child_text(lemma, "form"))
        pos = POS.get(transform.child_text(lemma, "pos"))
        witness = row.get("witness")
        if (ids[ident] != 1 or word != row.get("word") or pos != row.get("pos")
                or number != row.get("variant", "")
                or (witness and not any(transform.text(x) == witness for x in lemma.findall("lookup")))):
            counts["rejected"] += 1
            continue
        for name in ATTRIBUTES:
            if name in row.attrib:
                lemma.set(name, row.attrib[name])
                counts[name] += 1
        for lookup in row.findall("lookup"):
            value = transform.text(lookup)
            if value.casefold() not in occupied:
                ET.SubElement(lemma, "lookup").text = value
                occupied.add(value.casefold())
                counts["lookup"] += 1
        known = [ref.attrib for ref in lemma.findall("evidence")]
        for ref in row.findall("evidence"):
            if ref.attrib not in known:
                ET.SubElement(lemma, "evidence", ref.attrib)
                counts[ref.attrib["source"]] += 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--sources", type=Path, default=LEXIN4.parent)
    args = parser.parse_args()
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    source = args.sources / LEXIN4.name
    verify(source, lock["lexin4_sha256"])
    paths = {name: fetch(item, args.sources / "extra") for name, item in lock["sources"].items()}
    root = build(source, paths)
    root.set("lock_sha256", hashlib.sha256(LOCK.read_bytes()).hexdigest())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(args.output, encoding="utf-8", xml_declaration=True)
    counts = Counter(ref.get("source") for ref in root.iter("evidence"))
    counts.update({tag: len(root.findall(f"entry[@{tag}]")) for tag in ATTRIBUTES})
    counts.update(lookup=len(root.findall("entry/lookup")), review=len(root.findall("review")))
    print(json.dumps(counts, sort_keys=True))


if __name__ == "__main__":
    main()
