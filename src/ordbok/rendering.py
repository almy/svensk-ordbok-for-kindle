'Dictionary XHTML, EPUB, and copyright rendering.'

from __future__ import annotations
import json
import re
import textwrap
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from html import unescape
from pathlib import Path
from typing import Any, Iterable, TextIO

from ordbok.transform_common import (
    ADAPTER, DATA_LICENSE, FREQUENCY_RANKING_RE, INFLECTION_LABELS, KINDLE_NS, LOOKUP_INDEX,
)
from ordbok.lexical import (
    attr, child_text, compound_field_headword, entry_initial, esc, example_key,
    headword_variants, inflection_forms, lemma_source_hash, lookup_form, prepared_lemmas, reader_lemma,
    split_headword, strip_lexin_markup, swedish_sort_key, text, unique,
)
from ordbok.pronunciation import decode_valency, decode_word_stress, lexin_to_ipa
from ordbok.alignment import resolve_english_glosses
from ordbok.expressions import Expression, discover_expressions


def _unranked(value: str) -> str:
    return "" if FREQUENCY_RANKING_RE.search(value) else value

def _new_example(value: str, seen: set[str]) -> bool:
    key = example_key(value)
    if not key or key in seen:
        return False
    seen.add(key)
    return True

def _comparison(value: str) -> str:
    return f'<p class="comparison"><i>Jämför:</i> {esc(value)}</p>'

def render_learner_sense(sense: ET.Element, seen_examples: set[str] | None = None) -> str:
    if seen_examples is None:
        seen_examples = set()
    parts: list[str] = []
    definition = _unranked(child_text(sense, "expanded-definition"))
    if definition:
        parts.append(f'<p class="learner">{esc(definition)}</p>')
    usage_note = _unranked(child_text(sense, "usage-note"))
    if usage_note:
        parts.append(f'<p class="learner-usage">{esc(usage_note)}</p>')
    example = _unranked(child_text(sense, "example"))
    if _new_example(example, seen_examples):
        parts.append(f'<ul><li class="learner-example"><em>{esc(example)}</em></li></ul>')
    example_contrast = _unranked(child_text(sense, "example-contrast"))
    if _new_example(example_contrast, seen_examples):
        parts.append(_comparison(example_contrast))
    nuances = [(node.get("word", ""), text(node)) for node in sense.findall("nuance")]
    nuances = [(word, difference) for word, difference in nuances if word and not FREQUENCY_RANKING_RE.search(difference)]
    if nuances:
        rendered = " · ".join(f"{word} ({difference})" if difference else word for word, difference in nuances)
        parts.append(f'<p class="learner-nuance">{esc("Nyanser: " + rendered)}</p>')
    notes: list[str] = []
    for plural, tag in (("Motsatser", "contrast"), ("Vanliga kombinationer", "collocation")):
        values = [text(node) for node in sense.findall(tag) if text(node)]
        if values:
            notes.append(f"{plural}: {', '.join(values)}")
    register = _unranked(child_text(sense, "register"))
    if register:
        notes.append(f"Stil: {register}")
    if notes:
        parts.append(f'<p class="learner-notes">{esc(" · ".join(notes))}</p>')
    return "".join(parts)

CONSTRUCTION_WORDS = {
    "ngn": "någon", "ngt": "något", "VERB": "verb", "ADJ": "adjektiv",
    "SATS": "sats", "PLATS": "plats", "RIKTNING": "riktning", "SÄTT": "sätt",
    "TID": "tid", "TAL": "tal", "MÅTT": "mått",
}

CONSTRUCTION_RE = re.compile(r"\b(?:" + "|".join(CONSTRUCTION_WORDS) + r")\b")

def _constructions(lexeme: ET.Element) -> list[str]:
    return unique(
        CONSTRUCTION_RE.sub(lambda match: CONSTRUCTION_WORDS[match[0]], strip_lexin_markup(text(node)))
        for node in lexeme.findall("construction")
    )

