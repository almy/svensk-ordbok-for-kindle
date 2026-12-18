"""Read-only discovery of source-attested verb-led expressions for rendering."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re
import unicodedata
import xml.etree.ElementTree as ET
from typing import Any, Iterable

from ordbok.alignment import resolve_english_glosses
from ordbok.lexical import (
    child_text, headword_variants, inflection_forms, lookup_form, reader_lemma, split_headword,
    strip_lexin_markup, text, unique,
)
from ordbok.transform_common import INFLECTION_LABELS


FREQUENCIES = Path(__file__).resolve().parents[2] / "data/linguistic/expression-frequency.json"
ARGUMENTS = {"någon", "något", "någon/något", "ngn", "ngt", "ngn/ngt"}


@dataclass(frozen=True)
class Expression:
    phrase: str
    meanings: tuple[tuple[str, str], ...]


def _key(value: str) -> str:
    return unicodedata.normalize("NFC", " ".join(value.split())).casefold()


def phrase_key(value: str) -> str:
    words = _key(value).split()
    while len(words) > 1 and words[-1] in ARGUMENTS:
        words.pop()
    return " ".join(words)


def _verb_forms(lemma: ET.Element) -> list[str]:
    raw = child_text(lemma, "form")
    return unique([
        lookup_form(raw),
        *headword_variants(raw)[1:],
        *inflection_forms(child_text(lemma, "inflection"), raw, "verb"),
        *(text(node) for node in lemma.findall("lookup")
          if text(node).casefold() not in INFLECTION_LABELS and not text(node).endswith(":")),
    ])


def _citation(lemma: ET.Element, forms: list[str]) -> str:
    saldo = re.fullmatch(r"(.+)\.\.vb\.\d+", lemma.get("saldo_lemgram", ""))
    if saldo and saldo[1] in forms:
        return saldo[1]
    headword = lookup_form(child_text(lemma, "form"))
    if headword.endswith(("a", "as")):
        return headword
    # A complete Lexin paradigm ends with the infinitive. Do not treat a lone
    # past tense, an imperative, or malformed source data as a citation form.
    paradigm = child_text(lemma, "inflection").split()
    if len(paradigm) >= 3 and (not paradigm[-1].endswith("!") or paradigm[-1].endswith("(!)")):
        variants = [
            form for form in inflection_forms(paradigm[-1], "", "verb")
            if form.endswith(tuple("aåäöeioy") + ("as",))
        ]
        if variants:
            return min(variants, key=lambda value: (len(value), value))
    return ""


def discover_expressions(
    lemmas: Iterable[ET.Element], english_glosses: dict[Any, Any] | None = None,
    *, frequencies: dict[str, Any] | None = None,
) -> dict[int, list[Expression]]:
    """Index prepared entries without changing XML, hashes, glosses, or lookup keys.

    Only explicit verb entries with reliable citation forms establish matches.
    Idioms must already be infinitive-led and retain their source wording.
    Ambiguous owners and competing phrases are excluded. English comes only
    from native sense fields or aligned sense glosses. Article counts rank the
    results; explicit, unnumbered redirects inherit only a unique verb's guide
    after their own headword is confirmed among that verb's indexed forms.
    """
    originals = list(lemmas)
    aliases: dict[str, set[int]] = defaultdict(set)
    citations: dict[int, str] = {}
    for original in originals:
        lemma = reader_lemma(original)
        if child_text(lemma, "pos") != "verb" or " " in lookup_form(child_text(lemma, "form")):
            continue
        forms = [form for form in _verb_forms(lemma) if re.fullmatch(r"[^\W\d_]+", form)]
        citation = _citation(lemma, forms)
        if not citation:
            continue
        citations[id(original)] = citation
        for form in forms:
            aliases[_key(form)].add(id(original))

    candidates: dict[int, dict[str, list[tuple[int, Expression]]]] = defaultdict(lambda: defaultdict(list))
    for original in originals:
        lemma = reader_lemma(original)
        pos = child_text(lemma, "pos")
        if pos not in {"verb", "uttryck"}:
            continue
        headword, homograph = split_headword(child_text(lemma, "form"))
        words = (headword if pos == "uttryck" else lookup_form(headword)).split()
        if len(words) < 2:
            continue
        owners = aliases.get(_key(words[0]), set())
        if len(owners) != 1:
            continue
        owner = next(iter(owners))
        if pos == "uttryck" and _key(words[0]) != _key(citations[owner]):
            continue
        key_words = list(words)
        shortened = False
        while len(key_words) > 1 and _key(key_words[-1]) in ARGUMENTS:
            key_words.pop()
            shortened = True
        if len(key_words) < 2:
            continue
        candidate_key = _key(citations[owner] + " " + " ".join(key_words[1:]))
        phrase = headword if pos == "uttryck" else citations[owner] + " " + " ".join(words[1:])
        lexemes = lemma.findall("lexeme")
        glosses, _ = resolve_english_glosses(english_glosses or {}, headword, pos, len(lexemes), homograph)
        meanings = []
        for index, lexeme in enumerate(lexemes):
            definition = strip_lexin_markup(child_text(lexeme, "definition"))
            if not definition:
                continue
            english = child_text(lexeme, "english") or (glosses[index] if glosses else "")
            if not english and len(lexemes) == 1:
                english = child_text(lemma, "english")
            # The older source combines vigilance and opportunity in one
            # definition. Show its attested opportunity clause in discovery.
            if phrase == "passa på" and "ta tillfället i akt" in definition.split("; "):
                definition = "ta tillfället i akt"
            pair = (definition, strip_lexin_markup(english))
            if pair not in meanings:
                meanings.append(pair)
        if meanings:
            rank = 0 if pos == "verb" else 2 if shortened else 1
            candidates[owner][candidate_key].append((rank, Expression(phrase, tuple(meanings))))

    if frequencies is None:
        frequencies = json.loads(FREQUENCIES.read_text(encoding="utf-8"))["by_phrase"]
    result = {}
    for owner, phrases in candidates.items():
        expressions = []
        for options in phrases.values():
            rank = min(option[0] for option in options)
            best = {option for candidate_rank, option in options if candidate_rank == rank}
            if len(best) == 1:
                expressions.append(next(iter(best)))
        result[owner] = sorted(expressions, key=lambda item: (
            -frequencies.get(phrase_key(item.phrase), {}).get("articles", 0),
            len(item.phrase.split()), _key(item.phrase),
        ))
    # Resolve literal headwords, never lookup aliases: a numbered homograph,
    # competing entry, nonverb, or a redirect chain cannot establish an owner.
    headwords: dict[str, list[ET.Element]] = defaultdict(list)
    for original in originals:
        headwords[_key(lookup_form(child_text(reader_lemma(original), "form")))].append(original)
    for original in originals:
        lemma = reader_lemma(original)
        form, homograph = split_headword(child_text(lemma, "form"))
        match = re.fullmatch(r"se ([^\W\d_]+)", child_text(lemma, "pos"))
        if not match or homograph or len(headwords[_key(lookup_form(form))]) != 1:
            continue
        targets = headwords.get(_key(match[1]), [])
        if len(targets) != 1:
            continue
        target = targets[0]
        target_lemma = reader_lemma(target)
        if (child_text(target_lemma, "pos") != "verb"
                or split_headword(child_text(target_lemma, "form"))[1]
                or aliases.get(_key(form)) != {id(target)}):
            continue
        if id(target) in result:
            result[id(original)] = result[id(target)]
    return result
