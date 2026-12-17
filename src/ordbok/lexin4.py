"""Merge Isof's Swedish LEXIN 4 into the original lemma-entry representation."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path

from ordbok import transform


def _pos(value: str) -> str:
    # Edition 4 puts some inflection restrictions in Type instead of Gramcom.
    return re.sub(r"(?:, ingen böjning| plural| bestämd form (?:singular|plural))$", "", value)


def _plain(node: ET.Element | None) -> str:
    if node is None:
        return ""
    # These cross-references use the source edition's sense numbers.
    value = re.sub(r"\xa0\(\d+(?:,\s*\d+)*\)", "", node.text or "")
    return " ".join(value.replace("<i>", "").replace("</i>", "").replace("^2", "²").split())


def _definition(sense: ET.Element) -> str:
    value = _plain(sense.find("Definition"))
    return value if any(c.isalnum() for c in value) else ""


def _pronunciation(source: ET.Element) -> str:
    value = transform.child_text(source, "Phonetic")
    value = re.sub(r"([aeiouyåäö])\u0323", lambda m: m[1].upper(), value)
    return value.translate(str.maketrans({"²": "2", "ŋ": "@", "ʃ": "$", "ç": "c", "‿": ""}))


def _literal_forms(node: ET.Element):
    for item in [node, *node.findall("Alternate")]:
        for part in transform.text(item).replace("|", "").rstrip("!").split(","):
            for word in transform.expand_optional_group(part.strip()):
                if word and word[0].isalpha() and all(c.isalpha() or c in " -:.ʼ'" for c in word):
                    yield word


def _passives(source: ET.Element, head: str, forms: dict[str, list[str]]) -> set[str]:
    # Index also contains impossible forms (e.g. *skrivens, *blirs). Only
    # accept a passive of an active verb with a plausible object slot.
    if head.endswith("s") or head in {"är", "blir", "har", "kan", "ska", "måste", "vill", "får"}:
        return set()
    frames = source.findall("./Lexeme/Graminfo") + source.findall("./Lexeme/Cycle/Graminfo")
    if frames and not any(
        re.match(rf"(?:ngn|ngt|några)\S* {re.escape(head)} (?:\((?:in|upp|ut|fram|med)(?:/\w+)*\) )?"
                 r"\(?(?:ngn|ngt|SATS)\b(?! att\+VERB)", transform.text(frame))
        for frame in frames
    ):
        return set()
    result = {word + "s" for tag in ("imperfekt", "supinum") for word in forms[tag]}
    for word in forms["imperativ"]:
        result.add(word + ("es" if word.endswith("s") else "s"))
    if head.endswith("r"):
        result.add(head[:-1] + "s")
    return result


def _lookups(source: ET.Element, head: str, pos: str) -> list[str]:
    forms = defaultdict(list)
    for node in source.findall("Inflection"):
        forms[node.get("Form", "")].extend(_literal_forms(node))
    explicit = [word for group in forms.values() for word in group]
    for node in source.findall("Alternate"):
        explicit.extend(_literal_forms(node))

    # Never copy the whole Index. Particle verbs index their components,
    # and indexes nested under Lexeme refer to compounds and other words.
    allowed = set()
    if " " not in head:
        if pos == "subst.":
            allowed = {word + "s" for word in [head, *explicit] if not word.lower().endswith(("s", "x", "z"))}
        elif pos == "verb":
            allowed = _passives(source, head, forms)
        elif pos == "adj.":
            stems = {head, *(word[:-1] for word in explicit if word.endswith("a"))}
            allowed = {stem + suffix for stem in stems for suffix in ("a", "e", "are", "ast", "aste")}
            allowed.update(word + suffix for word in forms["superlativ"] for suffix in ("a", "e"))
            if head == "liten":
                allowed.add("små")
    for node in source.findall("Index"):
        word = node.get("Value", "")
        if not node.get("Type") and word in allowed:
            explicit.append(word)
    return transform.unique(word for word in explicit if word != head)


def _sense_id(sense: ET.Element) -> str:
    definition = sense.find("Definition")
    return (sense.get("CycleID") or sense.get("LexemeID")
            or (definition.get("ID") if definition is not None else "") or sense.get("ID", ""))


def _idioms(sense: ET.Element):
    for item in sense.findall("Idiom"):
        phrase, gloss = _plain(item), _definition(item)
        if phrase:
            yield f'{phrase} ("{gloss}")' if gloss else phrase


def _field_key(tag: str, value: str) -> str:
    if tag == "compound":
        raw, word = transform.compound_field_headword(value)
        if not transform.is_compound_headword_field(value, raw, word, ""):
            return ""
        value = word
    if tag == "definition":
        value = re.sub(r"\bel\.", "eller", value)
    return transform.example_key(value)


def _fields(sense: ET.Element):
    for tag, source_tag in (("example", "Example"), ("construction", "Graminfo"), ("compound", "Compound")):
        for node in sense.findall(source_tag):
            value = _plain(node)
            if tag == "compound":
                if " " in value:
                    continue
                value = value.replace("|", "~")
            yield tag, value
    for idiom in _idioms(sense):
        yield "idiom", idiom


def _present_forms(records) -> dict[str, str]:
    """Map unambiguous infinitives in v2 definitions to v4's present tense."""
    verbs = defaultdict(set)
    for head, pos, _, source in records:
        if pos == "verb" and " " not in head:
            for node in source.findall("Inflection[@Form='infinitiv']"):
                for infinitive in _literal_forms(node):
                    verbs[infinitive].add(head)
    return {word: next(iter(values)) for word, values in verbs.items() if len(values) == 1}


