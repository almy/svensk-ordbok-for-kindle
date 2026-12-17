'Source morphology, compounds, idioms, and lexical identities.'

from __future__ import annotations
import html
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from ordbok.transform_common import (
    HOMOGRAPH_RE, INFLECTION_LABELS, INITIAL_TRANSLATION, OPTIONAL_GROUP_RE, SKIP_INFLECTIONS,
    SOURCE_HASH_VERSION, SWEDISH_SORT_TRANSLATION, TRAILING_PAREN_RE,
)


def esc(value: str) -> str:
    return html.escape(value, quote=False)

def attr(value: str) -> str:
    return html.escape(value, quote=True)

def text(node: ET.Element | None) -> str:
    return "" if node is None or node.text is None else " ".join(node.text.split())

def child_text(parent: ET.Element, tag: str) -> str:
    return text(parent.find(tag))

def strip_lexin_markup(value: str) -> str:
    return " ".join(value.replace("~", "").replace("^", "").split())

def example_key(value: str) -> str:
    normalized = unicodedata.normalize("NFC", strip_lexin_markup(value)).casefold()
    return re.sub(r"[^\w]+", " ", normalized).strip()

def strip_dirty_punctuation(value: str) -> str:
    return value.strip().strip(",;!").replace("(", "").replace(")", "").strip(",;!")