def _sense_guide(lexemes: list[ET.Element], headword: str) -> str:
    """Give each visible sense a brief context and meaning in the same order as the list."""
    patterns = [_constructions(lexeme) for lexeme in lexemes]
    counts = Counter(pattern for group in patterns for pattern in group)
    cues = []
    for index, (lexeme, group) in enumerate(zip(lexemes, patterns), 1):
        cue = strip_lexin_markup(child_text(lexeme, "cue"))
        if not cue:
            definition = strip_lexin_markup(child_text(lexeme, "definition"))
            meaning = definition or strip_lexin_markup(child_text(lexeme, "usage"))
            examples = unique(strip_lexin_markup(text(node)) for node in lexeme.findall("example"))
            pattern = next((item for item in group if counts[item] == 1 and len(item) <= 30), "")
            # Prefer a concrete phrase over a generic frame like "någon tar något".
            phrase = next((item for item in examples if " " in item and len(item) <= 32), "")
            context = phrase or pattern or min(examples, key=len, default="")
            if not context:
                context = child_text(lexeme, "idiom").split(' ("')[0]
            if not context:
                context = decode_valency(child_text(lexeme, "valency"), headword)
            if not context and not meaning:
                context = compound_field_headword(child_text(lexeme, "compound"))[1]
            if not meaning:
                meaning = child_text(lexeme, "grammat_comm").removeprefix("verbpartikel; ") or child_text(lexeme, "comment")
            context = strip_lexin_markup(context)
            meaning = strip_lexin_markup(meaning)
            if context and meaning and example_key(context) != example_key(meaning):
                short = re.split(r"[,;] ", meaning, maxsplit=1)[0] if len(meaning) > 30 else meaning
                cue = f"{textwrap.shorten(context, 32, placeholder='…')} → {textwrap.shorten(short, 32, placeholder='…')}"
            else:
                cue = context or meaning
        if cue:
            cues.append(f"<b>{index}.</b> {esc(textwrap.shorten(cue, 68, placeholder='…'))}")
    return f'<p class="sense-guide"><i>Betydelser:</i> {" · ".join(cues)}</p>' if cues else ""

def _render_expressions(expressions: Iterable[Expression], label: str) -> str:
    rows = []
    for expression in expressions:
        meanings = "; ".join(
            esc(swedish) + (f", <span lang=\"en\">{esc(english)}</span>" if english else "")
            for swedish, english in expression.meanings
        )
        rows.append(f"<li><b>{esc(expression.phrase)}</b> → {meanings}</li>")
    return f'<div class="expressions"><p><i>{label}:</i></p><ul>{"".join(rows)}</ul></div>' if rows else ""


