'Shared dictionary constants and normalization patterns.'

from __future__ import annotations
import re



KINDLE_NS = "https://kindlegen.s3.amazonaws.com/AmazonKindlePublishingGuidelines.pdf"

LOOKUP_INDEX = "swedish"

ADAPTER = "Ali Myftiu"

DATA_LICENSE = "https://creativecommons.org/licenses/by/4.0/"

SOURCE_HASH_VERSION = "lexical-evidence-v2-strip-caret-filter-phrases"

HOMOGRAPH_RE = re.compile(r"^(?P<headword>.*?)(?:\s+(?P<number>\d+))?$")

TRAILING_PAREN_RE = re.compile(r"\s+\([^)]*\)$")

OPTIONAL_GROUP_RE = re.compile(r"^(.*)\(([A-Za-zÅÄÖåäöéÉàÀ]+)\)(.*)$")

SKIP_INFLECTIONS = {"el", "el.", "eller", "en", "ett", "den", "det"}

INFLECTION_LABELS = {
    "även", "vard.", "komp.", "komparativ", "superlativ", "sing.", "plur.", "pl.",
    "best.", "obest.", "inf.", "imp.", "imperf.", "pres.", "sup.", "perf.", "part.",
    "singular", "plural", "infinitiv", "imperativ", "preteritum", "supinum",
    "presens", "perfekt", "particip", "oböjligt",
}

FREQUENCY_RANKING_RE = re.compile(
    r"\b(?:oftast|vanligast\w*|vanligare|mindre vanlig\w*|mer sällan|oftare|"
    r"främst\w*|i första hand|huvudbetydelse\w*|grundbetydelse\w*|"
    r"(?:mest |den )?grundläggande betydelse\w*|mest grundläggande|"
    r"mest (?:använd\w*|förekommande|brukad\w*)|mest frekvent\w*|mest vanlig\w*|"
    r"frekventast\w*|den primära|primär betydelse|betyder ofta)\b",
    re.IGNORECASE,
)

INITIAL_TRANSLATION = str.maketrans({"à": "a", "á": "a", "â": "a", "è": "e", "é": "e", "ê": "e"})

SWEDISH_SORT_TRANSLATION = str.maketrans({
    "à": "a",
    "á": "a",
    "â": "a",
    "è": "e",
    "é": "e",
    "ê": "e",
    "å": "{",
    "ä": "|",
    "ö": "}",
})