def unique(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result

def split_headword(raw_form: str) -> tuple[str, str]:
    match = HOMOGRAPH_RE.match(strip_lexin_markup(raw_form))
    if match is None:
        return strip_lexin_markup(raw_form), ""
    return match.group("headword").strip(), match.group("number") or ""

def headword_variants(raw_form: str) -> list[str]:
    headword, _ = split_headword(raw_form)
    headword = TRAILING_PAREN_RE.sub("", headword).strip()
    return unique(strip_dirty_punctuation(form) for form in expand_optional_group(headword))

def lookup_form(raw_form: str) -> str:
    variants = headword_variants(raw_form)
    return variants[0] if variants else ""

def compound_prefix(raw_form: str) -> str:
    if "~" in raw_form:
        return raw_form.split("~", 1)[0].replace("~", "")
    headword = lookup_form(raw_form)
    if "-" in headword and not headword.startswith("-"):
        return headword.rsplit("-", 1)[0] + "-"
    return ""

def expand_optional_group(token: str) -> list[str]:
    match = OPTIONAL_GROUP_RE.match(token)
    if match is None:
        return [token]
    before, optional, after = match.groups()
    return expand_optional_group(before + after) + expand_optional_group(before + optional + after)

def splice_inflection_fragment(headword: str, fragment: str) -> str:
    best_index = len(headword)
    best_overlap = 0
    for index in range(len(headword)):
        overlap = 0
        while (
            index + overlap < len(headword)
            and overlap < len(fragment)
            and headword[index + overlap].casefold() == fragment[overlap].casefold()
        ):
            overlap += 1
        if overlap >= best_overlap and overlap > 0:
            best_index = index
            best_overlap = overlap

    if best_overlap:
        return headword[:best_index] + fragment
    return headword + fragment

def clean_inflection_token(token: str, prefix: str, raw_form: str) -> list[str]:
    token = token.strip().strip(",;")
    token = token.replace("(!)", "").rstrip("!")
    if not token or strip_dirty_punctuation(token).casefold() in SKIP_INFLECTIONS:
        return []

    forms: list[str] = []
    for expanded in expand_optional_group(token):
        expanded = strip_dirty_punctuation(expanded)
        if not expanded or expanded.casefold() in SKIP_INFLECTIONS:
            continue
        if expanded.startswith("-"):
            if prefix:
                expanded = prefix + expanded[1:]
            elif not raw_form.startswith("-"):
                expanded = splice_inflection_fragment(lookup_form(raw_form), expanded[1:])
        for form in expand_optional_group(strip_lexin_markup(expanded)):
            form = strip_dirty_punctuation(form)
            if form:
                forms.append(form)
    return forms

def verb_phrase_tail(raw_form: str, pos: str, raw_inflections: str = "") -> str:
    normalized_pos = pos.casefold()
    is_verb = normalized_pos == "verb" or normalized_pos.startswith("se ") or "(!)" in raw_inflections
    if not is_verb:
        return ""
    _, separator, tail = lookup_form(raw_form).partition(" ")
    return tail if separator else ""

def _inflection_tokens(raw_inflections: str, lookup: str, pos: str, phrase_tail: str) -> Iterable[str]:
    # In contrast to particle verbs, a multiword noun can have a complete written form.
    noun_prefix, _, _ = lookup.rpartition(" ")
    if (pos.casefold() == "subst." and noun_prefix and raw_inflections.startswith(noun_prefix + " ")
            and raw_inflections.count(" ") == lookup.count(" ")):
        yield raw_inflections
        return
    for token in raw_inflections.split():
        label = strip_dirty_punctuation(token).casefold()
        if label.endswith(":") or label in INFLECTION_LABELS:
            continue
        if phrase_tail:
            token = token.removesuffix("+" + phrase_tail)
        if re.fullmatch(r"[^\W\d_]+(?:ar|er|or)/(?:ar|er|or)", token):
            plural, suffix = token.split("/")
            yield plural
            yield plural[:-2] + suffix
        else:
            yield token

def inflection_forms(raw_inflections: str, raw_form: str, pos: str = "", *, legacy: bool = False) -> list[str]:
    """Expand Lexin morphology. Legacy tokenization reproduces compound hash inputs only."""
    prefix = compound_prefix(raw_form)
    lookup = lookup_form(raw_form)
    phrase_tail = verb_phrase_tail(raw_form, pos, raw_inflections)
    seen = {lookup}
    forms: list[str] = []

    tokens = raw_inflections.split() if legacy else _inflection_tokens(raw_inflections, lookup, pos, phrase_tail)
    for token in tokens:
        for form in clean_inflection_token(token, prefix, raw_form):
            if phrase_tail:
                form = f"{form} {phrase_tail}"
            if form not in seen:
                seen.add(form)
                forms.append(form)

    if pos.casefold() == "subst.":
        for form in list(forms):
            if form.casefold().endswith(("ar", "or", "er")):
                definite_plural = form + "na"
                if definite_plural not in seen:
                    seen.add(definite_plural)
                    forms.append(definite_plural)
    return forms

def lemma_summary(lemma: ET.Element) -> str:
    for lexeme in lemma.findall("lexeme"):
        for tag in ("definition", "comment"):
            value = strip_lexin_markup(child_text(lexeme, tag))
            if value:
                return value
    return ""

def compound_field_headword(raw_compound: str) -> tuple[str, str]:
    tokens = raw_compound.split()
    if not tokens:
        return "", ""
    raw_headword = tokens[0].strip(",;")
    if raw_headword.startswith("(") or "(" in raw_headword or ")" in raw_headword:
        return "", ""
    headword = strip_lexin_markup(raw_headword)
    if (
        not headword
        or headword.startswith("-")
        or ":" in headword
        or not any(character.isalpha() for character in headword)
    ):
        return "", ""
    return raw_headword, headword

def is_compound_headword_field(raw_compound: str, raw_headword: str, headword: str, parent_headword: str) -> bool:
    """Reject phrases that LEXIN stores in compound fields but that are not headwords.

    Real compound records either encode their boundary with ``~``, have a single
    token, or follow the headword with morphology/comment/homograph metadata.
    A comma-separated first item is accepted only when it is transparently a
    compound ending in the parent lemma (for example ``skattefusk`` under
    ``fusk``).
    """
    tokens = raw_compound.split()
    if len(tokens) <= 1 or "~" in raw_headword:
        return True
    following = tokens[1]
    if following.startswith(("-", "~", "(")) or following.isdigit():
        return True
    return tokens[0].endswith(",") and bool(parent_headword) and headword.casefold().endswith(parent_headword.casefold())

def compound_field_inflections(raw_compound: str, headword: str) -> list[str]:
    forms: list[str] = []
    for token in raw_compound.split()[1:]:
        token = token.strip().strip(",;")
        if not token.startswith("-"):
            continue
        fragment = token[1:].replace("~", "")
        for expanded in expand_optional_group(fragment):
            expanded = strip_dirty_punctuation(expanded)
            if expanded:
                if len(expanded) <= 2:
                    forms.append(headword + expanded)
                else:
                    forms.append(splice_inflection_fragment(headword, expanded))
    return unique(forms)

class _GeneratedCompound(ET.Element):
    """Keep the original serialized evidence, never the display projection, in the hash."""

    reader: ET.Element | None = None

def reader_lemma(lemma: ET.Element) -> ET.Element:
    if isinstance(lemma, _GeneratedCompound) and lemma.reader is not None:
        return lemma.reader
    return lemma

def compound_final_lemma(
    raw_compound_headword: str,
    compound_headword: str,
    parent: ET.Element,
    headword_map: dict[str, list[ET.Element]],
    *,
    legacy: bool = False,
) -> tuple[str, ET.Element | None]:
    if "~" in raw_compound_headword:
        final = strip_lexin_markup(raw_compound_headword.rsplit("~", 1)[1].lstrip("-"))
        matches = headword_map.get(final.casefold(), [])
        if legacy and matches:
            return final, next(
                (item for item in matches if strip_lexin_markup(child_text(item, "pos")).casefold() == "subst."),
                matches[0],
            )
        return final, matches[0] if len(matches) == 1 else None

    parent_headword = lookup_form(child_text(parent, "form"))
    if (
        len(parent_headword) >= 3
        and compound_headword.casefold() != parent_headword.casefold()
        and compound_headword.casefold().endswith(parent_headword.casefold())
    ):
        return parent_headword, parent
    return "", None

def inherited_compound_inflections(
    compound_headword: str,
    final_headword: str,
    final_lemma: ET.Element | None,
    *,
    legacy: bool = False,
) -> list[str]:
    if final_lemma is None or not final_headword:
        return []
    prefix = compound_headword[: len(compound_headword) - len(final_headword)]
    pos = strip_lexin_markup(child_text(final_lemma, "pos"))
    final_forms = inflection_forms(
        child_text(final_lemma, "inflection"),
        child_text(final_lemma, "form"),
        pos,
        legacy=legacy,
    )
    return unique(prefix + form for form in final_forms if " " not in form)

def compound_decomposition(raw_headword: str, headword: str, final_headword: str) -> str:
    if "~" in raw_headword:
        before, after = raw_headword.rsplit("~", 1)
        return f"{strip_lexin_markup(before)} + {strip_lexin_markup(after.lstrip('-'))}"
    if final_headword and headword.casefold().endswith(final_headword.casefold()):
        return f"{headword[:-len(final_headword)]} + {final_headword}"
    return headword

def _compound_entry(
    headword: str, decomposition: str, forms: list[str], pos: str, references: list[str],
) -> _GeneratedCompound:
    lemma = _GeneratedCompound("lemma-entry")
    ET.SubElement(lemma, "form").text = headword
    if forms:
        ET.SubElement(lemma, "inflection").text = " ".join(forms)
    ET.SubElement(lemma, "pos").text = pos or "sammansättning"
    lexeme = ET.SubElement(lemma, "lexeme")
    ET.SubElement(lexeme, "definition").text = f"Sammansättning: {decomposition}"
    if references:
        ET.SubElement(lexeme, "comment").text = "; ".join(references)
    return lemma

def build_compound_lemmas(lemmas: list[ET.Element]) -> list[ET.Element]:
    headword_map: dict[str, list[ET.Element]] = {}
    for lemma in lemmas:
        lookup = lookup_form(child_text(lemma, "form"))
        if lookup:
            headword_map.setdefault(lookup.casefold(), []).append(lemma)

    existing = set(headword_map)
    generated: list[ET.Element] = []
    for parent in lemmas:
        parent_headword = lookup_form(child_text(parent, "form"))
        parent_summary = lemma_summary(parent)
        parent_unambiguous = len(parent.findall("lexeme")) == 1
        for compound in parent.findall("./lexeme/compound"):
            raw_compound = text(compound)
            raw_headword, headword = compound_field_headword(raw_compound)
            if not is_compound_headword_field(raw_compound, raw_headword, headword, parent_headword):
                continue
            key = headword.casefold()
            if not headword or key in existing:
                continue

            field_forms = compound_field_inflections(raw_compound, headword)

            def fields(legacy: bool) -> tuple[str, list[str], str, list[str]]:
                final, match = compound_final_lemma(raw_headword, headword, parent, headword_map, legacy=legacy)
                inherited = inherited_compound_inflections(headword, final, match, legacy=legacy)
                pos = strip_lexin_markup(child_text(match, "pos")) if match is not None else ""
                references = []
                if parent_summary and (legacy or parent_unambiguous):
                    references.append(f"Se {parent_headword}: {parent_summary}")
                if match is not None and match is not parent and (legacy or len(match.findall("lexeme")) == 1):
                    summary = lemma_summary(match)
                    if summary:
                        references.append(f"Efterledet {final}: {summary}")
                return compound_decomposition(raw_headword, headword, final), unique(inherited + field_forms), pos, references

            original = fields(legacy=True)
            safe = fields(legacy=False)
            lemma = _compound_entry(headword, *original)
            if safe != original:
                lemma.reader = _compound_entry(headword, *safe)
            generated.append(lemma)
            existing.add(key)
    return generated

IDIOM_GLOSS_RE = re.compile(r'^(?P<phrase>.*?)\s*\("(?P<gloss>[^"]+)"\)\s*$')

def load_lexin_english_idiom_glosses(path: Path | None) -> dict[tuple[str, str], str]:
    """Maps (parent headword casefold, normalized Swedish idiom text casefold)
    -> native English idiom translation, using the ID shared between a
    Word's BaseLang/Idiom and TargetLang/Idiom elements in the Lexin English
    edition. Used as the primary source for idiom glosses in
    build_idiom_lemmas; IDIOM_GLOSS_RE extraction from the Swedish
    parenthetical remains the fallback for idioms this source doesn't cover."""
    if path is None or not path.exists():
        return {}
    root = ET.parse(path).getroot()
    result: dict[tuple[str, str], str] = {}
    for word in root.findall("Word"):
        headword = " ".join(word.get("Value", "").split()).casefold()
        base = word.find("BaseLang")
        target = word.find("TargetLang")
        if not headword or base is None or target is None:
            continue
        target_idioms: dict[str, list[str]] = defaultdict(list)
        for node in target.findall("Idiom"):
            if node.get("ID"):
                target_idioms[node.get("ID", "")].append(text(node))
        for node in base.findall("Idiom"):
            matches = target_idioms.get(node.get("ID", ""), [])
            swedish = " ".join(text(node).split()).casefold()
            if len(matches) == 1 and matches[0] and swedish:
                key = (headword, swedish)
                if result.setdefault(key, matches[0]) != matches[0]:
                    result[key] = ""
    return {key: gloss for key, gloss in result.items() if gloss}

def build_idiom_lemmas(lemmas: list[ET.Element], english_idioms: dict[tuple[str, str], str] | None = None) -> tuple[list[ET.Element], dict[tuple[str, str], list[list[str]]]]:
    """Synthesizes a lemma-entry per LEXIN idiom that has an inline Swedish
    gloss (``phrase ("gloss")``), mirroring build_compound_lemmas. Returns
    (generated_lemmas, idiom_glosses) where idiom_glosses is keyed the same
    way as load_lexin_english_glosses's result, ready to merge in, so the
    existing Phase 1 gloss-en rendering picks up native English idiom
    translations automatically wherever available."""
    english_idioms = english_idioms or {}
    existing = {lookup_form(child_text(lemma, "form")).casefold() for lemma in lemmas if lookup_form(child_text(lemma, "form"))}
    generated: list[ET.Element] = []
    idiom_glosses: dict[tuple[str, str], list[list[str]]] = {}
    for parent in lemmas:
        parent_headword = lookup_form(child_text(parent, "form"))
        parent_summary = lemma_summary(parent)
        parent_key = parent_headword.casefold()
        for idiom in parent.findall("./lexeme/idiom"):
            raw_idiom = strip_lexin_markup(text(idiom))
            match = IDIOM_GLOSS_RE.match(raw_idiom)
            if not match:
                continue
            phrase = strip_dirty_punctuation(expand_optional_group(match.group("phrase").strip())[0]).strip()
            gloss = match.group("gloss").strip()
            if not phrase or not gloss or not any(character.isalpha() for character in phrase):
                continue
            key = phrase.casefold()
            if key in existing:
                continue
            existing.add(key)

            lemma = ET.Element("lemma-entry")
            ET.SubElement(lemma, "form").text = phrase
            ET.SubElement(lemma, "pos").text = "uttryck"
            lexeme = ET.SubElement(lemma, "lexeme")
            ET.SubElement(lexeme, "definition").text = gloss
            if parent_summary:
                ET.SubElement(lexeme, "comment").text = f"Se {parent_headword}: {parent_summary}"
            generated.append(lemma)

            english = english_idioms.get((parent_key, " ".join(raw_idiom.split()).casefold()))
            if english:
                idiom_glosses[(key, "uttryck")] = [[english]]
    return generated, idiom_glosses

def entry_initial(lemma: ET.Element) -> str:
    initial = lookup_form(child_text(lemma, "form")).casefold()[:1]
    return unicodedata.normalize("NFC", initial.translate(INITIAL_TRANSLATION))

def swedish_sort_key(lemma: ET.Element) -> tuple[str, str]:
    value = lookup_form(child_text(lemma, "form")).casefold()
    return value.translate(SWEDISH_SORT_TRANSLATION), strip_lexin_markup(child_text(lemma, "form")).casefold()

def load_overlay(path: Path | None) -> dict[tuple[str, str], dict[str, Any]]:
    if path is None or not path.exists():
        return {}
    root = ET.parse(path).getroot()
    if root.tag != "enrichment-overlay" or root.get("schema-version") != "2":
        raise ValueError("unsupported enrichment overlay")
    mapping: dict[tuple[str, str], dict[str, Any]] = {}
    for item in root.findall("entry"):
        source_kind = item.get("source-kind", "")
        if source_kind not in {"lexin", "compound", "idiom"}:
            raise ValueError(f"unsupported overlay source-kind: {source_kind!r}")
        key = (item.get("source-hash", ""), source_kind)
        target = mapping.setdefault(key, {"overview": "", "word_family": [], "senses": {}})
        overview = text(item.find("entry-overview"))
        if overview:
            target["overview"] = overview
        family = item.find("word-family")
        if family is not None:
            target["word_family"] = [(related.get("word", ""), text(related)) for related in family.findall("related") if related.get("word")]
        for sense in item.findall("sense"):
            target["senses"].setdefault(sense.get("id", ""), []).append(sense)
    return mapping

def lemma_source_hash(lemma: ET.Element) -> str:
    import hashlib
    if legacy := lemma.get("legacy-hash"):
        return legacy
    return hashlib.sha256(
        SOURCE_HASH_VERSION.encode() + b"\0" + ET.tostring(lemma, encoding="utf-8")
    ).hexdigest()

def lexical_groups(lemmas: list[ET.Element], english_idioms=None):
    """Use the same materialized entries for indexing, generation, and audit."""
    if any(lemma.get("source-kind") for lemma in lemmas):
        groups = {name: [] for name in ("lexin", "compound", "idiom")}
        for lemma in lemmas:
            groups[lemma.attrib["source-kind"]].append(lemma)
        translations = {
            (child_text(lemma, "form").casefold(), "uttryck"): [[child_text(lemma, "english")]]
            for lemma in groups["idiom"] if child_text(lemma, "english")
        }
        return groups, translations
    idioms, translations = build_idiom_lemmas(lemmas, english_idioms)
    return {"lexin": lemmas, "compound": build_compound_lemmas(lemmas), "idiom": idioms}, translations

def prepared_lemmas(
    lemmas: Iterable[ET.Element],
    overlay_path: Path | None = None,
    english_glosses: dict[tuple[str, str], list[list[str]]] | None = None,
    english_idioms: dict[tuple[str, str], str] | None = None,
) -> list[tuple[ET.Element, dict[str, Any]]]:
    groups, idiom_glosses = lexical_groups(list(lemmas), english_idioms)
    if english_glosses is not None:
        for (headword, pos), glosses in idiom_glosses.items():
            english_glosses[(headword, pos, "")] = {"per_sense": [", ".join(glosses[0][:5])], "entry_level": "", "status": "verified-native-idiom"}
    overlay = load_overlay(overlay_path)
    result: list[tuple[ET.Element, dict[str, Any]]] = []
    for kind, candidates in groups.items():
        for lemma in candidates:
            result.append((lemma, overlay.get((lemma_source_hash(lemma), kind), {})))
    return result
