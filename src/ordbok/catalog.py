'Build deterministic per-sense enrichment catalogs.'

from __future__ import annotations
import collections
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from ordbok import transform

from ordbok.enrichment_common import (
    CROSS_REFERENCE_RE, REQUEST_VERSION, SCHEMA_VERSION, digest_json, identity_for,
)


def lexeme_motsats(lexeme: ET.Element) -> list[str]:
    return transform.unique(
        transform.strip_lexin_markup(value)
        for node in lexeme.findall("definition_comm")
        if "motsats" in transform.text(node).casefold()
        for value in CROSS_REFERENCE_RE.findall(transform.text(node))
    )

def _values(node: ET.Element, tag: str) -> list[str]:
    return transform.unique(transform.strip_lexin_markup(transform.text(item)) for item in node.findall(tag))

def _lexical_evidence(lexeme: ET.Element, headword: str) -> dict[str, Any]:
    evidence: dict[str, Any] = {
        "definition": transform.strip_lexin_markup(transform.child_text(lexeme, "definition")),
        "usage": "; ".join(_values(lexeme, "usage")),
        "examples": _values(lexeme, "example"),
    }
    for tag in ("grammat_comm", "definition_comm", "comment", "valency", "cue", "lexin4-definition"):
        if values := _values(lexeme, tag):
            evidence[tag] = "; ".join(values)
    if "valency" in evidence:
        evidence["valency_pattern"] = transform.decode_valency(evidence["valency"], headword)
    for tag, field in (("idiom", "idioms"), ("compound", "compounds"), ("construction", "constructions"),
                       ("comparison", "comparisons"), ("english", "english")):
        if values := _values(lexeme, tag):
            evidence[field] = values
    if opposites := lexeme_motsats(lexeme):
        evidence["motsats"] = opposites
    return evidence

def _priorities(entry: dict[str, str], evidence: dict[str, Any], sense_count: int) -> list[str]:
    """Editorial priorities guide scheduling, not claims about usage frequency."""
    if entry["source_kind"] == "idiom":
        return ["idiom"]
    if entry["source_kind"] == "compound":
        return []
    word, pos = entry["headword"], entry["part_of_speech"].casefold()
    labels = " ".join(evidence.get(key, "") for key in ("usage", "grammat_comm", "comment")).casefold()
    categories = []
    if pos.startswith("interj") or word in {"ju", "väl", "nog", "alltså", "ändå", "visst", "jaså", "jaha", "välan"} or re.search(
        r"satsadverb|tilltal|utrop|ironisk|nedsättande|vardaglig|artighet|uppmaning", labels
    ):
        categories.append("pragmatics")
    if "partikel" in pos + labels or word in {"ju", "väl", "nog", "då", "bara", "ens"}:
        categories.append("particle")
    if pos.startswith("verb") and (" " in word or "partikelverb" in labels):
        categories.append("phrasal_verb")
    if evidence.get("cefr") in {"B2", "C1", "C2"} or re.search(r"fackspråk|formellt|ålderdomlig|bildlig", labels):
        categories.append("advanced")
    if evidence.get("comparisons") or evidence.get("motsats") or sense_count > 1:
        categories.append("contrast")
    if evidence.get("valency") or evidence.get("constructions") or evidence.get("grammat_comm"):
        categories.append("grammar")
    return categories

def catalog_lexin(source: Path, upgraded: list[ET.Element] | None = None) -> list[dict[str, Any]]:
    lemmas = upgraded if upgraded is not None else list(ET.parse(source).getroot().iter("lemma-entry"))
    groups, _ = transform.lexical_groups(lemmas)
    rows: list[dict[str, Any]] = []
    occurrences: collections.Counter[tuple[str, ...]] = collections.Counter()
    for source_kind, candidates in groups.items():
        for lemma in candidates:
            identity = identity_for(lemma, source_kind)
            if source_kind == "compound":
                lemma = transform.reader_lemma(lemma)
                identity["part_of_speech"] = transform.strip_lexin_markup(transform.child_text(lemma, "pos"))
            lexemes = lemma.findall("lexeme") or [ET.Element("lexeme")]
            sense_count = len(lexemes)
            evidence = [_lexical_evidence(lexeme, identity["headword"]) for lexeme in lexemes]
            if source_kind == "idiom" and (glosses := _values(lemma, "english")):
                evidence[0].setdefault("english", glosses)
            lookups = _values(lemma, "lookup")
            forms = transform.inflection_forms(transform.child_text(lemma, "inflection"),
                                               transform.child_text(lemma, "form"), identity["part_of_speech"])
            entry_evidence: dict[str, Any] = {}
            if sense_count > 1:
                entry_evidence["sense_definitions"] = [
                    {"sense_id": f"{source_kind}-{i}", "definition": item["definition"],
                     **({"examples": item["examples"]} if item["examples"] else {})}
                    for i, item in enumerate(evidence, 1)]
            if opposites := transform.unique(word for item in evidence for word in item.get("motsats", [])):
                entry_evidence["motsats"] = opposites
            for index, lexical_evidence in enumerate(evidence, 1):
                sense_id = f"{source_kind}-{index}"
                lexical_evidence["pronunciation"] = transform.child_text(lemma, "pronunciation") if source_kind == "lexin" else ""
                if lookups:
                    lexical_evidence["lookup_forms"] = lookups
                if lemma.get("kelly_cefr"):
                    lexical_evidence["cefr"] = lemma.get("kelly_cefr")
                if lemma.get("kelly_rank"):
                    lexical_evidence["kelly_rank"] = lemma.get("kelly_rank")
                if lemma.get("saldo_gender"):
                    lexical_evidence["article"] = lemma.get("saldo_gender")
                # Preserve legacy keys when new evidence is attached. A few legacy
                # entries have identical spellings and POS but no homograph number.
                key = (source_kind, identity["headword"], identity["homograph"], identity["part_of_speech"], sense_id)
                if lemma.get("lexin4-id") and index > int(lemma.get("legacy-sense-count", "0")):
                    key = ("lexin4", lemma.get("lexin4-id"), lexemes[index - 1].get("lexin4-id") or sense_id)
                occurrences[key] += 1
                base = {"schema_version": SCHEMA_VERSION, "request_version": REQUEST_VERSION,
                        "sense_key": "sense-" + digest_json([*key, occurrences[key]])[:24],
                        "priorities": _priorities(identity, lexical_evidence, sense_count),
                        "entry": identity, "sense_id": sense_id,
                        "depth": "basic" if source_kind == "compound" else "full",
                        "sense_count": sense_count, "is_primary_sense": index == 1,
                        "lexical_evidence": lexical_evidence,
                        "accepted_inflections": transform.unique(forms + lookups)}
                if entry_evidence:
                    base["entry_evidence"] = entry_evidence
                base["request_id"] = "enr-" + digest_json(base)[:24]
                rows.append(base)
    return rows