def render_entry(lemma: ET.Element, entry_id: int, enrichments: dict[str, Any] | None = None, english_glosses: dict[Any, Any] | None = None, *, expressions: Iterable[Expression] = ()) -> str:
    expressions = list(expressions)
    lemma = reader_lemma(lemma)
    raw_form = child_text(lemma, "form")
    if not raw_form:
        return ""

    headword, homograph = split_headword(raw_form)
    lookup = unicodedata.normalize("NFC", lookup_form(raw_form))
    pos = strip_lexin_markup(child_text(lemma, "pos"))
    forms = inflection_forms(child_text(lemma, "inflection"), raw_form, pos)
    variants = headword_variants(raw_form)[1:]
    # Supplementary forms are literal, not Lexin morphology (including whole phrases).
    lookups = [
        value for node in lemma.findall("lookup")
        if (value := text(node)) and value.casefold() not in INFLECTION_LABELS and not value.endswith(":")
    ]
    inflections = unique(unicodedata.normalize("NFC", form) for form in variants + forms + lookups)
    inflections = [form for form in inflections if form != lookup]
    pronunciation = child_text(lemma, "pronunciation")
    overview = _unranked(enrichments.get("overview", "")) if enrichments else ""
    pronunciation_hint = decode_word_stress(pronunciation)
    word_family = enrichments.get("word_family", []) if enrichments else []
    word_family = [(word, note) for word, note in word_family if not FREQUENCY_RANKING_RE.search(note)]
    enriched_senses = enrichments.get("senses", {}) if enrichments else {}
    raw_lexemes = lemma.findall("lexeme")
    sense_glosses, entry_gloss = resolve_english_glosses(english_glosses or {}, headword, pos, len(raw_lexemes), homograph)
    lexemes: list[ET.Element] = []
    rendered_senses = []
    details = []
    seen_examples = {example_key(text(node)) for node in lemma.findall("lexeme/example")}
    generated_senses = enriched_senses.get("compound-1", enriched_senses.get("idiom-1", []))
    for index, lexeme in enumerate(raw_lexemes, 1):
        deferred: list[str] = []
        rendered = render_lexeme(
            lexeme, headword,
            gloss=sense_glosses[index - 1] if sense_glosses else "",
            learner_senses=enriched_senses.get(f"lexin-{index}", generated_senses),
            seen_examples=seen_examples,
            deferred=deferred if len(raw_lexemes) > 1 else None,
        )
        if rendered:
            lexemes.append(lexeme)
            rendered_senses.append(rendered)
            if deferred:
                number = len(lexemes)
                details.append(
                    f'<div class="sense-detail" id="detail-{entry_id}-{number}">'
                    f'<p><b>Betydelse {number}</b></p>{"".join(deferred)}</div>'
                )

    if not (pos or pronunciation or inflections or lexemes):
        return ""

    lines = [
        f'<idx:entry name="{LOOKUP_INDEX}" scriptable="yes" spell="yes" id="{entry_id}">',
        f'<idx:orth value="{attr(lookup)}"><b>{esc(headword)}</b>',
    ]
    if homograph:
        lines.append(f"<sup>{esc(homograph)}</sup>")
    if inflections:
        lines.append("<idx:infl>")
        for form in inflections:
            lines.append(f'<idx:iform value="{attr(form)}" exact="yes" />')
        lines.append("</idx:infl>")
    lines.append("</idx:orth>")

    if pos or pronunciation:
        meta = f"<i>{esc(pos)}</i>" if pos else ""
        if lemma.get("saldo_gender") in {"en", "ett"}:
            meta += f" {lemma.get('saldo_gender')}"
        if pronunciation:
            meta = f"{meta} {esc(lexin_to_ipa(pronunciation))}".strip()
        lines.append(f"<p>{meta}</p>")

    key_forms = inflections[:4]
    if key_forms:
        lines.append(f'<p class="forms"><i>Former:</i> {esc(" · ".join(key_forms))}</p>')
    if len(lexemes) > 1:
        lines.append(_sense_guide(lexemes, headword))
    elif lexemes and child_text(lexemes[0], "definition") and (cue := child_text(lexemes[0], "cue")):
        lines.append(f'<p class="sense-guide">{esc(strip_lexin_markup(cue))}</p>')
    if entry_gloss:
        lines.append(f'<p class="gloss-en"><i>Engelska:</i> {esc(entry_gloss)}</p>')

    preview_count = min(3, len(expressions))
    if preview_count:
        # Keep the second meaning within the benchmark's 500-character preview.
        def visible_length(markup: str) -> int:
            return len(unescape(re.sub(r"<[^>]+>", "", markup)))

        budget = 240
        if len(rendered_senses) > 1:
            budget = min(budget, 500 - visible_length("".join(lines) + rendered_senses[0]))
        while preview_count:
            preview = _render_expressions(expressions[:preview_count], "Uttryck")
            if visible_length(preview) <= budget:
                lines.append(preview)
                break
            preview_count -= 1
    if len(rendered_senses) > 1:
        lines.append("<ol>" + "".join(f"<li>{sense}</li>" for sense in rendered_senses) + "</ol>")
    elif rendered_senses:
        lines.append(rendered_senses[0])

    lines.extend(details)
    lines.append(_render_expressions(expressions[preview_count:], "Fler partikelverb och uttryck" if preview_count else "Uttryck"))
    pairs = unique(text(node) for node in lemma.findall("news-pair"))
    if pairs:
        lines.append(f'<p class="news-pairs"><i>Verb och objekt i 8 Sidor:</i> {esc(" · ".join(pairs))}</p>')
    if overview:
        lines.append(f'<p class="sense-overview"><em>{esc(overview)}</em></p>')
    if pronunciation_hint:
        lines.append(f'<p class="pronunciation-hint">{esc(pronunciation_hint)}</p>')
    if word_family:
        rendered = " · ".join(f"{esc(word)} ({esc(note)})" for word, note in word_family)
        lines.append(f'<p class="word-family">{esc("Ordfamilj: ")}{rendered}</p>')

    lines.append("</idx:entry>")
    lines.append("<hr />")
    return "".join(lines)

