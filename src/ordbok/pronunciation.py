'LEXIN pronunciation, stress, and valency decoding.'

from __future__ import annotations
import re



LEXIN_VOWELS = "aeiouyåäö"

LEXIN_ORDINALS = {1: "första", 2: "andra", 3: "tredje", 4: "fjärde", 5: "femte", 6: "sjätte", 7: "sjunde", 8: "åttonde"}

LEXIN_CONSONANTS = set("bdfghjklmnprstv")

LEXIN_VOWEL_IPA = {
    "a": ("a", "ɑː"), "e": ("ɛ", "eː"), "i": ("ɪ", "iː"), "o": ("ɔ", "oː"),
    "u": ("ɵ", "ʉː"), "y": ("ʏ", "yː"), "å": ("ɔ", "oː"), "ä": ("ɛ", "ɛː"), "ö": ("œ", "øː"),
}

LEXIN_SPECIAL_CONSONANT_IPA = {"c": "ɕ", "$": "ɧ", "@": "ŋ"}

def lexin_to_ipa(pronunciation: str) -> str:
    """Transliterates Lexin's phonetic transcription into approximate broad
    IPA using its documented key (leading "2" = grave/accent-2, uppercase
    vowel = stressed syllable) plus standard Swedish vowel-phoneme values.
    This is a broad approximation, not a verified narrow transcription:
    Swedish tonal word accent has no single IPA symbol, so accent 2 is
    approximated as primary stress on the stressed syllable plus secondary
    stress on the syllable after it (the conventional simplification), and
    the stress mark is placed directly before the stressed vowel rather than
    at the (harder to determine) true syllable onset."""
    if not pronunciation:
        return ""
    grave = pronunciation.startswith("2")
    body = pronunciation[1:] if grave else pronunciation

    stressed_index = next((i for i, ch in enumerate(body) if ch.isupper() and ch.lower() in LEXIN_VOWEL_IPA), None)
    secondary_index = None
    if grave and stressed_index is not None:
        secondary_index = next((i for i in range(stressed_index + 1, len(body)) if body[i].lower() in LEXIN_VOWEL_IPA), None)

    out: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        lower = char.lower()
        if index == stressed_index:
            out.append("ˈ")
        elif index == secondary_index:
            out.append("ˌ")
        if lower in LEXIN_VOWEL_IPA:
            long = index + 1 < len(body) and body[index + 1] == ":"
            out.append(LEXIN_VOWEL_IPA[lower][1 if long else 0])
            index += 2 if long else 1
            continue
        if char in LEXIN_SPECIAL_CONSONANT_IPA:
            out.append(LEXIN_SPECIAL_CONSONANT_IPA[char])
        elif lower in LEXIN_CONSONANTS:
            out.append(lower)
        elif char in "()":
            out.append(char)
        if body[index + 1:index + 2] == ":" and (char in LEXIN_SPECIAL_CONSONANT_IPA or lower in LEXIN_CONSONANTS):
            out.append("ː")
            index += 1
        index += 1
    return "/" + "".join(out) + "/"

def decode_word_stress(pronunciation: str) -> str:
    """Deterministically decodes Lexin's own phonetic transcription (documented
    in Arnling Bååth & Åberg, "Building a Swedish rhyme dictionary", 2006,
    appendix B) into a plain-Swedish stress note. A leading "2" marks grave
    accent; the stressed syllable's vowel is capitalized. Monosyllabic words
    and words with no marked stress or with default (acute, first-syllable)
    stress are left unannotated - not worth flagging, same restraint the
    AI-authored hints aimed for, but reliable and with full coverage instead
    of the ~45% the model produced."""
    grave = pronunciation.startswith("2")
    body = pronunciation[1:] if grave else pronunciation
    vowel_positions = [char for char in body if char.lower() in LEXIN_VOWELS]
    if len(vowel_positions) < 2:
        return ""
    stressed = next((index for index, char in enumerate(vowel_positions, 1) if char.isupper()), None)
    if stressed is None or (not grave and stressed == 1):
        return ""
    syllable = "sista" if stressed == len(vowel_positions) else LEXIN_ORDINALS.get(stressed, f"{stressed}:e")
    if grave:
        return f"Ordet har grav accent, med betoning på {syllable} stavelsen."
    return f"Betoningen ligger på {syllable} stavelsen."

VALENCY_MULTI_WORD_REPLACEMENTS = [
    (re.compile(r"\bSATS\b", re.IGNORECASE), "en bisats"),
    (re.compile(r"\bINF\b", re.IGNORECASE), "en infinitiv"),
    (re.compile(r"\bPRED\b", re.IGNORECASE), "ett predikativ"),
    (re.compile(r"\bPLATS\b", re.IGNORECASE), "en plats"),
    (re.compile(r"\bRIKTNING\b", re.IGNORECASE), "en riktning"),
    (re.compile(r"\bSÄTT\b", re.IGNORECASE), "ett sätt"),
    (re.compile(r"\bTID\b", re.IGNORECASE), "en tidsangivelse"),
    (re.compile(r"\bSUMMA\b", re.IGNORECASE), "ett mått"),
    (re.compile(r"\bSUP\b", re.IGNORECASE), "supinum"),
    (re.compile(r"\bTIDPUNKT\b"), "en tidpunkt"),
    (re.compile(r"\bFRÅGESATS\b"), "en frågesats"),
    (re.compile(r"\bMÅTT\b"), "ett mått"),
]

def decode_valency(valency: str, headword: str) -> str:
    """Deterministically decodes Lexin's verb valency notation (documented at
    spraakbanken.gu.se/lexin/valens_lexikon.html and lexin.nada.kth.se/lexin/
    about_word_parts_se.html) into plain Swedish. "&" stands for the headword
    itself; A/B/C are person placeholders and x/y/z thing placeholders (later
    letters used to disambiguate a second/third referent from the first);
    SATS/S is a clause and INF an infinitive. "/" reads as alternatives and
    ";" separates whole alternative patterns."""
    text_value = valency.replace("&amp;", "&")
    text_value = re.sub(r"\s*\+\s*", " + ", text_value)
    has_person = re.search(r"\bA\b", text_value, re.IGNORECASE) is not None
    has_thing = re.search(r"\bx\b", text_value) is not None
    for pattern, replacement in VALENCY_MULTI_WORD_REPLACEMENTS:
        text_value = pattern.sub(replacement, text_value)
    text_value = re.sub(r"\bB\b", "någon annan" if has_person else "någon", text_value, flags=re.IGNORECASE)
    text_value = re.sub(r"\bA\b", "någon", text_value, flags=re.IGNORECASE)
    text_value = re.sub(r"\bC\b", "en tredje person", text_value)
    text_value = re.sub(r"\by\b", "något annat" if has_thing else "något", text_value)
    text_value = re.sub(r"\bx\b", "något", text_value)
    text_value = re.sub(r"\bz\b", "ett tredje ting", text_value)
    text_value = re.sub(r"\bS\b", "en bisats", text_value)
    text_value = text_value.replace("&", headword)
    text_value = text_value.replace("/", " eller ")
    text_value = text_value.replace(";", ",")
    return re.sub(r"\s+", " ", text_value).strip()
