"""Convert LEXIN XML into Kindle dictionary XHTML."""

from __future__ import annotations
import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from ordbok.transform_common import (
    KINDLE_NS, LOOKUP_INDEX, ADAPTER, DATA_LICENSE, SOURCE_HASH_VERSION, HOMOGRAPH_RE,
    TRAILING_PAREN_RE, OPTIONAL_GROUP_RE, SKIP_INFLECTIONS, INFLECTION_LABELS,
    FREQUENCY_RANKING_RE, INITIAL_TRANSLATION, SWEDISH_SORT_TRANSLATION,
)
from ordbok.lexical import (
    esc, attr, text, child_text, strip_lexin_markup, example_key, strip_dirty_punctuation,
    unique, split_headword, headword_variants, lookup_form, compound_prefix,
    expand_optional_group, splice_inflection_fragment, clean_inflection_token, verb_phrase_tail,
    _inflection_tokens, inflection_forms, lemma_summary, compound_field_headword,
    is_compound_headword_field, compound_field_inflections, _GeneratedCompound, reader_lemma,
    compound_final_lemma, inherited_compound_inflections, compound_decomposition,
    _compound_entry, build_compound_lemmas, IDIOM_GLOSS_RE, load_lexin_english_idiom_glosses,
    build_idiom_lemmas, entry_initial, swedish_sort_key, load_overlay, lemma_source_hash,
    lexical_groups, prepared_lemmas,
)
from ordbok.rendering import (
    _unranked, _new_example, _comparison, render_learner_sense, CONSTRUCTION_WORDS,
    CONSTRUCTION_RE, _constructions, _sense_guide, render_entry, ILLUSTRATION_RE, render_lexeme,
    DICTIONARY_CSS, document_header, DOCUMENT_FOOTER, render_dictionary,
    render_dictionary_files, render_opf, NCX_DOCUMENT, container_xml, write_epub,
    render_copyright,
)
from ordbok.pronunciation import (
    LEXIN_VOWELS, LEXIN_ORDINALS, LEXIN_CONSONANTS, LEXIN_VOWEL_IPA,
    LEXIN_SPECIAL_CONSONANT_IPA, lexin_to_ipa, decode_word_stress,
    VALENCY_MULTI_WORD_REPLACEMENTS, decode_valency,
)
from ordbok.alignment import (
    load_lexin_english_glosses, _alignment_text, _gloss_key, align_lexin_english_glosses,
    resolve_english_glosses,
)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", default="lexin_utf8.xml", help="LEXIN XML source file")
    parser.add_argument("-o", "--output", help="write XHTML to this file instead of stdout")
    parser.add_argument("--copyright", action="store_true", help="render a copyright page from source text")
    parser.add_argument("--overlay", type=Path, help="approved enrichment overlay")
    parser.add_argument("--source-lock", type=Path, help="source lock used for front matter")
    parser.add_argument("--split-dir", type=Path, help="write initial-split XHTML files here")
    parser.add_argument("--opf", type=Path, help="write an OPF for split files")
    parser.add_argument("--epub", type=Path, help="package the split files and OPF into this EPUB")
    parser.add_argument("--max-bytes", type=int, default=5_000_000)
    parser.add_argument("--english-lexin", type=Path, help="Lexin English edition XML (swe_eng.xml) for gloss-en lines")
    parser.add_argument("--english-alignment-report", type=Path, help="write verified English alignment counts as JSON")
    return parser.parse_args(argv)

def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    output = Path(args.output) if args.output else None
    english_idioms = load_lexin_english_idiom_glosses(args.english_lexin)

    if args.split_dir:
        lemmas = list(ET.parse(args.source).getroot().iter("lemma-entry"))
        english_glosses = align_lexin_english_glosses(lemmas, args.english_lexin, args.english_alignment_report)
        paths = render_dictionary_files(lemmas, args.split_dir, args.overlay, args.max_bytes, english_glosses, english_idioms)
        if args.opf:
            with args.opf.open("w", encoding="utf-8", newline="\n") as out:
                render_opf(paths, out)
        if args.epub:
            if not args.opf:
                raise ValueError("--epub requires --opf")
            write_epub(paths, args.opf, args.epub)
    elif output:
        with output.open("w", encoding="utf-8", newline="\n") as out:
            if args.copyright:
                render_copyright(Path(args.source), out, args.source_lock, args.overlay)
            else:
                lemmas = list(ET.parse(args.source).getroot().iter("lemma-entry"))
                english_glosses = align_lexin_english_glosses(lemmas, args.english_lexin, args.english_alignment_report)
                render_dictionary(lemmas, out, args.overlay, english_glosses, english_idioms)
    elif args.copyright:
        render_copyright(Path(args.source), sys.stdout, args.source_lock, args.overlay)
    else:
        lemmas = list(ET.parse(args.source).getroot().iter("lemma-entry"))
        english_glosses = align_lexin_english_glosses(lemmas, args.english_lexin, args.english_alignment_report)
        render_dictionary(lemmas, sys.stdout, args.overlay, english_glosses, english_idioms)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
