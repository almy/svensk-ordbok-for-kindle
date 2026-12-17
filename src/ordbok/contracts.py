'Validate learner content against lexical evidence.'

from __future__ import annotations
import re
from typing import Any, Iterable
from ordbok import transform

from ordbok.enrichment_common import (
    CONTENT_FIELDS, CONTROL_RE, ContractError, FULL_DEPTH_ONLY_FIELDS, MARKUP_RE,
    REGISTER_VALUES, REQUEST_VERSION, SENTENCE_END_RE, canonical,
)


def content_schema() -> dict[str, Any]:
    return {"expanded_definition": "string (1-2 sentences, max 240 chars)",
            "example": "string containing headword or accepted inflection, max 120 chars",
            "nuances": "array[{word, difference}], max 3, full depth only",
            "example_contrast": "string containing an accepted form or a nuance word, max 120 chars, full depth only",
            "usage_note": "string (1 sentence, max 140 chars), full depth only",
            "entry_overview": "string (1-2 sentences, max 220 chars), any full-depth sense of multi-sense entries",
            "word_family": "array[{word, note}], max 3 attested relatives, full-depth primary sense only",
            "pronunciation_hint": "empty string; pronunciation is supplied separately",
            "contrasts": "array[string], max 2",
            "collocations": "array[string], max 4, each max 40 chars",
            "register": sorted(REGISTER_VALUES)}

def _validate_text(value: Any, field: str, required: bool = False) -> str:
    if not isinstance(value, str) or (required and not value.strip()):
        raise ContractError(f"{field}: non-empty string required")
    value = canonical(value)
    if CONTROL_RE.search(value) or MARKUP_RE.search(value):
        raise ContractError(f"{field}: markup/control characters forbidden")
    return value

def _sentence_count(value: str) -> int:
    return len(SENTENCE_END_RE.findall(value))

def _contains_accepted_form(value: str, forms: Iterable[str]) -> bool:
    folded = value.casefold()
    return any(re.search(rf"(?<!\w){re.escape(form.casefold())}(?!\w)", folded) for form in forms if form)

def _example_matches(value: str, forms: list[str], request: dict[str, Any]) -> bool:
    if _contains_accepted_form(value, forms):
        return True
    entry = request["entry"]
    if entry.get("part_of_speech") in {"förled", "efterled"}:
        compounds = request.get("lexical_evidence", {}).get("compounds", [])
        return _contains_accepted_form(value, (transform.compound_field_headword(raw)[1] for raw in compounds))
    if entry.get("part_of_speech") != "verb" or " " not in entry["headword"]:
        return False
    # Inversion can put the subject between the finite verb and particle.
    # Require the original particle, or a person-inflected reflexive pronoun.
    for form in forms:
        verb, _, tail = form.casefold().partition(" ")
        if not tail:
            continue
        rest = re.escape(tail)
        if tail == "sig" or tail.startswith("sig "):
            rest = r"(?:mig|dig|sig|oss|er)" + re.escape(tail[3:])
        if re.search(rf"(?<!\w){re.escape(verb)}(?:\s+[^\W\d_]+){{0,2}}\s+{rest}(?!\w)", value.casefold()):
            return True
    return False

def _source_examples(request: dict[str, Any]) -> set[str]:
    senses = [request.get("lexical_evidence", {}), *request.get("entry_evidence", {}).get("sense_definitions", [])]
    return {transform.example_key(example) for sense in senses for example in sense.get("examples", [])}

def _is_ranking(value: str) -> bool:
    return bool(transform.FREQUENCY_RANKING_RE.search(value) or re.search(r"\b(?:frekventast\w*|mest brukad\w*)\b", value, re.I))

