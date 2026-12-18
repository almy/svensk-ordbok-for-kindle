"""Import article frequencies for source-attested expressions from 8 Sidor.

Run explicitly with the pinned corpus and prepared inventory; rendering reads
only the checked-in JSON. No sentences or other corpus text are published.
"""

from __future__ import annotations

import argparse
import bz2
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from ordbok import resources
from ordbok.collocations import ARCHIVE_HASH
from ordbok.expressions import ARGUMENTS, discover_expressions, phrase_key


def _lemgrams(value: str, pos: str) -> set[str]:
    return {
        match[1].replace("_", " ")
        for item in value.split("|")
        if (match := re.fullmatch(r"([^|:]+)\.\." + pos + r"\.\d+(?::\d+)?", item))
    }


def _candidate_starts(candidates: set[str]) -> dict[str, list[tuple[str, list[str]]]]:
    starts: dict[str, list[tuple[str, list[str]]]] = defaultdict(list)
    for phrase in sorted(candidates):
        words = phrase.split()
        if (len(words) >= 2 and all(word.isalpha() for word in words)
                and not (set(words) & ARGUMENTS)):
            starts[words[0]].append((phrase, words[1:]))
    return starts


def _particle_matches(verb: ET.Element, following: list[ET.Element]) -> bool:
    if len(following) != 1 or following[0].get("pos") not in {"PP", "AB", "PL"}:
        return True
    particle = following[0]
    return bool(verb.get("ref") and particle.get("deprel") == "PL"
                and particle.get("dephead") == verb.get("ref"))


def sentence_matches(
    sentence: ET.Element, candidates: set[str],
    *, starts: dict[str, list[tuple[str, list[str]]]] | None = None,
) -> tuple[set[str], set[str]]:
    """Prefer unique verb-MWE annotations; otherwise require adjacent evidence.

    The fallback uses an unambiguous active verb lemma and literal fixed words.
    Two-word prepositional tails must be dependency-labelled particles, avoiding
    such accidental combinations as 'kommer på måndag'. Longest matches win.
    """
    annotated, adjacent = set(), set()
    if starts is None:
        starts = _candidate_starts(candidates)
    tokens = [node for node in sentence.iter() if node.get("pos")]
    for index, verb in enumerate(tokens):
        if verb.get("pos") != "VB":
            continue
        lex = verb.get("lex", "")
        multiwords = _lemgrams(lex, "vbm")
        if multiwords:
            if len(multiwords) == 1:
                phrase = next(iter(multiwords))
                ref = verb.get("ref")
                linked = [
                    token for token in tokens[index + 1:]
                    if ref and any(
                        item.endswith(":" + ref) and phrase in _lemgrams(item, "vbm")
                        for item in token.get("lex", "").split("|")
                    )
                ]
                if len(linked) == len(phrase.split()) - 1 and _particle_matches(verb, linked):
                    matches = [phrase] if phrase in candidates else []
                    # SALDO sometimes annotates only the lexical core, e.g.
                    # ta_hand, while Lexin attests the fuller 'ta hand om'.
                    for candidate, tail in starts.get(phrase.split()[0], []):
                        if candidate.startswith(phrase + " "):
                            following = tokens[index + 1:index + 1 + len(tail)]
                            if [phrase_key(token.text or "") for token in following] == tail:
                                matches.append(candidate)
                    if matches:
                        annotated.add(max(matches, key=lambda value: (len(value.split()), value)))
            continue
        lemmas = _lemgrams(lex, "vb")
        if len(lemmas) != 1:
            continue
        lemma = next(iter(lemmas))
        if not (verb.get("msd", "").endswith(".AKT")
                or (lemma.endswith("s") and verb.get("msd", "").endswith(".SFO"))):
            continue
        matches = []
        for phrase, tail in starts.get(lemma, []):
            following = tokens[index + 1:index + 1 + len(tail)]
            if len(following) != len(tail):
                continue
            if [phrase_key(token.text or "") for token in following] != tail:
                continue
            if any(_lemgrams(token.get("lex", ""), "vbm") for token in following):
                continue
            if not _particle_matches(verb, following):
                continue
            matches.append(phrase)
        if matches:
            adjacent.add(max(matches, key=lambda phrase: (len(phrase.split()), phrase)))
    return annotated, adjacent


def extract(path: Path, inventory: Path) -> dict:
    resources.verify(path, ARCHIVE_HASH)
    lemmas = list(ET.parse(inventory).iter("lemma-entry"))
    candidates = {
        phrase_key(expression.phrase)
        for expressions in discover_expressions(lemmas, frequencies={}).values()
        for expression in expressions
    }
    article_hits: dict[str, set[str]] = defaultdict(set)
    annotated_hits: dict[str, set[str]] = defaultdict(set)
    adjacent_hits: dict[str, set[str]] = defaultdict(set)
    starts = _candidate_starts(candidates)
    annotated_article, adjacent_article = set(), set()
    article_ids = set()
    metrics = Counter()
    # The archive is sentence-scrambled: repeated <text> blocks with the same
    # URL belong to one article, not independent frequency observations.
    with bz2.open(path) as stream:
        events = ET.iterparse(stream, events=("start", "end"))
        stack = []
        for event, node in events:
            if event == "start":
                stack.append(node)
                continue
            if node.tag == "sentence":
                annotated, adjacent = sentence_matches(node, candidates, starts=starts)
                annotated_article.update(annotated)
                adjacent_article.update(adjacent)
                metrics["sentences"] += 1
                metrics["tokens"] += sum(bool(token.get("pos")) for token in node.iter())
                node.clear()
            elif node.tag == "text":
                article_id = node.get("url") or node.get("_id") or str(metrics["text_blocks"])
                article_ids.add(article_id)
                for phrase in annotated_article | adjacent_article:
                    article_hits[phrase].add(article_id)
                for phrase in annotated_article:
                    annotated_hits[phrase].add(article_id)
                for phrase in adjacent_article:
                    adjacent_hits[phrase].add(article_id)
                annotated_article.clear()
                adjacent_article.clear()
                metrics["text_blocks"] += 1
                node.clear()
                if len(stack) > 1:
                    stack[-2].remove(node)
            stack.pop()
    metrics["articles"] = len(article_ids)
    metrics["candidates"] = len(candidates)
    metrics["matched_phrases"] = len(article_hits)
    return {
        "schema_version": 1,
        "source": "https://doi.org/10.23695/f6ds-f045",
        "credit": "Språkbanken, Göteborgs universitet; 8 Sidor",
        "license": "CC-BY-4.0",
        "sha256": ARCHIVE_HASH,
        "inventory_sha256": hashlib.sha256(inventory.read_bytes()).hexdigest(),
        "candidates_sha256": hashlib.sha256(
            ("\n".join(sorted(candidates)) + "\n").encode("utf-8")
        ).hexdigest(),
        "method": "Distinct article URLs across scrambled text blocks; unique linked VB vbm "
                  "annotation (optionally extended by a literal adjacent tail) preferred; otherwise longest "
                  "adjacent active verb lemma + literal tail, with dependency-checked particles. "
                  "Counts are automatic expression-level evidence, not sense frequencies.",
        "metrics": dict(metrics),
        "by_phrase": {
            phrase: {"articles": len(hits), "annotated": len(annotated_hits[phrase]),
                     "adjacent": len(adjacent_hits[phrase])}
            for phrase, hits in sorted(article_hits.items())
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = extract(args.source, args.inventory)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                           encoding="utf-8")
    print(json.dumps(result["metrics"], sort_keys=True))


if __name__ == "__main__":
    main()
