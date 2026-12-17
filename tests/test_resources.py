import io
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from ordbok import resources


def xml(value):
    return io.BytesIO(value.encode())


def lmf(fields, content):
    lemma = "".join(f'<feat att="{key}" val="{value}"/>' for key, value in fields.items())
    return xml(f"<Lexicon><LexicalEntry><Lemma><FormRepresentation>{lemma}</FormRepresentation>"
               f"</Lemma>{content}</LexicalEntry></Lexicon>")


def fixture(extra="", plural="bilar"):
    lexin = xml(f"""<Dictionary><Lemma ID="1" Value="bil" Type="subst." Variant="2">
        <Inflection Form="best.f.sing.">bilen</Inflection>
        <Inflection Form="obest.f.pl.">{plural}</Inflection>
        <Index Value="bilen"/><Index Value="bilar"/>
        </Lemma>{extra}</Dictionary>""")
    forms = {"sg indef nom": "bil", "sg def nom": "bilen", "sg def gen": "bilens",
             "pl indef nom": "bilar", "pl indef gen": "bilars", "ci": "bils", "sms": "bil-"}
    word_forms = "".join(f'<WordForm><feat att="writtenForm" val="{word}"/>'
                         f'<feat att="msd" val="{tag}"/></WordForm>' for tag, word in forms.items())
    head = {"writtenForm": "bil", "partOfSpeech": "nn"}
    return resources.build(lexin, {
        "saldom": lmf(dict(head, lemgram="bil..nn.2", inherent="u"), word_forms),
        "kelly": lmf(dict(head, kellyID="558", cefr="1", gram="en", example="NO EXAMPLE"),
                     '<Sense><feat att="saldoSense" val="bil..1"/></Sense>'),
        "swefn": lmf({}, """<Sense id="swefn--Vehicle"><feat att="LU" val="bil..1"/>
            <feat att="definition" val="NO DEFINITION"/></Sense>
            <Sense id="swefn--Other"><feat att="LU" val="bil..2"/>
            <feat att="suggestionForLU" val="bil..1"/></Sense>"""),
        "konstruktikon": lmf({}, """<Sense id="konstruktikon--Test">
            <feat att="cee" val="bil..1"/><feat att="structure" val="[bil..1 NP]"/>
            <example>NO EXAMPLE</example></Sense>"""),
    })


def upgraded(word="bil 2", pos="subst.", witness="bilen"):
    return ET.fromstring(f"""<lemma-entry lexin4-id="1"><form>{word}</form>
            <pos>{pos}</pos><lookup>{witness}</lookup><lexeme><definition>fordon</definition>
            </lexeme></lemma-entry>""")


class ResourcesTests(unittest.TestCase):
    def test_exact_extra_forms_and_candidate_evidence_only(self):
        lemma = upgraded()
        lexeme = ET.tostring(lemma.find("lexeme"))
        occupied = ET.fromstring("<lemma-entry><form>bilars</form></lemma-entry>")
        data = ET.tostring(fixture())
        self.assertNotIn(b"NO EXAMPLE", data)
        self.assertNotIn(b"NO DEFINITION", data)
        self.assertNotIn(b"swefn--Other", data)
        for _ in range(2):
            resources.apply([lemma, occupied], io.BytesIO(data))
        self.assertEqual(lemma.get("kelly_cefr"), "A1")
        self.assertEqual(lemma.get("kelly_rank"), "558")
        self.assertEqual(lemma.get("saldo_gender"), "en")
        self.assertEqual([x.text for x in lemma.findall("lookup")], ["bilen", "bilens"])
        self.assertEqual(ET.tostring(lemma.find("lexeme")), lexeme)
        self.assertEqual([(x.get("ref"), x.get("status")) for x in lemma.findall("evidence")],
                         [("swefn--Vehicle", "candidate"), ("konstruktikon--Test", "candidate")])

    def test_ambiguous_or_incompatible_paradigms_only_enter_review(self):
        for root in (fixture('<Lemma ID="2" Value="bil" Type="subst."/>'), fixture(plural="biler")):
            self.assertIsNotNone(root.find("review"))
            self.assertIsNone(root.find("entry"))

    def test_rejects_stale_ids_wrong_pos_missing_witness_and_duplicate_ids(self):
        data = ET.tostring(fixture())
        for lemmas in ([upgraded(word="pil 2")], [upgraded(word="bil 1")], [upgraded(pos="verb")],
                       [upgraded(witness="pilen")], [upgraded(), upgraded()]):
            before = [ET.tostring(x) for x in lemmas]
            counts = resources.apply(lemmas, io.BytesIO(data))
            self.assertEqual(counts["rejected"], len(lemmas))
            self.assertEqual([ET.tostring(x) for x in lemmas], before)

    def test_verb_requires_matching_present_and_infinitive(self):
        slots = {"infinitiv": "läsa", "imperfekt": "läste"}
        forms = {"pres ind aktiv": {"läser"}, "inf aktiv": {"läsa"}, "pret ind aktiv": {"läste"},
                 "pres_part nom": {"läsande"}, "pres ind s-form": {"läses", "läs"},
                 "c": {"läs"}, "pret_part indef pl nom": {"lästa"}}
        witness, values = resources.matched_forms("vb", "läser", slots, forms)
        self.assertEqual(witness, "läsa")
        self.assertEqual(values, {"läser", "läsa", "läste", "läsande"})
        self.assertIsNone(resources.matched_forms("vb", "läste", slots, forms))

    def test_mismatched_cache_fails_without_redownload(self):
        with patch.object(resources, "CACHE", Path("data/sources")), patch("urllib.request.urlopen") as fetch:
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                resources.fetch({"filename": "resources-lock.json", "sha256": "0" * 64})
            fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