def validate_content(row: dict[str, Any], request: dict[str, Any], *, teaching_notes: bool = False) -> dict[str, Any]:
    unknown = set(row) - CONTENT_FIELDS
    if unknown:
        raise ContractError(f"content: unrecognized fields: {sorted(unknown)}")
    definition = _validate_text(row.get("expanded_definition"), "expanded_definition", True)
    example = _validate_text(row.get("example"), "example", True)
    if _sentence_count(definition) > 2 or len(definition) > 240:
        raise ContractError("expanded_definition: at most two sentences and 240 characters")
    if len(example) > 120:
        raise ContractError("example: at most 120 characters")
    source_examples = _source_examples(request)
    if not transform.example_key(example) or transform.example_key(example) in source_examples:
        raise ContractError("example: must be original and differ from source examples")
    result: dict[str, Any] = {"expanded_definition": definition, "example": example}
    for field, maximum in (("contrasts", 2), ("collocations", 4)):
        values = row.get(field, [])
        if not isinstance(values, list) or len(values) > maximum:
            raise ContractError(f"{field}: array with at most {maximum} values required")
        result[field] = [_validate_text(value, field, True) for value in values]
        if len({transform.example_key(value) for value in result[field]}) != len(values):
            raise ContractError(f"{field}: duplicate values")
    if any(len(value) > 40 for value in result["collocations"]):
        raise ContractError("collocations: each value at most 40 characters")
    register = _validate_text(row.get("register", ""), "register")
    if register not in REGISTER_VALUES:
        raise ContractError("register: unrecognized value")
    result["register"] = register
    headword = request["entry"]["headword"]
    forms = [headword, *transform.headword_variants(headword), *request.get("accepted_inflections", [])]
    # Idiom headwords contain placeholder pronouns (nagon/nagot) meant to be
    # replaced with a real referent, and citation-form verbs meant to be
    # conjugated - an exact-substring match is the wrong tool here (unlike
    # real headwords, idioms have no accepted_inflections to match against).
    # Rely on the independent validator's natural_example check instead.
    if request["entry"].get("source_kind") != "idiom" and not _example_matches(example, forms, request):
        raise ContractError("example: must contain the headword or an accepted inflection")

    raw_nuances = row.get("nuances", [])
    if not isinstance(raw_nuances, list) or len(raw_nuances) > 3:
        raise ContractError("nuances: array with at most 3 values required")
    contrast_words = {value.casefold() for value in result["contrasts"]}
    seen_words: set[str] = set()
    nuances: list[dict[str, str]] = []
    for item in raw_nuances:
        if not isinstance(item, dict) or set(item) != {"word", "difference"}:
            raise ContractError("nuances: objects with exactly word and difference required")
        word = _validate_text(item["word"], "nuances.word", True)
        difference = _validate_text(item["difference"], "nuances.difference", True)
        if len(word) > 30:
            raise ContractError("nuances.word: at most 30 characters")
        folded_word = word.casefold()
        if folded_word == headword.casefold():
            raise ContractError("nuances.word: must differ from the headword")
        if folded_word in seen_words:
            raise ContractError("nuances.word: duplicate word")
        if folded_word in contrast_words:
            raise ContractError("nuances.word: must not repeat a contrast")
        if len(difference) > 90 or _sentence_count(difference) > 1:
            raise ContractError("nuances.difference: at most one sentence and 90 characters")
        seen_words.add(folded_word)
        nuances.append({"word": word, "difference": difference})
    result["nuances"] = nuances

    example_contrast = _validate_text(row.get("example_contrast", ""), "example_contrast")
    if example_contrast:
        if len(example_contrast) > 120:
            raise ContractError("example_contrast: at most 120 characters")
        contrast_key = transform.example_key(example_contrast)
        if not contrast_key or contrast_key == transform.example_key(example) or contrast_key in source_examples:
            raise ContractError("example_contrast: must differ from the example and source examples")
        if request["entry"].get("source_kind") != "idiom" and not _example_matches(example_contrast, forms + [nuance["word"] for nuance in nuances], request):
            raise ContractError("example_contrast: must contain an accepted form or a nuance word")
    result["example_contrast"] = example_contrast

    usage_note = _validate_text(row.get("usage_note", ""), "usage_note")
    if usage_note and (len(usage_note) > 140 or _sentence_count(usage_note) > 1):
        raise ContractError("usage_note: at most one sentence and 140 characters")
    result["usage_note"] = usage_note

    overview = _validate_text(row.get("entry_overview", ""), "entry_overview")
    if overview:
        if request.get("sense_count", 1) < 2:
            raise ContractError("entry_overview: only allowed for multi-sense entries")
        if _sentence_count(overview) > 2 or len(overview) > 220:
            raise ContractError("entry_overview: at most two sentences and 220 characters")
    result["entry_overview"] = overview

    pronunciation_hint = _validate_text(row.get("pronunciation_hint", ""), "pronunciation_hint")
    if pronunciation_hint:
        if not request.get("is_primary_sense"):
            raise ContractError("pronunciation_hint: only allowed on the primary sense")
        if len(pronunciation_hint) > 100 or _sentence_count(pronunciation_hint) > 1:
            raise ContractError("pronunciation_hint: at most one sentence and 100 characters")
    result["pronunciation_hint"] = pronunciation_hint

    raw_family = row.get("word_family", [])
    if not isinstance(raw_family, list) or len(raw_family) > 3:
        raise ContractError("word_family: array with at most 3 values required")
    if raw_family and not request.get("is_primary_sense"):
        raise ContractError("word_family: only allowed on the primary sense")
    seen_family_words: set[str] = set()
    word_family: list[dict[str, str]] = []
    for item in raw_family:
        if not isinstance(item, dict) or set(item) != {"word", "note"}:
            raise ContractError("word_family: objects with exactly word and note required")
        word = _validate_text(item["word"], "word_family.word", True)
        note = _validate_text(item["note"], "word_family.note", True)
        if len(word) > 30:
            raise ContractError("word_family.word: at most 30 characters")
        folded_family_word = word.casefold()
        if folded_family_word == headword.casefold():
            raise ContractError("word_family.word: must differ from the headword")
        if folded_family_word in seen_family_words:
            raise ContractError("word_family.word: duplicate word")
        if len(note) > 90:
            raise ContractError("word_family.note: at most 90 characters")
        seen_family_words.add(folded_family_word)
        word_family.append({"word": word, "note": note})
    result["word_family"] = word_family

    if request.get("depth", "basic") != "full" and any(result[field] for field in FULL_DEPTH_ONLY_FIELDS):
        raise ContractError("full-depth-only fields require a full-depth request")
    # Neither source order nor a lemma's CEFR band establishes sense frequency.
    explanations = [definition, overview, usage_note, pronunciation_hint,
                    *(item["difference"] for item in nuances), *(item["note"] for item in word_family)]
    if any(_is_ranking(value) for value in explanations):
        raise ContractError("unsupported frequency ranking in learner explanation")
    if request.get("request_version") == REQUEST_VERSION:
        evidence = request["lexical_evidence"]
        if pronunciation_hint:
            raise ContractError("pronunciation_hint: use deterministic source pronunciation")
        family_forms = {transform.compound_field_headword(raw)[1].casefold() for raw in evidence.get("compounds", [])}
        if not seen_family_words.issubset(family_forms):
            raise ContractError("word_family: use only attested compounds from this sense")
        if register and not _contains_accepted_form(evidence.get("usage", ""), [register]):
            raise ContractError("register: use only the supplied usage label")
        sources = [evidence.get(field, "") for field in ("definition", "lexin4-definition", "usage", "comment", "definition_comm")]
        sources.extend(evidence.get("comparisons", []))
        sources.extend(evidence.get("motsats", []))
        # Only the repair workflow independently checks additional near-synonyms.
        # Antonyms and categorical register labels still need explicit evidence.
        for word in contrast_words | (set() if teaching_notes else seen_words):
            if word == headword.casefold() or not any(_contains_accepted_form(value, [word]) for value in sources):
                raise ContractError("contrast or nuance must name an alternative attested in this sense")
    return result
