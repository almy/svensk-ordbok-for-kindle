"""Compare a word in a supplied Swedish sentence with the local dictionary, offline."""

from __future__ import annotations

import argparse
import re
import unicodedata
from pathlib import Path

from ordbok import enrichment
from ordbok import transform


WEAK = {"den", "det", "ett", "en", "jag", "vi", "du", "han", "hon", "de", "i", "och", "för", "med", "till", "på", "av"}


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:-[^\W_]+)*", unicodedata.normalize("NFC", text.casefold()))


def matches(tokens: list[str], phrase: list[str]) -> list[int]:
    return [i for i in range(len(tokens) - len(phrase) + 1) if tokens[i:i + len(phrase)] == phrase]


def suggest(rows: list[dict], sentence: str, lookup: str) -> list[tuple[int, dict, list[str]]]:
    tokens = words(sentence)
    selected = words(lookup)
    if not selected or not matches(tokens, selected):
        raise ValueError("Markera ett ord eller en följd av ord i meningen.")
    options = []
    chosen = " ".join(selected)
    for row in rows:
        entry = row["entry"]
        if entry["part_of_speech"].startswith("se "):
            continue
        forms = [*transform.headword_variants(entry["headword"]), *row["accepted_inflections"]]
        found = [f for f in forms if chosen in f.casefold() and matches(words(f), selected) and matches(tokens, words(f))]
        if not found:
            continue
        phrase = max(found, key=lambda f: len(words(f)))
        length = len(words(phrase))
        evidence = row["lexical_evidence"]
        cue = evidence.get("cue", "").partition("→")[0]
        references = [cue, *evidence["examples"]]
        clues = set()
        for position in matches(tokens, words(phrase)):
            before = tokens[max(0, position - 4):position]
            after = tokens[position + length:position + length + 4]
            for example in references:
                sample = words(example)
                for form in forms:
                    pattern = words(form)
                    for i in matches(sample, pattern):
                        left, right = sample[:i], sample[i + len(pattern):]
                        for side, context in ((left[::-1], before[::-1]), (right, after)):
                            for a, b in zip(side, context):
                                if a != b:
                                    break
                                if a not in WEAK:
                                    clues.add(a)
            if "någon med" in cue and len(after) > 1 and after[1] == "med" and after[0] in {
                    "mig", "dig", "honom", "henne", "oss", "er", "dem"}:
                clues.add("någon med")
            if entry["headword"] == "ju":
                comparative = "desto" in tokens[position + 1:] or "dess" in tokens[position + 1:]
                if comparative and "desto" in evidence.get("cue", ""):
                    clues.add("ju … desto")
            if entry["headword"] == "väl" and "bekräftelse" in evidence.get("cue", ""):
                if sentence.rstrip().endswith("?") and not after and before:
                    clues.add("väl?")
        options.append((length, row, sorted(clues)))
    return sorted(options, key=lambda item: (len(item[2]), item[0]), reverse=True)


def explain(rows: list[dict], sentence: str, lookup: str) -> str:
    options = suggest(rows, sentence, lookup)
    if not options:
        return "Ingen träff i ordlistan."
    best = options[0]
    specific = bool(best[2]) and (len(options) == 1 or len(best[2]) > len(options[1][2]))
    lines = ["Möjlig tolkning utifrån ord i närheten:" if specific else "Ingen säker tolkning. Jämför betydelserna:"]
    for i, (_, row, clues) in enumerate(options):
        evidence = row["lexical_evidence"]
        gloss = evidence.get("cue") or evidence["definition"] or evidence["usage"]
        if not gloss:
            continue
        if specific and i == 1:
            lines.append("Andra träffar:")
        entry = row["entry"]
        lines.append(f"{entry['headword']} ({entry['part_of_speech']}): {gloss}")
        if clues:
            lines.append("  Ledtrådar: " + ", ".join(clues))
        if evidence.get("comparisons"):
            lines.append("  " + evidence["comparisons"][0])
        elif evidence.get("examples"):
            lines.append("  " + evidence["examples"][0])
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lookup")
    parser.add_argument("sentence", nargs="?", help="If omitted, enter the sentence at the prompt")
    parser.add_argument("--catalog", type=Path, default=Path("build/catalog-v4.jsonl"))
    args = parser.parse_args()
    try:
        print(explain(enrichment.read_jsonl(args.catalog), args.sentence or input("Mening: "), args.lookup))
    except (ValueError, OSError) as error:
        parser.error(str(error))
