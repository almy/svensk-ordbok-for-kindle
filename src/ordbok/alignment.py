'Conservative alignment of Swedish senses and English glosses.'

from __future__ import annotations
import json
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from ordbok.lexical import child_text, example_key, split_headword, strip_lexin_markup, text, unique


def load_lexin_english_glosses(path: Path | None) -> dict[tuple[str, str], list[list[str]]]:
    """Loads the Lexin English edition (schema: LexinSchema.xsd, one <Word
    Value=... Type=... VariantID=...> per sense), returning per-(headword,
    pos) lists of gloss lists - one inner list per Word/Variant (its
    Translation plus any Synonym values), ordered by VariantID. Callers
    compare len(result[key]) against their own sense count: equal lengths
    mean the variants line up 1:1 with our own lexeme ordering (per-sense
    glossing is safe); otherwise fall back to a flattened, deduped,
    entry-level gloss instead of guessing at an alignment."""
    if path is None or not path.exists():
        return {}
    root = ET.parse(path).getroot()
    grouped: dict[tuple[str, str], list[tuple[int, list[str]]]] = defaultdict(list)
    for word in root.findall("Word"):
        headword = " ".join(word.get("Value", "").split()).casefold()
        pos = word.get("Type", "")
        if not headword or not pos:
            continue
        target = word.find("TargetLang")
        if target is None:
            continue
        glosses = unique([text(target.find("Translation"))] + [text(node) for node in target.findall("Synonym")])
        if not glosses:
            continue
        try:
            variant_id = int(word.get("VariantID", "0") or "0")
        except ValueError:
            variant_id = 0
        grouped[(headword, pos)].append((variant_id, glosses))
    result: dict[tuple[str, str], list[list[str]]] = {}
    for key, variants in grouped.items():
        variants.sort(key=lambda item: item[0])
        result[key] = [glosses for _, glosses in variants]
    return result

def _alignment_text(value: str) -> str:
    return example_key(value)

def _gloss_key(lemma: ET.Element) -> tuple[str, str, str]:
    headword, homograph = split_headword(child_text(lemma, "form"))
    return headword.casefold(), strip_lexin_markup(child_text(lemma, "pos")), homograph

def align_lexin_english_glosses(lemmas: list[ET.Element], path: Path | None, report_path: Path | None = None) -> dict[tuple[str, str, str], dict[str, Any]]:
    """Align English variants only when Swedish source meanings prove the match."""
    records: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    if path is not None and path.exists():
        for word in ET.parse(path).getroot().findall("Word"):
            headword = " ".join(word.get("Value", "").split()).casefold()
            pos = word.get("Type", "")
            target = word.find("TargetLang")
            base = word.find("BaseLang")
            if not headword or not pos or target is None or base is None:
                continue
            glosses = unique([text(target.find("Translation"))] + [text(node) for node in target.findall("Synonym")])
            meaning = text(base.find("Meaning"))
            if not glosses or not meaning:
                continue
            try:
                order = int(word.get("VariantID", "0") or "0")
            except ValueError:
                order = 0
            records[(headword, pos)].append({"variant": word.get("Variant", ""), "order": order, "meaning": _alignment_text(meaning), "glosses": glosses})
    result: dict[tuple[str, str, str], dict[str, Any]] = {}
    counts = {"verified_entries": 0, "verified_senses": 0, "partial_entries": 0, "entry_level_fallbacks": 0, "unmatched_entries": 0}
    key_counts = Counter(_gloss_key(lemma) for lemma in lemmas)
    for lemma in lemmas:
        key = _gloss_key(lemma)
        headword, pos, homograph = key
        if key_counts[key] != 1:
            counts["unmatched_entries"] += 1
            continue
        candidates = records.get((headword, pos), [])
        if homograph:
            candidates = [item for item in candidates if item["variant"] == homograph]
        elif len({item["variant"] for item in candidates}) > 1:
            candidates = []
        candidates = sorted(candidates, key=lambda item: item["order"])
        definitions = [_alignment_text(child_text(lexeme, "definition")) for lexeme in lemma.findall("lexeme")]
        swedish = Counter(definitions)
        english = Counter(item["meaning"] for item in candidates)
        matches = {
            item["meaning"]: ", ".join(item["glosses"][:5])
            for item in candidates
            if item["meaning"] and swedish[item["meaning"]] == english[item["meaning"]] == 1
        }
        if matches:
            complete = len(matches) == len(definitions)
            result[key] = {
                "per_sense": [matches.get(definition, "") for definition in definitions],
                "entry_level": "",
                "status": "verified" if complete else "partial",
            }
            counts["verified_entries" if complete else "partial_entries"] += 1
            counts["verified_senses"] += len(matches)
        elif candidates:
            flattened = unique(gloss for item in candidates for gloss in item["glosses"])
            result[key] = {"per_sense": None, "entry_level": ", ".join(flattened[:5]), "status": "entry-level-fallback"}
            counts["entry_level_fallbacks"] += 1
        else:
            counts["unmatched_entries"] += 1
    counts["source_entries"] = len(lemmas)
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(counts, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result

def resolve_english_glosses(english_glosses: dict[Any, Any], headword: str, pos: str, sense_count: int, homograph: str = "") -> tuple[list[str] | None, str]:
    """Return aligned glosses (empty slots for unverified senses) or a shared fallback."""
    aligned = english_glosses.get((headword.casefold(), pos, homograph))
    if isinstance(aligned, dict):
        values = aligned.get("per_sense")
        return values if values and len(values) == sense_count else None, aligned.get("entry_level", "")
    variants = english_glosses.get((headword.casefold(), pos), [])
    if sense_count and len(variants) == sense_count:
        return [", ".join(glosses[:5]) for glosses in variants], ""
    flattened = unique(gloss for glosses in variants for gloss in glosses)
    return None, ", ".join(flattened[:5])