ILLUSTRATION_RE = re.compile(r"\b(?:se\s+)?bil\s*d\s+\d[\d:,\s–-]*", re.IGNORECASE)

def render_lexeme(
    lexeme: ET.Element, headword: str = "", *, gloss: str = "",
    learner_senses: Iterable[ET.Element] = (), seen_examples: set[str] | None = None,
    deferred: list[str] | None = None,
) -> str:
    parts: list[str] = []
    definition = strip_lexin_markup(child_text(lexeme, "definition"))
    usage = strip_lexin_markup(child_text(lexeme, "usage"))
    if definition:
        suffix = f" ({esc(usage)})" if usage else ""
        parts.append(f"<p>{esc(definition)}{suffix}</p>")
    elif usage:
        parts.append(f"<p>({esc(usage)})</p>")

    if not parts and (cue := child_text(lexeme, "cue")):
        parts.append(f"<p>{esc(cue)}</p>")
    if gloss:
        parts.append(f'<p class="gloss-en"><i>Engelska:</i> {esc(gloss)}</p>')
    constructions = _constructions(lexeme)
    if constructions:
        parts.append(f'<p class="construction"><i>Mönster:</i> {esc(constructions[0])}</p>')
    valency = strip_lexin_markup(child_text(lexeme, "valency"))
    if valency and not constructions:
        parts.append(f'<p class="valency">{esc(decode_valency(valency, headword))}</p>')

    if seen_examples is None:
        seen_examples = {example_key(text(node)) for node in lexeme.findall("example")}
    examples = []
    local_seen: set[str] = set()
    for node in lexeme.findall("example"):
        value = strip_lexin_markup(text(node))
        if _new_example(value, local_seen):
            examples.append(f'<li class="example"><em>{esc(value)}</em></li>')
    if examples:
        parts.append(f"<ul>{examples[0]}</ul>")
    for node in lexeme.findall("comparison"):
        value = strip_lexin_markup(text(node))
        if _new_example(value, seen_examples):
            parts.append(_comparison(value))
    # Keep all numbered meanings together before the longer learner and source notes.
    later = deferred if deferred is not None and parts else parts
    for sense in learner_senses:
        if rendered := render_learner_sense(sense, seen_examples):
            later.append(rendered)
    if len(constructions) > 1:
        later.append(f'<p class="construction"><i>Fler mönster:</i> {esc(" · ".join(constructions[1:]))}</p>')

    for tag, label in [
        ("comment", "Kommentar"),
        ("grammat_comm", "Grammatik"),
        ("definition_comm", "Definitionskommentar"),
    ]:
        for node in lexeme.findall(tag):
            value = strip_lexin_markup(text(node))
            if tag == "definition_comm":
                value = ILLUSTRATION_RE.sub("", value).strip(" ;,")
            if value:
                later.append(f"<p><i>{esc(label)}:</i> {esc(value)}</p>")

    bullets = examples[1:]
    for idiom in lexeme.findall("idiom"):
        value = strip_lexin_markup(text(idiom))
        if value:
            bullets.append(f'<li class="idiom"><em>{esc(value)}</em></li>')
    for compound in lexeme.findall("compound"):
        value = strip_lexin_markup(text(compound))
        if value:
            bullets.append(f'<li class="compound"><em>Sammansättning: {esc(value)}</em></li>')
    if bullets:
        later.append("<ul>" + "".join(bullets) + "</ul>")
    return "".join(parts)

