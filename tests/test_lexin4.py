import io
import json
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from ordbok import lexin4
from ordbok import transform


def source(records):
    return io.BytesIO(f"<Dictionary><Article>{records}</Article></Dictionary>".encode())


class Lexin4Tests(unittest.TestCase):
    def test_reordered_senses_preserve_legacy_evidence_and_append_only_new_meanings(self):
        old = ET.fromstring("""<lemma-entry><form>lång</form><inflection>långt långa</inflection>
            <pos>adj.</pos>
            <lexeme><definition>med en viss längd</definition><example>två meter lång</example>
                <compound>lång~film -en</compound></lexeme>
            <lexeme><definition>som varar länge</definition><idiom>i längden ("med tiden")</idiom></lexeme>
            </lemma-entry>""")
        before = ET.tostring(old)
        data = source("""<Lemma ID="400" LemmaID="1" Value="lång" Type="adj.">
            <Inflection Form="komparativ">långa, längre</Inflection>
            <Inflection Form="superlativ">längst</Inflection>
            <Index Value="längsta"/><Index Value="långfilm"/>
            <Lexeme LexemeID="9"><Definition>som varar länge</Definition>
                <Example>en lång kväll</Example><Idiom>i längden<Definition>med tiden</Definition></Idiom>
                <Cycle CycleID="10"><Definition>utdragen</Definition><Example>en lång debatt</Example></Cycle>
            </Lexeme>
            <Lexeme LexemeID="7"><Definition>med en viss längd</Definition>
                <Example>Två meter lång.</Example><Example>tre meter lång</Example>
                <Compound>lång|film</Compound><Index Value="film"/></Lexeme>
            </Lemma>""")
        result, = lexin4.upgrade([old], data)
        self.assertEqual(before, ET.tostring(old))
        self.assertEqual(result.get("legacy-hash"), transform.lemma_source_hash(old))
        self.assertEqual(result.get("legacy-sense-count"), "2")
        self.assertEqual(result.get("lexin4-id"), "400")
        self.assertEqual(result.findtext("inflection"), "långt långa")
        self.assertEqual([x.text for x in result.findall("lookup")], ["långa", "längre", "längst", "längsta"])
        first, second, third = result.findall("lexeme")
        self.assertEqual([x.get("lexin4-id") for x in (first, second, third)], ["7", "9", "10"])
        self.assertEqual([x.text for x in first.findall("example")], ["två meter lång", "tre meter lång"])
        self.assertEqual(second.findtext("example"), "en lång kväll")
        self.assertEqual(third.findtext("definition"), "utdragen")
        for builder in (transform.build_compound_lemmas, lambda items: transform.build_idiom_lemmas(items)[0]):
            self.assertEqual([transform.lemma_source_hash(x) for x in builder([old])],
                             [transform.lemma_source_hash(x) for x in builder([result])])

    def test_changed_definition_needs_unique_evidence_not_same_position(self):
        old = ET.fromstring("""<lemma-entry><form>bank 2</form><pos>subst.</pos>
            <lexeme><definition>förråd</definition><compound>blod~bank</compound></lexeme>
            <lexeme><definition>penninginstitut</definition></lexeme></lemma-entry>""")
        data = source("""<Lemma Value="bank" Type="subst." Variant="2">
            <Inflection>banker</Inflection>
            <Index Value="bankers"/><Index Value="bankarnas"/>
            <Lexeme><Definition ID="18">finansiellt företag</Definition><Example>inte verifierat</Example></Lexeme>
            <Lexeme><Definition ID="22">förvaringsplats</Definition><Compound>blod|bank</Compound>
                <Example>en blodbank</Example></Lexeme>
            </Lemma>""")
        with patch.object(Path, "write_text") as write:
            result, = lexin4.upgrade([old], data, Path("migration.json"))
        report = json.loads(write.call_args.args[0])
        self.assertEqual(report["matched_senses"], 1)
        self.assertEqual(report["conflicts"][0]["sense_id"], "18")
        first, second = result.findall("lexeme")
        self.assertEqual(first.findtext("definition"), "förråd")
        self.assertEqual(first.findtext("lexin4-definition"), "förvaringsplats")
        self.assertEqual(first.findtext("example"), "en blodbank")
        self.assertIsNone(second.find("example"))
        self.assertIn("bankers", [x.text for x in result.findall("lookup")])
        self.assertNotIn("bankarnas", [x.text for x in result.findall("lookup")])

    def test_rejects_ambiguous_links_and_conflicting_homographs(self):
        old = ET.fromstring("""<lemma-entry><form>skär 2</form><pos>subst.</pos>
            <lexeme><definition>ö</definition></lexeme></lemma-entry>""")
        data = source("""<Lemma Value="skär" Type="subst." Variant="1">
            <Lexeme><Definition>ö</Definition><Example>fel homograf</Example></Lexeme></Lemma>
            <Lemma Value="skär" Type="subst." Variant="2">
            <Lexeme><Definition>ö</Definition><Example>osäker</Example></Lexeme>
            <Lexeme><Definition>ö</Definition></Lexeme></Lemma>
            <Lemma Value="skär" Type="adj." Variant="3">
            <Lexeme><Definition>rosa</Definition></Lexeme></Lemma>""")
        unchanged, adjective = lexin4.upgrade([old], data)
        self.assertEqual(ET.tostring(unchanged), ET.tostring(old))
        self.assertIsNot(unchanged, old)
        self.assertEqual(adjective.findtext("form"), "skär 3")
        self.assertEqual(adjective.findtext("pos"), "adj.")

    def test_verb_definition_alignment_uses_attested_unambiguous_present_tense(self):
        old = ET.fromstring("""<lemma-entry><form>skriver</form><pos>verb</pos>
            <lexeme><definition>formulera i skrift</definition></lexeme></lemma-entry>""")
        data = source("""<Lemma Value="formulerar" Type="verb">
            <Inflection Form="infinitiv">formulera</Inflection>
            <Lexeme><Definition>uttrycker</Definition></Lexeme></Lemma>
            <Lemma Value="skriver" Type="verb">
            <Lexeme><Definition>tecknar bokstäver</Definition><Example>hon skriver sitt namn</Example></Lexeme>
            <Lexeme><Definition>formulerar i skrift</Definition><Example>han skriver en bok</Example></Lexeme>
            </Lemma>""")
        result, _ = lexin4.upgrade([old], data)
        first, second = result.findall("lexeme")
        self.assertEqual(first.findtext("definition"), "formulera i skrift")
        self.assertEqual(first.findtext("example"), "han skriver en bok")
        self.assertEqual(second.findtext("example"), "hon skriver sitt namn")

    def test_passives_require_a_compatible_direct_index_and_preserve_phrases(self):
        data = source("""<Lemma Value="skriver" Type="verb">
            <Inflection Form="imperfekt">skrev</Inflection><Inflection Form="imperativ">skriv</Inflection>
            <Inflection Form="supinum">skrivit</Inflection><Inflection Form="perf.part.">skriven</Inflection>
            <Index Value="skrivs"/><Index Value="skrevs"/><Index Value="skrivens"/>
            <Lexeme><Definition>formar ord</Definition><Graminfo>ngn skriver ngt</Graminfo>
            <Index Value="skrivits"/></Lexeme></Lemma>
            <Lemma Value="skriver av" Type="verb">
            <Inflection Form="imperfekt">skrev av</Inflection><Index Value="skrev" Type="prefix"/>
            <Index Value="skriver"/><Lexeme><Definition>kopierar</Definition></Lexeme></Lemma>
            <Lemma Value="sover" Type="verb">
            <Inflection Form="imperativ">sov</Inflection><Index Value="sovs"/>
            <Lexeme><Definition>vilar</Definition><Graminfo>ngn sover</Graminfo></Lexeme></Lemma>""")
        verb, phrase, intransitive = lexin4.upgrade([], data)
        self.assertEqual({x.text for x in verb.findall("lookup")}, {"skrev", "skriv", "skrivit", "skriven", "skrivs", "skrevs"})
        self.assertEqual(verb.findtext("lexeme/construction"), "ngn skriver ngt")
        self.assertEqual([x.text for x in phrase.findall("lookup")], ["skrev av"])
        self.assertEqual([x.text for x in intransitive.findall("lookup")], ["sov"])
        self.assertIsNone(phrase.find("inflection"))

    def test_new_entry_requires_a_definition_and_preserves_structured_idioms(self):
        data = source("""<Lemma ID="1" Value="sjuk|hus" Type="subst.">
            <Phonetic>²ʃụ:khu:s</Phonetic>
            <Inflection Form="best.f.sing.">sjukhuset</Inflection><Inflection>–</Inflection>
            <Index Value="sjukhusets"/><Index Value="sjukhuss"/><Index Value="hus"/>
            <Lexeme><Definition ID="5">en vårdinrättning</Definition>
            <Idiom>ligga på sjukhus<Definition>få sjukhusvård</Definition></Idiom></Lexeme></Lemma>
            <Lemma Value="kom" Type="verb"><Reference Type="see" Value="kommer"/></Lemma>
            <Lemma Value="tom" Type="adj."><Lexeme><Definition>–</Definition>
            <Idiom>tom på ord<Definition>saknar ord</Definition></Idiom></Lexeme></Lemma>""")
        item, = lexin4.upgrade([], data)
        self.assertEqual(item.findtext("form"), "sjukhus")
        self.assertEqual(item.findtext("pronunciation"), "2$U:khu:s")
        self.assertEqual([x.text for x in item.findall("lookup")], ["sjukhuset", "sjukhusets"])
        self.assertEqual(item.find("lexeme").get("lexin4-id"), "5")
        self.assertEqual(item.findtext("lexeme/idiom"), 'ligga på sjukhus ("få sjukhusvård")')