def _evidence(sense: ET.Element, present: dict[str, str]) -> set[tuple[str, str]]:
    if sense.tag == "lexeme":
        fields = [(node.tag, transform.text(node)) for node in sense]
    else:
        fields = [("definition", _definition(sense)), *_fields(sense)]
    result = set()
    for tag, value in fields:
        if tag not in {"definition", "example", "idiom", "compound"}:
            continue
        if key := _field_key(tag, value):
            result.add((tag, key))
            if tag == "definition" and present and sense.tag == "lexeme":
                # Only convert clause-initial verbs, not nouns or complements.
                converted = re.sub(r"(^|[,;]\s*)(\w+)", lambda m: m[1] + present.get(m[2], m[2]), value)
                result.add((tag, _field_key(tag, converted)))
    return result


def _matches(old: list[ET.Element], fresh: list[ET.Element], present: dict[str, str]) -> dict[ET.Element, ET.Element]:
    """Require a unique evidence link in both directions, never ordinal agreement."""
    previous = {sense: _evidence(sense, present) for sense in old}
    current = {sense: _evidence(sense, present) for sense in fresh}
    links = {sense: [target for target in old if previous[target] & evidence]
             for sense, evidence in current.items()}
    uses = Counter(target for targets in links.values() for target in targets)
    return {sense: targets[0] for sense, targets in links.items()
            if len(targets) == 1 and uses[targets[0]] == 1}


def _copy_evidence(target: ET.Element, source: ET.Element, counts: Counter) -> None:
    if key := _sense_id(source):
        target.set("lexin4-id", key)
    definition = _definition(source)
    if definition and definition != transform.child_text(target, "definition"):
        ET.SubElement(target, "lexin4-definition").text = definition
        counts["supplemental_definitions"] += 1
    seen = {(node.tag, _field_key(node.tag, transform.text(node))) for node in target}
    for tag, value in _fields(source):
        key = (tag, _field_key(tag, value))
        if key[1] and key not in seen:
            ET.SubElement(target, tag).text = value
            counts[f"added_{tag}s"] += 1
            seen.add(key)


def _append_sense(lemma: ET.Element, source: ET.Element, counts: Counter) -> None:
    target = ET.SubElement(lemma, "lexeme")
    ET.SubElement(target, "definition").text = _definition(source)
    for tag, path in (("usage", "Comment[@Type='style']"), ("comment", "Comment[@Type='general']"),
                      ("grammat_comm", "Gramcom"), ("definition_comm", "Explanation")):
        if value := _plain(source.find(path)):
            ET.SubElement(target, tag).text = value
    _copy_evidence(target, source, counts)
    counts["added_senses"] += 1