DICTIONARY_CSS = """p { margin: 0.15em 0; }
ol { margin: 0.2em 0 0.3em 1.3em; padding: 0; }
ol > li { margin-bottom: 0.4em; }
ul { margin: 0.1em 0 0.3em 1.4em; padding: 0; list-style-type: square; }
ul > li { margin: 0.1em 0; }
p.valency, p.pronunciation-hint, p.word-family, p.sense-overview { font-style: italic; }
p.gloss-en { font-style: italic; }
p.learner-usage, p.learner-nuance, p.learner-notes { font-size: 0.9em; }
"""

def document_header() -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:idx="{KINDLE_NS}" xmlns:mbp="{KINDLE_NS}">
<head>
<meta http-equiv="Content-Type" content="text/html; charset=utf-8" />
<title>Svensk-svensk ordlista</title>
<link rel="stylesheet" type="text/css" href="dictionary.css" />
</head>
<body>
<mbp:frameset>
"""

DOCUMENT_FOOTER = """</mbp:frameset>
</body>
</html>
"""

def render_dictionary(lemmas: Iterable[ET.Element], out: TextIO, overlay_path: Path | None = None, english_glosses: dict[tuple[str, str], list[list[str]]] | None = None, english_idioms: dict[tuple[str, str], str] | None = None) -> None:
    all_lemmas = prepared_lemmas(lemmas, overlay_path, english_glosses, english_idioms)
    expressions = discover_expressions((lemma for lemma, _ in all_lemmas), english_glosses)
    out.write(document_header())

    previous_initial = ""
    for entry_id, (lemma, enrichments) in enumerate(sorted(all_lemmas, key=lambda item: swedish_sort_key(item[0])), start=1):
        initial = entry_initial(lemma)
        if previous_initial and initial and initial != previous_initial:
            out.write("<mbp:pagebreak />\n")
        previous_initial = initial or previous_initial
        entry = render_entry(lemma, entry_id, enrichments, english_glosses, expressions=expressions.get(id(lemma), ()))
        if entry:
            out.write(entry + "\n")

    out.write(DOCUMENT_FOOTER)

def _index_key(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


def _spelling_evidence(source: Path | None, spellings: set[str]) -> dict[str, list[dict[str, Any]]]:
    """Only explicit source-language alternatives establish spelling aliases."""
    matches: dict[str, list[dict[str, Any]]] = {}
    if source is None or not source.is_file() or not spellings:
        return matches
    for _, word in ET.iterparse(source):
        if word.tag != "Word":
            continue
        target = word.get("Value", "")
        for alternate in word.findall("BaseLang/Alternate"):
            spelling = _index_key(text(alternate))
            if spelling in spellings and target:
                matches.setdefault(spelling, []).append({
                    "target": target,
                    "source": str(source),
                    "word_id": word.get("ID"),
                    "part_of_speech": word.get("Type", ""),
                    "field": "BaseLang/Alternate",
                    "value": text(alternate),
                })
        word.clear()
    return matches


def _write_omission_report(
    path: Path, omitted: list[dict[str, Any]], indexed: set[str], total: int,
    alias_source: Path | None,
) -> None:
    missing = {_index_key(row["lookup"]) for row in omitted if row["lookup"]}
    evidence = _spelling_evidence(alias_source, missing - indexed)
    for row in omitted:
        key = _index_key(row["lookup"])
        row["indexed"] = bool(key) and key in indexed
        if row["indexed"]:
            row["alias"] = {"status": "already-indexed"}
            continue
        candidates = evidence.get(key, [])
        targets = {_index_key(candidate["target"]) for candidate in candidates}
        if len(targets) == 1 and key not in targets:
            row["alias"] = {
                "status": "verified",
                "target": candidates[0]["target"],
                "target_indexed": next(iter(targets)) in indexed,
                "evidence": candidates,
            }
        else:
            row["alias"] = {
                "status": "unresolved",
                "reason": "No unambiguous explicit spelling alternative in the supplied cached source.",
            }
    report = {
        "schema_version": 1,
        "inventory_entries": total,
        "rendered_entries": total - len(omitted),
        "omitted_entries": len(omitted),
        "indexed_omissions": sum(row["indexed"] for row in omitted),
        "unindexed_omissions": sum(not row["indexed"] for row in omitted),
        "aliases_applied": False,
        "omissions": omitted,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def render_dictionary_files(lemmas: Iterable[ET.Element], output_dir: Path, overlay_path: Path | None = None, max_bytes: int = 5_000_000, english_glosses: dict[tuple[str, str], list[list[str]]] | None = None, english_idioms: dict[tuple[str, str], str] | None = None, *, omission_report: Path | None = None, alias_source: Path | None = None) -> list[Path]:
    """Split XHTML; optionally report every skipped entry without changing lookup keys.

    Alias suggestions require explicit alternatives in a cached Lexin English
    source and are diagnostic only. The report is not included in the EPUB.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "dictionary.css").write_text(DICTIONARY_CSS, encoding="utf-8")
    items = sorted(prepared_lemmas(lemmas, overlay_path, english_glosses, english_idioms), key=lambda item: swedish_sort_key(item[0]))
    expressions = discover_expressions((lemma for lemma, _ in items), english_glosses)
    groups: dict[str, list[tuple[ET.Element, dict[str, Any]]]] = {}
    for item in items:
        groups.setdefault(entry_initial(item[0]) or "other", []).append(item)
    paths: list[Path] = []
    omitted: list[dict[str, Any]] = []
    indexed: set[str] = set()
    entry_id = 1
    overhead = len((document_header() + DOCUMENT_FOOTER).encode("utf-8"))
    for initial, group in groups.items():
        part = 1
        chunks: list[str] = []
        size = overhead
        def flush() -> None:
            nonlocal chunks, size, part
            suffix = "" if part == 1 else f"-{part}"
            filename_initial = initial.casefold().translate(str.maketrans({"å": "aa", "ä": "ae", "ö": "oe"}))
            safe_initial = re.sub(r"[^a-z0-9]+", "-", filename_initial).strip("-") or "other"
            path = output_dir / f"dictionary-{safe_initial}{suffix}.html"
            path.write_text(document_header() + "\n".join(chunks) + "\n" + DOCUMENT_FOOTER, encoding="utf-8")
            paths.append(path); chunks = []; size = overhead; part += 1
        for lemma, enrichments in group:
            rendered = render_entry(lemma, entry_id, enrichments, english_glosses, expressions=expressions.get(id(lemma), ()))
            if omission_report is not None:
                if rendered:
                    indexed.update(
                        _index_key(unescape(value))
                        for value in re.findall(r'<idx:(?:orth|iform) value="([^"]*)"', rendered)
                    )
                else:
                    form = child_text(reader_lemma(lemma), "form")
                    omitted.append({
                        "entry_id": entry_id,
                        "headword": form,
                        "lookup": unicodedata.normalize("NFC", lookup_form(form)),
                        "source_kind": lemma.get("source-kind"),
                        "source_hash": lemma_source_hash(lemma),
                        "reason": "missing-form" if not form else "no-visible-content",
                    })
            encoded = len((rendered + "\n").encode("utf-8"))
            if chunks and size + encoded > max_bytes:
                flush()
            if encoded + overhead > max_bytes:
                raise ValueError(f"single entry exceeds XHTML size limit: {child_text(lemma, 'form')}")
            chunks.append(rendered); size += encoded; entry_id += 1
        if chunks:
            flush()
    if omission_report is not None:
        _write_omission_report(omission_report, omitted, indexed, len(items), alias_source)
    return paths

def render_opf(paths: Iterable[Path], out: TextIO) -> None:
    paths = list(paths)
    out.write(f'''<?xml version="1.0" encoding="utf-8"?>
<package version="2.0" unique-identifier="uid" xmlns="http://www.idpf.org/2007/opf">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="uid">kindle-svensk-ordbok</dc:identifier>
<dc:title>Svensk-svensk ordbok</dc:title>
<dc:language>sv</dc:language>
<dc:creator>{esc(ADAPTER)}</dc:creator>
<dc:rights>Bearbetning: {esc(ADAPTER)}. Källor: Språkbanken och Isof. CC BY 4.0: {DATA_LICENSE} Se copyright.html.</dc:rights>
<x-metadata><DictionaryInLanguage>sv</DictionaryInLanguage><DictionaryOutLanguage>sv</DictionaryOutLanguage><DefaultLookupIndex>swedish</DefaultLookupIndex></x-metadata></metadata>
<manifest>
<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="copyright" href="copyright.html" media-type="application/xhtml+xml"/>
<item id="css" href="dictionary.css" media-type="text/css"/>
''')
    for index, path in enumerate(paths):
        out.write(f'<item id="dictionary{index}" href="{attr(path.name)}" media-type="application/xhtml+xml"/>\n')
    out.write('</manifest>\n<spine toc="ncx">\n<itemref idref="copyright"/>\n')
    for index, _ in enumerate(paths):
        out.write(f'<itemref idref="dictionary{index}"/>\n')
    out.write('</spine>\n</package>\n')