def upgrade(lemmas: list[ET.Element], path: Path, report_path: Path | None = None) -> list[ET.Element]:
    """Return an independent v2-first list. Optionally write JSON coverage and conflicts."""
    root = ET.parse(path).getroot()
    if root.tag != "Dictionary" or root.find("Article/Lemma") is None:
        raise ValueError("expected a Swedish LEXIN 4 Dictionary with Article/Lemma records")
    result = deepcopy(lemmas)
    old = defaultdict(list)
    for lemma in result:
        head, number = transform.split_headword(transform.child_text(lemma, "form"))
        old[head.casefold(), transform.child_text(lemma, "pos")].append((number, lemma))

    records = []
    for source in root.iter("Lemma"):
        head = source.get("Value", "").replace("|", "").strip()
        pos = _pos(source.get("Type", ""))
        records.append((head, pos, source.get("Variant", ""), source))
    identities = Counter((head.casefold(), pos, number) for head, pos, number, _ in records)
    groups = Counter((head.casefold(), pos) for head, pos, _, _ in records)
    present = _present_forms(records)
    counts = Counter(legacy_entries=len(lemmas), source_entries=len(records),
                     legacy_senses=sum(len(lemma.findall("lexeme")) for lemma in lemmas),
                     added_entries=0, matched_entries=0, added_senses=0, matched_senses=0,
                     skipped_undefined_entries=0, skipped_senses=0, appended_senses=0)
    conflicts = []
    for head, pos, number, source in records:
        source_id = source.get("ID") or source.get("LemmaID", "")
        key = (head.casefold(), pos)
        candidates = old.get(key, [])
        exact = [item for variant, item in candidates if variant == number]
        senses = [item for lexeme in source.findall("Lexeme") for item in [lexeme, *lexeme.findall("Cycle")]]
        defined = [item for item in senses if _definition(item)]
        counts["source_senses"] += len(senses)
        counts["source_defined_senses"] += len(defined)
        identity = {"headword": head, "pos": pos, "variant": number, "lexin4_id": source_id}

        if not head or not pos or (number and not number.isdigit()):
            conflicts.append({**identity, "reason": "invalid-identity"})
            continue
        if not defined and not any(_evidence(item, {}) for item in senses):
            counts["skipped_undefined_entries"] += 1
            continue
        changed = not exact and len(candidates) == groups[key] == 1 and not (number and candidates[0][0])
        if changed:
            exact = [candidates[0][1]]
        if identities[key + (number,)] != 1 or len(exact) > 1 or (candidates and not exact):
            conflicts.append({**identity, "reason": "ambiguous-or-changed-homograph"})
            continue
        if exact:
            lemma = exact[0]
            original = lemma.findall("lexeme")
            matches = _matches(original, senses, present if pos == "verb" else {})
            if (changed or len(candidates) > 1 or groups[key] > 1) and not matches:
                conflicts.append({**identity, "reason": "unverified-homograph"})
                continue
            lemma.set("legacy-hash", transform.lemma_source_hash(lemma))
            lemma.set("legacy-sense-count", str(len(original)))
            counts["matched_entries"] += 1
        elif defined:
            lemma = ET.Element("lemma-entry")
            ET.SubElement(lemma, "form").text = f"{head} {number}".strip()
            ET.SubElement(lemma, "pronunciation").text = _pronunciation(source)
            ET.SubElement(lemma, "pos").text = pos
            original, matches = [], {}
            result.append(lemma)
            counts["added_entries"] += 1
        else:
            counts["skipped_undefined_entries"] += 1
            continue

        if source_id:
            lemma.set("lexin4-id", source_id)
        for value in _lookups(source, head, pos):
            ET.SubElement(lemma, "lookup").text = value
            counts["lookup_forms"] += 1
        for item, target in matches.items():
            _copy_evidence(target, item, counts)
            counts["matched_senses"] += 1

        # Unmatched v4 definitions can be rewrites, not new meanings. Add
        # them only after accounting for every pre-existing sense.
        seen = {_field_key("definition", transform.child_text(item, "definition")) for item in original}
        seen.update(_field_key("definition", _definition(item)) for item in matches)
        for item in defined:
            if item in matches:
                continue
            meaning = _field_key("definition", _definition(item))
            if len(matches) != len(original) or meaning in seen:
                reason = "unresolved-sense" if len(matches) != len(original) else "duplicate-definition"
                conflicts.append({**identity, "sense_id": _sense_id(item), "reason": reason})
                counts["skipped_senses"] += 1
                continue
            _append_sense(lemma, item, counts)
            if exact:
                counts["appended_senses"] += 1
            seen.add(meaning)
    if report_path is not None:
        counts["result_entries"] = len(result)
        counts["unmatched_legacy_entries"] = len(lemmas) - counts["matched_entries"]
        counts["result_senses"] = counts["legacy_senses"] + counts["added_senses"]
        counts["new_entry_senses"] = counts["added_senses"] - counts["appended_senses"]
        counts["conflicting_entries"] = len(records) - sum(
            counts[key] for key in ("added_entries", "matched_entries", "skipped_undefined_entries")
        )
        counts["conflict_count"] = len(conflicts)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps({**counts, "conflicts": conflicts}, ensure_ascii=False,
                                         indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result