NCX_DOCUMENT = """<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
<head><meta name="dtb:uid" content="kindle-svensk-ordbok"/></head>
<docTitle><text>Svensk-svensk ordbok</text></docTitle>
<navMap><navPoint id="copyright" playOrder="1"><navLabel><text>Copyright</text></navLabel><content src="copyright.html"/></navPoint></navMap>
</ncx>
"""

def container_xml(opf_name: str) -> str:
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
            f'<rootfiles><rootfile full-path="{attr(opf_name)}" media-type="application/oebps-package+xml"/></rootfiles>\n'
            '</container>\n')

def write_epub(paths: list[Path], opf_path: Path, output: Path) -> None:
    """Package the split files into an EPUB with fixed timestamps for determinism."""
    directory = opf_path.parent
    copyright_path = directory / "copyright.html"
    if not copyright_path.exists():
        raise ValueError("copyright.html must exist before packaging the EPUB")
    css_path = directory / "dictionary.css"
    if not css_path.exists():
        raise ValueError("dictionary.css must exist before packaging the EPUB")
    ncx_path = directory / "toc.ncx"
    ncx_path.write_text(NCX_DOCUMENT, encoding="utf-8")

    def entry(name: str) -> zipfile.ZipInfo:
        info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
        info.external_attr = 0o644 << 16
        return info

    with zipfile.ZipFile(output, "w") as book:
        book.writestr(entry("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        book.writestr(entry("META-INF/container.xml"), container_xml(opf_path.name), compress_type=zipfile.ZIP_DEFLATED)
        for path in [opf_path, ncx_path, copyright_path, css_path, *paths]:
            book.writestr(entry(path.name), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)

def render_copyright(source: Path, out: TextIO, manifest_path: Path | None = None, overlay_path: Path | None = None) -> None:
    license_text = source.read_text(encoding="latin-1")
    source_notes = ""
    if manifest_path is not None:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        rows = []
        sources = list(manifest["sources"].values())
        extra = manifest_path.with_name("resources-lock.json")
        if "lexin4" in manifest["sources"]:
            sources.extend(json.loads(extra.read_text(encoding="utf-8"))["sources"].values())
        sources.append({"title": "8 Sidor", "credit": "Språkbanken, Göteborgs universitet",
                        "resource_url": "https://sprakbanken.se/en/resources/attasidor",
                        "version": "2025-12-01", "license": "CC-BY-4.0", "doi": "https://doi.org/10.23695/f6ds-f045"})
        for item in sources:
            doi = f' (<a href="{attr(item["doi"])}">DOI</a>)' if item.get("doi") else ""
            rows.append(
                f'<li>{esc(item["credit"])}: <a href="{attr(item["resource_url"])}">'
                f'{esc(item["title"])}</a>{doi}, version {esc(item["version"])}, {esc(item["license"])}.</li>'
            )
            if item.get("reference"):
                rows.append(f'<li>{esc(item["reference"])}</li>')
        source_notes = "<h2>Källor och licenser</h2><ul>" + "".join(rows) + "</ul>"
    ai_note = ""
    if overlay_path is not None:
        metadata = ET.parse(overlay_path).getroot().find("metadata")
        generation = metadata.get("generation-run", "ej angiven") if metadata is not None else "ej angiven"
        validation = metadata.get("validation-run", "ej angiven") if metadata is not None else "ej angiven"
        details = []
        if metadata is not None:
            if metadata.get("additional-generation-providers"):
                details.append(f"Tillägg: {metadata.get('additional-generation-providers')} ({metadata.get('additional-generation-run')}).")
            for label, name in (("Genereringsmodeller", "generation-models"), ("Valideringsmodeller", "validation-models"), ("Genereringsprompt", "generation-prompt-sha256"), ("Valideringsprompt", "validation-prompt-sha256")):
                if metadata.get(name):
                    details.append(f"{label}: {metadata.get(name)}.")
        ai_note = f"""<h2>AI-genererat innehåll</h2>
<p>Utgåvan innehåller AI-genererade förklaringar, exempel och användningsråd.
Projektet använder OpenAI Codex och GitHub Copilot. Ali Myftiu står för bearbetningen,
inte de ursprungliga utgivarna av LEXIN.</p>
<p>
Separata AI-körningar har granskat tilläggen i XML-överlägget och de särskilt utformade jämförelserna i betydelseguiden. Det är inte en mänsklig granskning.
Tilläggen kan innehålla fel.</p>
<p>Generering: {esc(generation)}. Validering: {esc(validation)}. {esc(' '.join(details))}</p>"""
    out.write(f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
<head>
<meta http-equiv="Content-Type" content="text/html; charset=utf-8" />
<title>Copyright</title>
</head>
<body>
<h1>Svensk-svensk ordbok</h1>
<p>Bearbetning: {esc(ADAPTER)} (2026).</p>
<p>Denna fristående utgåva kombinerar svenska förklaringar med engelska översättningar.
Den lägger till böjningsformer, visar uttal och gör sammansättningar och uttryck sökbara på Kindle.</p>
<p>Betydelseguiden visar ledtrådar till ordets betydelser. Den läser inte meningen i din bok.
Jämför exemplen med din mening. Källorna har olika indelningar av betydelser.</p>
<p>Kombinationer från 8 Sidor bygger på automatisk analys av nyhetstext.
Verbet står i grundform. Kombinationerna gäller hela uppslagsordet, inte nödvändigtvis varje betydelse.</p>
{ai_note}
{source_notes}
<p>Källmaterialet och de skyddade bidragen till bearbetningen har licensen
Creative Commons Erkännande 4.0 Internationell (CC BY 4.0):
<a href="{DATA_LICENSE}">{DATA_LICENSE}</a>.</p>
<p>Om du delar bearbetningen, ange {esc(ADAPTER)} och källorna ovan, behåll relevanta
meddelanden, länka till licensen och ange dina ändringar. Begränsa inte andras
rättigheter enligt licensen. Hänvisningarna innebär inte att källornas utgivare
eller Amazon står bakom denna utgåva. Amazon och tillhörande varumärken, inklusive
Kindle, tillhör Amazon.com, Inc. eller dess närstående bolag.</p>
<h2>Historisk licenstext</h2>
<p>Den preliminära texten i LEXIN.zip anger att den gällde till och med augusti 2002.
Språkbanken anger nu CC BY 4.0 för själva zip-filen. Här följer den äldre texten som referens.</p>
<pre>{esc(license_text)}</pre>
</body>
</html>
""")
