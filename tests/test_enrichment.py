import io
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from ordbok import providers as codex_batch
from ordbok import enrichment
from scripts import package_preview
from ordbok import transform
from ordbok.enrichment import report_status


LEXIN = """<dictionary><lemma-entry><form>hand</form><inflection>handen händer</inflection><pos>subst.</pos><lexeme><definition>kroppsdel</definition></lexeme></lemma-entry></dictionary>"""

POLYSEMOUS_LEXIN = """<dictionary>
<lemma-entry><form>fin</form><inflection>fint fina</inflection><pos>adj.</pos>
<lexeme><definition>vacker</definition><definition_comm>motsats ^ful^</definition_comm></lexeme>
<lexeme><definition>av hög kvalitet</definition></lexeme>
</lemma-entry>
<lemma-entry><form>abborre</form><inflection>abborren abborrar</inflection><pos>subst.</pos>
<lexeme><definition>en vanlig svensk insjöfisk med taggiga fenor</definition></lexeme>
</lemma-entry>
<lemma-entry><form>glad</form><pronunciation>2glA:d</pronunciation><inflection>glatt glada</inflection><pos>adj.</pos>
<lexeme><definition>lycklig</definition></lexeme>
</lemma-entry>
<lemma-entry><form>kopp</form><inflection>koppen koppar</inflection><pos>subst.</pos>
<lexeme><definition>ett litet kärl som man dricker ur</definition><compound>kaffekopp</compound></lexeme>
</lemma-entry>
</dictionary>"""


def full_request(**overrides):
    request = {
        "entry": {"headword": "fin", "homograph": "", "part_of_speech": "adj.", "source_kind": "lexin", "source_hash": "a" * 64},
        "sense_id": "lexin-1",
        "depth": "full",
        "sense_count": 2,
        "is_primary_sense": True,
        "accepted_inflections": ["fint", "fina"],
    }
    request.update(overrides)
    return request


def full_content(**overrides):
    content = {
        "expanded_definition": "Något som är vackert eller trevligt att se på.",
        "example": "Hon har en fin trädgård.",
        "nuances": [{"word": "vacker", "difference": "starkare och mer formellt"}, {"word": "snygg", "difference": "vardagligt, ofta om utseende"}],
        "example_contrast": "Huset är vackert men trädgården är bara fin.",
        "usage_note": "Används ofta om något litet och prydligt.",
        "entry_overview": "Fin kan beskriva utseende eller kvalitet.",
        "contrasts": ["ful"],
        "collocations": ["en fin dag"],
        "register": "",
    }
    content.update(overrides)
    return content


class CatalogTests(unittest.TestCase):
    def catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "lexin.xml"
            source.write_text(POLYSEMOUS_LEXIN, encoding="utf-8")
            return enrichment.catalog_lexin(source)

    def test_polysemous_entries_get_full_depth_and_entry_evidence(self):
        rows = {(row["entry"]["headword"], row["sense_id"]): row for row in self.catalog()}
        primary = rows[("fin", "lexin-1")]
        self.assertEqual(primary["depth"], "full")
        self.assertEqual(primary["sense_count"], 2)
        self.assertTrue(primary["is_primary_sense"])
        self.assertEqual(primary["entry_evidence"]["motsats"], ["ful"])
        self.assertEqual(
            primary["entry_evidence"]["sense_definitions"],
            [{"sense_id": "lexin-1", "definition": "vacker"}, {"sense_id": "lexin-2", "definition": "av hög kvalitet"}],
        )
        secondary = rows[("fin", "lexin-2")]
        self.assertEqual(secondary["depth"], "full")
        self.assertFalse(secondary["is_primary_sense"])

    def test_plain_monosemous_lexin_entries_get_full_depth(self):
        rows = {(row["entry"]["headword"], row["sense_id"]): row for row in self.catalog()}
        row = rows[("abborre", "lexin-1")]
        self.assertEqual(row["depth"], "full")
        self.assertNotIn("entry_evidence", row)

    def test_compounds_always_get_basic_depth(self):
        rows = {(row["entry"]["headword"], row["sense_id"]): row for row in self.catalog()}
        row = rows[("kaffekopp", "compound-1")]
        self.assertEqual(row["depth"], "basic")
        self.assertNotIn("entry_evidence", row)

    def test_idiom_entries_are_additive_and_dont_perturb_unrelated_request_ids(self):
        trumma_entry = """<lemma-entry><form>trumma</form><inflection>trumman trummor</inflection><pos>subst.</pos>
        <lexeme><definition>musikinstrument</definition></lexeme>
        </lemma-entry>
        """
        one_entry = f"<dictionary>{trumma_entry}</dictionary>"
        two_entries = (
            f"<dictionary>{trumma_entry}"
            '<lemma-entry><form>hink</form><inflection>hinken hinkar</inflection><pos>subst.</pos>'
            '<lexeme><definition>kärl</definition><idiom>sparka hinken ("dö")</idiom></lexeme>'
            "</lemma-entry></dictionary>"
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path_a = root / "a.xml"; path_a.write_text(one_entry, encoding="utf-8")
            path_b = root / "b.xml"; path_b.write_text(two_entries, encoding="utf-8")
            rows_a = {(row["entry"]["headword"], row["sense_id"]): row for row in enrichment.catalog_lexin(path_a)}
            rows_b = {(row["entry"]["headword"], row["sense_id"]): row for row in enrichment.catalog_lexin(path_b)}
            # "trumma" is byte-identical in both fixtures and has no idiom of its
            # own - adding an unrelated entry with an idiom elsewhere in the
            # corpus must not perturb its request_id.
            self.assertEqual(rows_a[("trumma", "lexin-1")]["request_id"], rows_b[("trumma", "lexin-1")]["request_id"])
            idiom_row = rows_b[("sparka hinken", "idiom-1")]
            self.assertEqual(idiom_row["entry"]["source_kind"], "idiom")
            self.assertEqual(idiom_row["depth"], "full")
            self.assertIn("idiom", idiom_row["priorities"])
            self.assertEqual(idiom_row["lexical_evidence"]["definition"], "dö")

    def test_upgraded_evidence_changes_request_but_not_legacy_sense_key(self):
        lemma = ET.fromstring("""<lemma-entry><form>tar av</form><pos>verb</pos>
            <lexeme><definition>tar bort</definition><valency>A &amp; x</valency>
            <grammat_comm>partikelverb</grammat_comm><idiom>ta av hatten ("visa respekt")</idiom>
            <compound>avtagning</compound></lexeme>
            <lexeme><definition>minskar</definition><example>stormen tar av</example></lexeme></lemma-entry>""")
        missing = Path("not-used.xml")
        before = enrichment.catalog_lexin(missing, [lemma])[0]
        lemma.attrib.update({"legacy-hash": before["entry"]["source_hash"], "legacy-sense-count": "2",
                             "lexin4-id": "120", "kelly_cefr": "C1"})
        ET.SubElement(lemma, "lookup").text = "tog av"
        for tag, text in (("construction", "ta av något"), ("cue", "kläder"),
                          ("comparison", "ta på"), ("english", "take off")):
            ET.SubElement(lemma.find("lexeme"), tag).text = text
        rows = enrichment.catalog_lexin(missing, [lemma])
        self.assertEqual(enrichment.catalog_lexin(missing, []), [])
        self.assertEqual({row["entry"]["source_kind"] for row in rows}, {"lexin", "compound", "idiom"})
        after = rows[0]
        self.assertEqual(before["sense_key"], after["sense_key"])
        self.assertNotEqual(before["request_id"], after["request_id"])
        self.assertEqual(after["entry"]["source_hash"], transform.lemma_source_hash(lemma))
        self.assertIn("tog av", after["accepted_inflections"])
        self.assertIn("phrasal_verb", after["priorities"])
        self.assertIn("advanced", after["priorities"])
        self.assertEqual(after["entry_evidence"]["sense_definitions"][1]["examples"], ["stormen tar av"])
        evidence = after["lexical_evidence"]
        self.assertEqual(evidence["cue"], "kläder")
        self.assertEqual(evidence["english"], ["take off"])
        self.assertEqual(evidence["comparisons"], ["ta på"])
        self.assertEqual(evidence["constructions"], ["ta av något"])
        self.assertEqual(evidence["grammat_comm"], "partikelverb")
        self.assertIn("någon", evidence["valency_pattern"])
        self.assertTrue(evidence["idioms"])

    def test_pronunciation_evidence_is_carried_for_lexin_but_not_compounds(self):
        rows = {(row["entry"]["headword"], row["sense_id"]): row for row in self.catalog()}
        self.assertEqual(rows[("glad", "lexin-1")]["lexical_evidence"]["pronunciation"], "2glA:d")
        self.assertEqual(rows[("kaffekopp", "compound-1")]["lexical_evidence"]["pronunciation"], "")


class ValidateContentTests(unittest.TestCase):
    def test_full_depth_accepts_nuance_pack(self):
        result = enrichment.validate_content(full_content(), full_request())
        self.assertEqual(len(result["nuances"]), 2)
        self.assertTrue(result["entry_overview"])
        self.assertTrue(result["usage_note"])
        self.assertTrue(result["example_contrast"])

    def test_basic_depth_rejects_nuance_pack_but_accepts_empty(self):
        request = full_request(depth="basic")
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(), request)
        result = enrichment.validate_content(
            full_content(nuances=[], example_contrast="", usage_note="", entry_overview=""), request)
        self.assertEqual(result["nuances"], [])

    def test_synonyms_and_additional_senses_are_unrecognized(self):
        for field in ("synonyms", "additional_senses"):
            with self.assertRaises(enrichment.ContractError):
                enrichment.validate_content(full_content(**{field: []}), full_request())

    def test_full_depth_accepts_pronunciation_hint_and_word_family_on_primary_sense(self):
        result = enrichment.validate_content(
            full_content(pronunciation_hint="Betoningen ligger på första stavelsen.",
                         word_family=[{"word": "finhet", "note": "substantiv: finhet"}]),
            full_request())
        self.assertEqual(result["pronunciation_hint"], "Betoningen ligger på första stavelsen.")
        self.assertEqual(result["word_family"], [{"word": "finhet", "note": "substantiv: finhet"}])

    def test_pronunciation_hint_and_word_family_rejected_off_primary_sense(self):
        request = full_request(is_primary_sense=False)
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(pronunciation_hint="Betoningen ligger på första stavelsen."), request)
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(word_family=[{"word": "finhet", "note": "substantiv: finhet"}]), request)

    def test_pronunciation_hint_and_word_family_require_full_depth(self):
        request = full_request(depth="basic")
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(pronunciation_hint="Betoningen ligger på första stavelsen.", nuances=[], example_contrast="", usage_note="", entry_overview=""), request)
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(word_family=[{"word": "finhet", "note": "substantiv: finhet"}], nuances=[], example_contrast="", usage_note="", entry_overview=""), request)

    def test_word_family_rejects_headword_repeat_and_duplicate_words(self):
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(word_family=[{"word": "fin", "note": "samma ord"}]), full_request())
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(
                full_content(word_family=[{"word": "finhet", "note": "a"}, {"word": "finhet", "note": "b"}]),
                full_request())

    def test_nuance_word_must_differ_from_headword(self):
        content = full_content(nuances=[{"word": "Fin", "difference": "samma ord"}])
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(content, full_request())

    def test_nuance_words_must_be_unique(self):
        content = full_content(nuances=[{"word": "vacker", "difference": "a"}, {"word": "Vacker", "difference": "b"}])
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(content, full_request())

    def test_nuance_word_must_not_repeat_a_contrast(self):
        content = full_content(nuances=[{"word": "ful", "difference": "motsatsen"}])
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(content, full_request())

    def test_nuance_difference_limited_to_one_sentence_and_90_chars(self):
        content = full_content(nuances=[{"word": "vacker", "difference": "Först en mening. Sedan en till."}])
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(content, full_request())
        content = full_content(nuances=[{"word": "vacker", "difference": "x" * 91}])
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(content, full_request())

    def test_example_contrast_must_differ_and_contain_a_known_form(self):
        content = full_content()
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(example_contrast=content["example"]), full_request())
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(example_contrast="Ett hus utan kända ord alls."), full_request())
        accepted = enrichment.validate_content(full_content(example_contrast="Hon är vacker idag."), full_request())
        self.assertEqual(accepted["example_contrast"], "Hon är vacker idag.")

    def test_idiom_example_skips_accepted_form_check(self):
        request = full_request(
            entry={"headword": "dra benen efter sig", "homograph": "", "part_of_speech": "uttryck", "source_kind": "idiom", "source_hash": "a" * 64},
            accepted_inflections=[], sense_count=1, depth="basic",
        )
        content = full_content(example="Han drar benen efter sig till skolan.",
                               nuances=[], example_contrast="", usage_note="", entry_overview="")
        result = enrichment.validate_content(content, request)
        self.assertEqual(result["example"], "Han drar benen efter sig till skolan.")

    def test_non_idiom_example_still_requires_accepted_form(self):
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(example="Detta exempel saknar huvudordet helt."), full_request())

    def test_usage_note_limited_to_one_sentence(self):
        content = full_content(usage_note="Första meningen. Andra meningen.")
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(content, full_request())

    def test_entry_overview_accepts_any_sense_of_multi_sense_entry(self):
        result = enrichment.validate_content(full_content(), full_request(is_primary_sense=False, sense_id="lexin-2"))
        self.assertEqual(result["entry_overview"], full_content()["entry_overview"])
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(), full_request(sense_count=1))

    def test_normalized_example_cannot_repeat_source_sibling_or_contrast(self):
        request = full_request(lexical_evidence={"examples": ["en fin trädgård"]},
                               entry_evidence={"sense_definitions": [{"examples": ["ett fint hus"]}]})
        for content in (full_content(example="En fin trädgård!"), full_content(example_contrast="Ett fint hus."),
                        full_content(example_contrast="HON HAR en fin, trädgård?")):
            with self.subTest(content=content), self.assertRaisesRegex(enrichment.ContractError, "differ"):
                enrichment.validate_content(content, request)

    def test_explanations_cannot_rank_senses_without_frequency_evidence(self):
        for field, claim in (("entry_overview", "Det är den vanligaste betydelsen."),
                             ("expanded_definition", "Fin betyder oftast vacker."),
                             ("usage_note", "Den mest använda formen är fin.")):
            with self.subTest(field=field), self.assertRaisesRegex(enrichment.ContractError, "frequency"):
                enrichment.validate_content(full_content(**{field: claim}), full_request())

    def test_current_request_requires_attested_word_family_and_register(self):
        request = full_request(request_version=enrichment.REQUEST_VERSION,
                               lexical_evidence={"compounds": ["finkläder"], "usage": "vardagligt, informellt",
                                                 "definition": "vacker, snygg", "motsats": ["ful"]})
        member = {"word": "finkläder", "note": "kläder för fest"}
        result = enrichment.validate_content(full_content(word_family=[member], register="vardagligt"), request)
        self.assertEqual(result["word_family"], [member])
        for override in ({"word_family": [{**member, "word": "finhet"}]}, {"register": "formellt"},
                         {"contrasts": ["dålig"]}, {"nuances": [{"word": "bra", "difference": "om kvalitet"}]}):
            with self.assertRaises(enrichment.ContractError):
                enrichment.validate_content(full_content(**override), request)

    def test_length_caps_on_definition_example_and_collocations(self):
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(expanded_definition="Fin sak. " + "x" * 240), full_request())
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(example="En fin " + "x" * 120 + "."), full_request())
        with self.assertRaises(enrichment.ContractError):
            enrichment.validate_content(full_content(collocations=["en fin " + "x" * 40]), full_request())


class EnrichmentTests(unittest.TestCase):
    def test_generation_import_rejects_stale_hash_and_unknown_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "lexin.xml"; source.write_text(LEXIN, encoding="utf-8")
            catalog = root / "catalog.jsonl"
            enrichment.write_jsonl(catalog, enrichment.catalog_lexin(source))
            requests = root / "requests.jsonl"
            enrichment.emit_requests(catalog, requests, "generation-a")
            request = enrichment.read_jsonl(requests)[0]
            response = {"schema_version": 2, "request_id": request["request_id"], "run_id": "generation-a", "source_hash": "stale", "expanded_definition": "En kroppsdel längst ut på armen.", "example": "Hon tvättar handen.", "nuances": [], "example_contrast": "", "usage_note": "", "entry_overview": "", "contrasts": [], "collocations": [], "register": ""}
            responses = root / "responses.jsonl"; enrichment.write_jsonl(responses, [response])
            with self.assertRaises(enrichment.ContractError):
                enrichment.import_generation(requests, responses, root / "candidates.jsonl", "generation-a")
            errors = enrichment.read_jsonl(root / "candidates.errors.jsonl")
            self.assertIn("stale source hash", errors[0]["issue"])
            enrichment.write_jsonl(responses, [{**response, "source_hash": request["entry"]["source_hash"], "synonyms": []}])
            with self.assertRaises(enrichment.ContractError):
                enrichment.import_generation(requests, responses, root / "candidates.jsonl", "generation-a")
            errors = enrichment.read_jsonl(root / "candidates.errors.jsonl")
            self.assertIn("unrecognized fields", errors[0]["issue"])

    def test_approved_overlay_merges_after_source_definition(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "lexin.xml"; source.write_text(LEXIN, encoding="utf-8")
            lemma = next(ET.parse(source).getroot().iter("lemma-entry"))
            digest = enrichment.source_hash(lemma)
            overlay = root / "overlay.xml"
            overlay.write_text(f'''<enrichment-overlay schema-version="2"><metadata/><entry headword="hand" homograph="" part-of-speech="subst." source-kind="lexin" source-hash="{digest}"><entry-overview>Hand kan betyda kroppsdelen.</entry-overview><word-family><related word="handla">verb: att handla</related></word-family><sense id="lexin-1" kind="enrichment"><expanded-definition>Den del av kroppen som sitter längst ut på armen.</expanded-definition><example>Hon håller boken i handen.</example><nuance word="näve">vardagligt, om en knuten hand</nuance></sense></entry></enrichment-overlay>''', encoding="utf-8")
            out = io.StringIO(); transform.render_dictionary([lemma], out, overlay)
            rendered = out.getvalue()
            self.assertLess(rendered.index("kroppsdel"), rendered.index("Den del av kroppen"))
            self.assertIn('<p class="sense-overview"><em>Hand kan betyda kroppsdelen.</em></p>', rendered)
            self.assertIn("Nyanser: näve (vardagligt, om en knuten hand)", rendered)
            self.assertIn('<p class="word-family">Ordfamilj: handla (verb: att handla)</p>', rendered)

    def test_overlay_rejects_v1_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            overlay = Path(directory) / "overlay.xml"
            overlay.write_text('''<enrichment-overlay schema-version="1"><metadata/></enrichment-overlay>''', encoding="utf-8")
            with self.assertRaises(ValueError):
                transform.render_dictionary([], io.StringIO(), overlay)

    def test_overlay_rejects_unsupported_source_kind(self):
        with tempfile.TemporaryDirectory() as directory:
            overlay = Path(directory) / "overlay.xml"
            overlay.write_text('''<enrichment-overlay schema-version="2"><metadata/><entry headword="appen" homograph="" part-of-speech="substantiv" source-kind="modern" source-hash="abc"><sense id="modern-1" kind="modern"><expanded-definition>Ett program i en mobil.</expanded-definition><example>Jag öppnar appen.</example></sense></entry></enrichment-overlay>''', encoding="utf-8")
            with self.assertRaises(ValueError):
                transform.render_dictionary([], io.StringIO(), overlay)

    def test_build_overlay_emits_entry_overview_first_and_nuances(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "lexin.xml"; source.write_text(POLYSEMOUS_LEXIN, encoding="utf-8")
            catalog = root / "catalog.jsonl"
            enrichment.write_jsonl(catalog, enrichment.catalog_lexin(source))
            requests_path = root / "requests.jsonl"
            enrichment.emit_requests(catalog, requests_path, "g")
            requests = {row["sense_id"]: row for row in enrichment.read_jsonl(requests_path) if row["entry"]["headword"] == "fin"}
            responses = []
            for sense_id, content in (("lexin-2", full_content(entry_overview="Fin kan handla om kvalitet eller utseende.", example="Ett fint hantverk.", example_contrast="", nuances=[], usage_note="", contrasts=[])), ("lexin-1", full_content(nuances=full_content()["nuances"][:1]))):
                responses.append({"schema_version": 2, "request_id": requests[sense_id]["request_id"], "run_id": "g", "source_hash": requests[sense_id]["entry"]["source_hash"], **content})
            fin_requests = root / "fin-requests.jsonl"; enrichment.write_jsonl(fin_requests, list(requests.values()))
            responses_path = root / "responses.jsonl"; enrichment.write_jsonl(responses_path, responses)
            candidates_path = root / "candidates.jsonl"
            enrichment.import_generation(fin_requests, responses_path, candidates_path, "g")
            enrichment.emit_validation(candidates_path, root / "blind.jsonl", "g", "v")
            for row in enrichment.read_jsonl(root / "blind.jsonl"):
                self.assertEqual(row["sense_key"], requests[row["sense_id"]]["sense_key"])
            validations = [{"schema_version": 2, "request_id": c["request_id"], "generation_run_id": "g", "validation_run_id": "v", "candidate_hash": c["candidate_hash"], "decision": "approve", "checks": {name: True for name in sorted(enrichment.REQUIRED_CHECKS)}, "issue_codes": []} for c in enrichment.read_jsonl(candidates_path)]
            validations_path = root / "validations.jsonl"; enrichment.write_jsonl(validations_path, validations)
            overlay_path = root / "overlay.xml"
            enrichment.build_overlay(candidates_path, validations_path, overlay_path, "g", "v")
            overlay_root = ET.parse(overlay_path).getroot()
            self.assertEqual(overlay_root.get("schema-version"), "2")
            entry = overlay_root.find("entry")
            self.assertEqual(entry[0].tag, "entry-overview")
            self.assertEqual([node.text for node in entry.findall("entry-overview")], [full_content()["entry_overview"]])
            enrichment.write_jsonl(validations_path, validations[:1])
            enrichment.build_overlay(candidates_path, validations_path, overlay_path, "g", "v")
            self.assertEqual(ET.parse(overlay_path).findtext("entry/entry-overview"), responses[0]["entry_overview"])
            sense_one = next(sense for sense in entry.findall("sense") if sense.get("id") == "lexin-1")
            nuance = sense_one.find("nuance")
            self.assertEqual(nuance.get("word"), "vacker")
            self.assertEqual(nuance.text, "starkare och mer formellt")
            self.assertEqual(transform.child_text(sense_one, "usage-note"), "Används ofta om något litet och prydligt.")
            self.assertTrue(transform.child_text(sense_one, "example-contrast"))
            self.assertIsNone(sense_one.find("synonym"))

    def test_entry_level_fields_render_in_fixed_order_regardless_of_arrival(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = {"headword": "fin", "homograph": "", "part_of_speech": "adj.", "source_kind": "lexin", "source_hash": "a" * 64}
            base_content = {"expanded_definition": "Något fint.", "example": "Det är fint.", "nuances": [],
                            "example_contrast": "", "usage_note": "", "entry_overview": "", "contrasts": [],
                            "collocations": [], "register": "", "pronunciation_hint": "", "word_family": []}
            secondary = {"schema_version": 2, "request_id": "r2", "generation_run_id": "g", "entry": entry,
                         "sense_id": "lexin-2", "depth": "full", "sense_count": 2, "is_primary_sense": False,
                         "lexical_evidence": {}, "entry_evidence": {}, "accepted_inflections": [], "content": base_content}
            secondary["candidate_hash"] = enrichment.digest_json(secondary)
            primary_content = {**base_content, "entry_overview": "Fin kan betyda vacker.", "example": "Vilken fin tavla.",
                               "pronunciation_hint": "Betoningen ligger på första stavelsen.",
                               "word_family": [{"word": "finhet", "note": "substantiv: finhet"}]}
            primary = {"schema_version": 2, "request_id": "r1", "generation_run_id": "g", "entry": entry,
                       "sense_id": "lexin-1", "depth": "full", "sense_count": 2, "is_primary_sense": True,
                       "lexical_evidence": {}, "entry_evidence": {}, "accepted_inflections": [], "content": primary_content}
            primary["candidate_hash"] = enrichment.digest_json(primary)
            candidates_path = root / "candidates.jsonl"
            enrichment.write_jsonl(candidates_path, [secondary, primary])
            validations = [{"schema_version": 2, "request_id": c["request_id"], "generation_run_id": "g", "validation_run_id": "v",
                             "candidate_hash": c["candidate_hash"], "decision": "approve",
                             "checks": {name: True for name in sorted(enrichment.REQUIRED_CHECKS)}, "issue_codes": []}
                            for c in (secondary, primary)]
            validations_path = root / "validations.jsonl"
            enrichment.write_jsonl(validations_path, validations)
            overlay_path = root / "overlay.xml"
            enrichment.build_overlay(candidates_path, validations_path, overlay_path, "g", "v")
            entry_el = ET.parse(overlay_path).getroot().find("entry")
            self.assertEqual([child.tag for child in entry_el], ["entry-overview", "word-family", "sense", "sense"])
            related = entry_el.find("word-family").find("related")
            self.assertEqual(related.get("word"), "finhet")
            self.assertEqual(transform.text(related), "substantiv: finhet")

    def test_build_overlay_rejects_validation_with_candidate_hash_for_a_different_request(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            content = {"expanded_definition": "En cistern lagrar vätska.", "example": "Cisternen är full.",
                       "nuances": [], "example_contrast": "", "usage_note": "", "entry_overview": "", "contrasts": [],
                       "collocations": [], "register": "", "pronunciation_hint": "", "word_family": []}
            entry_a = {"headword": "cistern", "homograph": "", "part_of_speech": "subst.", "source_kind": "lexin", "source_hash": "a" * 64}
            entry_b = {"headword": "annanord", "homograph": "", "part_of_speech": "subst.", "source_kind": "lexin", "source_hash": "b" * 64}
            candidate_a = {"schema_version": 2, "request_id": "r-a", "generation_run_id": "g", "entry": entry_a,
                           "sense_id": "lexin-1", "depth": "full", "sense_count": 1, "is_primary_sense": True,
                           "lexical_evidence": {}, "entry_evidence": {}, "accepted_inflections": [], "content": content}
            candidate_a["candidate_hash"] = enrichment.digest_json(candidate_a)
            candidate_b = {"schema_version": 2, "request_id": "r-b", "generation_run_id": "g", "entry": entry_b,
                           "sense_id": "lexin-1", "depth": "full", "sense_count": 1, "is_primary_sense": True,
                           "lexical_evidence": {}, "entry_evidence": {}, "accepted_inflections": [], "content": content}
            candidate_b["candidate_hash"] = enrichment.digest_json(candidate_b)
            candidates_path = root / "candidates.jsonl"
            enrichment.write_jsonl(candidates_path, [candidate_a, candidate_b])
            checks = {name: True for name in sorted(enrichment.REQUIRED_CHECKS)}
            validations = [
                {"schema_version": 2, "request_id": "r-a", "generation_run_id": "g", "validation_run_id": "v",
                 "candidate_hash": candidate_b["candidate_hash"], "decision": "approve", "checks": checks, "issue_codes": []},
                {"schema_version": 2, "request_id": "r-b", "generation_run_id": "g", "validation_run_id": "v",
                 "candidate_hash": candidate_b["candidate_hash"], "decision": "approve", "checks": checks, "issue_codes": []},
            ]
            validations_path = root / "validations.jsonl"
            enrichment.write_jsonl(validations_path, validations)
            overlay_path = root / "overlay.xml"
            gap_report = root / "gaps.jsonl"
            enrichment.build_overlay(candidates_path, validations_path, overlay_path, "g", "v", gap_report=gap_report)
            overlay_root = ET.parse(overlay_path).getroot()
            self.assertEqual(overlay_root.get("schema-version"), "2")
            entries = overlay_root.findall("entry")
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0].get("headword"), "annanord")
            gaps = enrichment.read_jsonl(gap_report)
            self.assertEqual([row["request_id"] for row in gaps], ["r-a"])

    def test_prune_rejected_drops_only_stale_responses(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gaps = root / "gaps.jsonl"
            lineage = {"generation_run_id": "g", "validation_run_id": "v"}
            enrichment.write_jsonl(gaps, [{**lineage, "request_id": "enr-bad", "status": "rejected"}, {**lineage, "request_id": "enr-missing", "status": "missing-response"}])
            errors = root / "candidates.errors.jsonl"
            enrichment.write_jsonl(errors, [{"request_id": "enr-broken", "generation_run_id": "g", "issue": "stale source hash"}])
            responses = root / "responses.jsonl"
            enrichment.write_jsonl(responses, [{"request_id": rid, "run_id": "g"} for rid in ("enr-bad", "enr-broken", "enr-good")])
            pruned = enrichment.prune_rejected(gaps, [errors], [responses], generation_run="g", validation_run="v")
            self.assertEqual(pruned, 2)
            self.assertEqual([row["request_id"] for row in enrichment.read_jsonl(responses)], ["enr-good"])

    def test_retry_preflights_every_lineage_before_any_write(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            root = Path(directory)
            paths = [root / name for name in ("gaps.jsonl", "errors.jsonl", "generation.jsonl", "validation.jsonl")]
            good = [
                {"request_id": "r", "generation_run_id": "g", "validation_run_id": "v", "status": "rejected"},
                {"request_id": "r", "generation_run_id": "g", "issue": "bad content"},
                {"request_id": "r", "run_id": "g"},
                {"request_id": "r", "generation_run_id": "g", "validation_run_id": "v"},
            ]
            for index, field in ((0, "generation_run_id"), (0, "validation_run_id"), (1, "generation_run_id"),
                                 (2, "run_id"), (3, "generation_run_id"), (3, "validation_run_id")):
                for value in (None, "other"):
                    with self.subTest(index=index, field=field, value=value):
                        for offset, (path, row) in enumerate(zip(paths, good)):
                            enrichment.write_jsonl(path, [{**row, **({field: value} if offset == index else {})}])
                        before = [path.read_bytes() for path in paths]
                        with self.assertRaises(enrichment.ContractError):
                            enrichment.prune_rejected(paths[0], [paths[1]], [], [paths[2]], [paths[3]],
                                                      generation_run="g", validation_run="v")
                        self.assertEqual([path.read_bytes() for path in paths], before)

    def test_retry_stale_validation_preserves_paid_generation(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            root = Path(directory)
            gaps, generation, validation = (root / name for name in ("gaps.jsonl", "gen.jsonl", "val.jsonl"))
            lineage = {"generation_run_id": "g", "validation_run_id": "v"}
            enrichment.write_jsonl(gaps, [{**lineage, "request_id": "r", "status": "stale-validation"}])
            enrichment.write_jsonl(generation, [{"request_id": "r", "run_id": "g"}])
            enrichment.write_jsonl(validation, [{**lineage, "request_id": "r"}])
            before = generation.read_bytes()
            self.assertEqual(enrichment.prune_rejected(gaps, [], [], [generation], [validation],
                             generation_run="g", validation_run="v"), 1)
            self.assertEqual(generation.read_bytes(), before)
            self.assertEqual(enrichment.read_jsonl(validation), [])

    def test_status_uses_catalog_and_active_senses_not_metadata_or_run_gaps(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            root = Path(directory)
            row = {"request_id": "r", "sense_key": "s", "sense_id": "lexin-1", "depth": "full",
                   "entry": {"headword": "hand", "source_hash": "h", "source_kind": "lexin"}}
            enrichment.write_jsonl(root / "catalog.jsonl", [row])
            enrichment.write_jsonl(root / "gaps.jsonl", [{"request_id": "r", "status": "rejected"}])
            (root / "overlay.xml").write_text(
                '<enrichment-overlay schema-version="2"><metadata approved-count="999"/>'
                '<entry headword="hand" source-hash="h" source-kind="lexin"><sense id="lexin-1" kind="enrichment" '
                f'request-id="r" sense-key="s" approval-ref="{"a" * 64}"/></entry></enrichment-overlay>', encoding="utf-8")
            report = report_status(root / "catalog.jsonl", None, None, None, None, None, root / "overlay.xml", root / "gaps.jsonl")
            self.assertIn("1 senses approved, 0 uncovered", report)
            self.assertIn("run gaps:     1", report)
            self.assertNotIn("999", report)
            other = {**row, "request_id": "other", "sense_id": "lexin-2", "sense_key": "s2"}
            enrichment.write_jsonl(root / "catalog.jsonl", [row, other])
            report = report_status(root / "catalog.jsonl", None, None, None, None, None, root / "overlay.xml", None)
            self.assertIn("1 senses approved, 1 uncovered", report)
            self.assertIn("run gaps:     report unavailable", report)

    def test_status_reports_missing_and_present_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing = report_status(root / "no-catalog.jsonl", None, None, None, None, None, None, None)
            self.assertIn("catalog:      not built yet", missing)
            self.assertIn("generation:   requests not emitted yet", missing)
            self.assertIn("candidates:   not imported yet", missing)
            self.assertIn("validation:   requests not emitted yet", missing)
            self.assertIn("overlay:      not built yet", missing)

            catalog = root / "catalog.jsonl"
            enrichment.write_jsonl(catalog, [{"depth": "full"}, {"depth": "full"}, {"depth": "basic"}])
            requests_path = root / "requests.jsonl"
            enrichment.write_jsonl(requests_path, [{"request_id": "r1"}, {"request_id": "r2"}, {"request_id": "r3"}])
            responses_path = root / "responses.jsonl"
            enrichment.write_jsonl(responses_path, [{"request_id": "r1"}])
            present = report_status(catalog, requests_path, responses_path, None, None, None, None, None)
            self.assertIn("catalog:      3 senses  (2 full, 1 basic)", present)
            self.assertIn("generation:   1 / 3 (33%) responses saved", present)

    def test_status_does_not_count_stale_responses_as_progress(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            requests_path = root / "requests.jsonl"
            enrichment.write_jsonl(requests_path, [{"request_id": "r1"}, {"request_id": "r2"}, {"request_id": "r3"}])
            responses_path = root / "responses.jsonl"
            enrichment.write_jsonl(responses_path, [{"request_id": "r1"}, {"request_id": "stale-from-earlier-round"}])
            report = report_status(root / "no-catalog.jsonl", requests_path, responses_path, None, None, None, None, None)
            self.assertIn("generation:   1 / 3 (33%) responses saved", report)

    def test_validation_requires_independent_runs_and_all_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); candidates = root / "candidates.jsonl"; validations = root / "validations.jsonl"
            candidate = {"schema_version": 2, "request_id": "r1", "generation_run_id": "g", "entry": {"headword": "hand", "homograph": "", "part_of_speech": "subst.", "source_kind": "lexin", "source_hash": "abc"}, "sense_id": "lexin-1", "accepted_inflections": ["handen"], "content": {"expanded_definition": "En kroppsdel.", "example": "Min hand är varm.", "nuances": [], "example_contrast": "", "usage_note": "", "entry_overview": "", "contrasts": [], "collocations": [], "register": ""}}
            candidate["candidate_hash"] = enrichment.digest_json(candidate); enrichment.write_jsonl(candidates, [candidate])
            with self.assertRaises(enrichment.ContractError):
                enrichment.emit_validation(candidates, root / "requests.jsonl", "g", "g")
            validation = {"schema_version": 2, "request_id": "r1", "validation_run_id": "v", "generation_run_id": "g", "candidate_hash": candidate["candidate_hash"], "decision": "approve", "checks": {"meaning": True}, "issue_codes": []}
            enrichment.write_jsonl(validations, [validation]); overlay = root / "overlay.xml"
            enrichment.build_overlay(candidates, validations, overlay, "g", "v")
            self.assertEqual(ET.parse(overlay).getroot().find("metadata").get("approved-count"), "0")

    def test_split_files_stay_under_limit_and_opf_starts_with_copyright(self):
        lemmas = [ET.fromstring(f"<lemma-entry><form>a{i}</form><pos>subst.</pos><lexeme><definition>{'x' * 80}</definition></lexeme></lemma-entry>") for i in range(8)]
        with tempfile.TemporaryDirectory() as directory:
            paths = transform.render_dictionary_files(lemmas, Path(directory), max_bytes=1200)
            self.assertGreater(len(paths), 1)
            self.assertTrue(all(path.stat().st_size <= 1200 for path in paths))
            opf = io.StringIO(); transform.render_opf(paths, opf)
            self.assertLess(opf.getvalue().index('idref="copyright"'), opf.getvalue().index('idref="dictionary0"'))

    def test_epub_packaging_is_deterministic_with_stored_mimetype_first(self):
        import zipfile
        lemmas = [ET.fromstring("<lemma-entry><form>hand</form><pos>subst.</pos><lexeme><definition>kroppsdel</definition></lexeme></lemma-entry>")]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = transform.render_dictionary_files(lemmas, root)
            (root / "copyright.html").write_text("<html/>", encoding="utf-8")
            opf = root / "svsv.opf"
            with opf.open("w", encoding="utf-8") as out:
                transform.render_opf(paths, out)
            transform.write_epub(paths, opf, root / "a.epub")
            transform.write_epub(paths, opf, root / "b.epub")
            self.assertEqual((root / "a.epub").read_bytes(), (root / "b.epub").read_bytes())
            with zipfile.ZipFile(root / "a.epub") as book:
                infos = book.infolist()
                self.assertEqual(infos[0].filename, "mimetype")
                self.assertEqual(infos[0].compress_type, zipfile.ZIP_STORED)
                self.assertEqual(book.read("mimetype"), b"application/epub+zip")
                names = book.namelist()
                self.assertIn("META-INF/container.xml", names)
                self.assertIn("toc.ncx", names)
                self.assertIn("copyright.html", names)
                self.assertIn('full-path="svsv.opf"', book.read("META-INF/container.xml").decode())
                self.assertIn("<DefaultLookupIndex>swedish</DefaultLookupIndex>", book.read("svsv.opf").decode())

    def test_front_matter_credits_both_sources_and_distinguishes_historical_notice(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            license_file = root / "license.txt"
            license_file.write_text("legacy", encoding="latin-1")
            overlay = root / "overlay.xml"
            overlay.write_text('<enrichment-overlay><metadata generation-run="a&amp;b"/></enrichment-overlay>', encoding="utf-8")
            manifest = Path(__file__).resolve().parents[1] / "data/sources/source-lock.json"
            out = io.StringIO()
            transform.render_copyright(license_file, out, manifest, overlay)
            page = ET.fromstring(out.getvalue())
            links = {a.get("href") for a in page.findall(".//{*}a")}
            content = "".join(page.itertext())
            sources = json.loads(manifest.read_text(encoding="utf-8"))["sources"]
            supplements = manifest.with_name("resources-lock.json")
            sources.update(json.loads(supplements.read_text(encoding="utf-8"))["sources"])
            for source in sources.values():
                self.assertIn(source["credit"], content)
                self.assertIn(source["resource_url"], links)
                if "reference" in source:
                    self.assertIn(source["reference"], content)
            self.assertIn("https://creativecommons.org/licenses/by/4.0/", links)
            self.assertIn("Ali Myftiu", content)
            self.assertIn("AI-genererat", content)
            self.assertLess(content.index("augusti 2002"), content.index("legacy"))

    def test_preview_excludes_private_working_files_and_reports_only_missing_sense_ids(self):
        import zipfile
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in (*package_preview.PROJECT_FILES, *package_preview.DATASETS, *package_preview.DEFAULT_OVERLAYS, "book/svsv.epub"):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).touch()
            (root / "build").mkdir()
            fixture = root / "build/lexin_utf8.xml"
            fixture.write_text(LEXIN, encoding="utf-8")
            enrichment.write_jsonl(root / "build/catalog-v4.jsonl", enrichment.catalog_lexin(fixture))
            (root / "build/english-alignment.json").write_text("{}", encoding="utf-8")
            (root / "build/active-overlay.xml").write_text('<enrichment-overlay schema-version="2"/>', encoding="utf-8")
            package_preview.public_reports(root)
            for name in ("build/responses.jsonl", "public-data/debug.log", "book/old.mobi", "data/sources/notes"):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text("private", encoding="utf-8")
            package_preview.write_archive(root, root / "preview.zip")
            with zipfile.ZipFile(root / "preview.zip") as archive:
                self.assertFalse(any(archive.read(path) == b"private" for path in archive.namelist()))
                gap = json.loads(archive.read("public-data/gaps.jsonl"))
                self.assertEqual(set(gap), {"request_id", "source_kind", "sense_id"})
                self.assertIn("LICENSE-DATA", archive.namelist())
                self.assertIn("ATTRIBUTION.md", archive.namelist())
                for name in (*package_preview.DEFAULT_OVERLAYS, "data/overlays/approved-sha256.json"):
                    self.assertIn(name, archive.namelist())


class CodexBatchTests(unittest.TestCase):
    def generation_request(self, **overrides):
        request = full_request(request_id="enr-abc", run_id="gen-run", task_type="learner-content",
                               schema_version=2, required_output_schema={"example": "string"},
                               lexical_evidence={"definition": "vacker", "usage": "", "examples": []},
                               entry_evidence={"motsats": ["ful"]})
        request.update(overrides)
        return request

    def test_generation_payload_drops_fixed_fields_and_keeps_evidence(self):
        projected = codex_batch.project_row("generate", self.generation_request())
        self.assertEqual(projected["request_id"], "enr-abc")
        self.assertEqual(projected["run_id"], "gen-run")
        self.assertEqual(projected["source_hash"], "a" * 64)
        self.assertEqual(projected["entry"], {"headword": "fin", "part_of_speech": "adj.", "homograph": "", "source_kind": "lexin"})
        self.assertEqual(projected["lexical_evidence"]["definition"], "vacker")
        self.assertEqual(projected["entry_evidence"], {"motsats": ["ful"]})
        for absent in ("required_output_schema", "task_type", "schema_version", "source_kind"):
            self.assertNotIn(absent, projected)
        prompt = codex_batch.prompt_for("generate", [self.generation_request()])
        self.assertNotIn("required_output_schema", prompt)
        self.assertIn("vacker", prompt)

    def test_generation_payload_omits_empty_entry_evidence(self):
        projected = codex_batch.project_row("generate", self.generation_request(entry_evidence={}))
        self.assertNotIn("entry_evidence", projected)

    def test_validation_payload_drops_checks_required_and_keeps_ids(self):
        request = full_request(request_id="enr-abc", task_type="blind-validation", schema_version=2,
                               generation_run_id="gen-run", validation_run_id="val-run", candidate_hash="b" * 64,
                               lexical_evidence={"definition": "vacker", "usage": "", "examples": []},
                               entry_evidence={}, content=full_content(),
                               checks_required=["meaning", "part_of_speech", "natural_example", "semantic_distinction", "style"])
        projected = codex_batch.project_row("validate", request)
        self.assertEqual(projected["generation_run_id"], "gen-run")
        self.assertEqual(projected["validation_run_id"], "val-run")
        self.assertEqual(projected["candidate_hash"], "b" * 64)
        self.assertEqual(projected["entry"], {"headword": "fin", "part_of_speech": "adj.", "homograph": "", "source_kind": "lexin"})
        self.assertEqual(projected["content"], full_content())
        for absent in ("checks_required", "task_type", "schema_version"):
            self.assertNotIn(absent, projected)

    def test_depth_filter_selects_matching_rows_only(self):
        rows = [{"request_id": "a", "depth": "full"}, {"request_id": "b", "depth": "basic"}, {"request_id": "c", "depth": "full"}]
        self.assertEqual([row["request_id"] for row in codex_batch.filter_depth(rows, "full")], ["a", "c"])
        self.assertEqual([row["request_id"] for row in codex_batch.filter_depth(rows, "basic")], ["b"])
        self.assertEqual(codex_batch.filter_depth(rows, None), rows)

    def test_source_kind_filter_selects_matching_rows_only(self):
        rows = [
            {"request_id": "a", "entry": {"source_kind": "lexin"}},
            {"request_id": "b", "entry": {"source_kind": "idiom"}},
            {"request_id": "c", "entry": {"source_kind": "compound"}},
        ]
        self.assertEqual([row["request_id"] for row in codex_batch.filter_source_kind(rows, ["idiom"])], ["b"])
        self.assertEqual([row["request_id"] for row in codex_batch.filter_source_kind(rows, ["lexin", "compound"])], ["a", "c"])
        self.assertEqual(codex_batch.filter_source_kind(rows, None), rows)
        self.assertEqual(codex_batch.filter_source_kind(rows, []), rows)


class HardeningTests(unittest.TestCase):
    def test_seeded_batches_prioritize_different_learning_needs(self):
        rows = [full_request(request_id=str(i), priorities=[]) for i in range(20)]
        labels = ["idiom", "particle", "pragmatics", "phrasal_verb", "advanced"]
        rows.extend(full_request(request_id=label, priorities=[label]) for label in labels)
        selected = enrichment.select_batch(rows, 5)
        self.assertCountEqual([row["request_id"] for row in selected], labels)
        self.assertEqual(enrichment.select_batch(rows, 10, 3), enrichment.select_batch(rows[::-1], 10, 3))
        self.assertNotEqual(enrichment.select_batch(rows, 10, 3), enrichment.select_batch(rows, 10, 4))
        self.assertCountEqual(enrichment.select_batch(rows, None), rows)

    def test_review_selection_limits_redirects_and_samples_sense_and_pos_strata(self):
        rows = []
        for i in range(100):
            kind = "idiom" if i == 0 else "compound" if i == 1 else "lexin"
            pos = ("subst.", "verb", "adj.", "adv.", "prep.")[i % 5] if i < 40 else f"se ord{i}"
            rows.append({"request_id": f"r{i}", "sense_id": "lexin-2" if i == 2 else f"{kind}-1",
                         "entry": {"source_kind": kind, "part_of_speech": pos, "homograph": "1" if i == 3 else ""}})
        sample = enrichment._stratified(rows, 16, 11, editorial=True)
        identifiers = {row["request_id"] for row in sample}
        self.assertEqual(len(identifiers), 16)
        self.assertTrue({"r0", "r1", "r2", "r3"}.issubset(identifiers))
        self.assertEqual({enrichment._pos_group(row) for row in sample}, {"subst", "verb", "adj", "adv", "prep"})
        self.assertEqual(sample, enrichment._stratified(rows[::-1], 16, 11, editorial=True))
        self.assertNotEqual(sample, enrichment._stratified(rows, 16, 12, editorial=True))

    def test_validation_schema_version_is_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            candidate = {"schema_version": 2, "request_id": "r1", "generation_run_id": "g", "entry": {"headword": "hand", "homograph": "", "part_of_speech": "subst.", "source_kind": "lexin", "source_hash": "a" * 64}, "sense_id": "lexin-1", "content": {"expanded_definition": "En hand.", "example": "Min hand."}}
            candidate["candidate_hash"] = enrichment.digest_json(candidate)
            enrichment.write_jsonl(root / "candidates.jsonl", [candidate])
            enrichment.write_jsonl(root / "validations.jsonl", [{"schema_version": 1, "request_id": "r1", "generation_run_id": "g", "validation_run_id": "v", "candidate_hash": candidate["candidate_hash"], "decision": "approve", "checks": {name: True for name in enrichment.REQUIRED_CHECKS}, "issue_codes": []}])
            with self.assertRaises(enrichment.ContractError):
                enrichment.build_overlay(root / "candidates.jsonl", root / "validations.jsonl", root / "overlay.xml", "g", "v")

    def test_gap_report_distinguishes_pipeline_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = {"headword": "hand", "homograph": "", "part_of_speech": "subst.", "source_kind": "lexin", "source_hash": "a" * 64}
            candidate = {"schema_version": 2, "request_id": "pending", "generation_run_id": "g", "entry": entry, "sense_id": "lexin-1", "content": {"expanded_definition": "En hand.", "example": "Min hand."}}
            candidate["candidate_hash"] = enrichment.digest_json(candidate)
            candidates = root / "candidates.jsonl"
            enrichment.write_jsonl(candidates, [candidate])
            enrichment.write_jsonl(candidates.with_suffix(".errors.jsonl"), [{"request_id": "broken", "generation_run_id": "g", "issue": "bad content"}])
            enrichment.write_jsonl(root / "validations.jsonl", [])
            catalog = [
                {"request_id": "pending", "entry": entry, "sense_id": "lexin-1"},
                {"request_id": "broken", "entry": {**entry, "source_hash": "b" * 64}, "sense_id": "lexin-1"},
                {"request_id": "missing", "entry": {**entry, "source_hash": "c" * 64}, "sense_id": "lexin-1"},
            ]
            enrichment.write_jsonl(root / "catalog.jsonl", catalog)
            enrichment.build_overlay(candidates, root / "validations.jsonl", root / "overlay.xml", "g", "v", root / "gaps.jsonl", root / "catalog.jsonl")
            statuses = {row["request_id"]: row["status"] for row in enrichment.read_jsonl(root / "gaps.jsonl")}
            self.assertEqual(statuses, {"pending": "validation-pending", "broken": "generation-contract-error", "missing": "missing-generation-response"})

    def test_update_lock_can_repin_changed_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "source.bin").write_bytes(b"new")
            manifest = root / "lock.json"
            manifest.write_text(json.dumps({"sources": {"test": {"filename": "source.bin", "resource_url": "local", "sha256": "old"}}}), encoding="utf-8")
            enrichment.update_sources(manifest, root, update_lock=True)
            updated = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(updated["sources"]["test"]["sha256"], enrichment.digest_bytes(b"new"))

    def test_prompt_metadata_blocks_silent_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "responses.jsonl"
            codex_batch.ensure_run_metadata(output, "generate", "basic", "model-a", "low")
            codex_batch.ensure_run_metadata(output, "generate", "basic", "model-a", "low")
            with self.assertRaises(SystemExit):
                codex_batch.ensure_run_metadata(output, "generate", "basic", "model-b", "low")

    def test_editorial_template_is_unapproved_and_audit_rejects_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = []
            overlay = ET.Element("enrichment-overlay", {"schema-version": "2"})
            ET.SubElement(overlay, "metadata")
            for index, kind in enumerate(("lexin", "compound", "idiom"), 1):
                source_hash = str(index) * 64
                row = {"request_id": f"r{index}", "sense_key": f"s{index}", "entry": {"headword": f"ord{index}", "homograph": "1" if index == 1 else "", "part_of_speech": "subst.", "source_kind": kind, "source_hash": source_hash}, "sense_id": "lexin-1" if kind == "lexin" else f"{kind}-1"}
                catalog.append(row)
                entry = ET.SubElement(overlay, "entry", {"headword": row["entry"]["headword"], "source-hash": source_hash, "source-kind": kind})
                ET.SubElement(entry, "sense", {"id": row["sense_id"], "kind": "enrichment", "request-id": row["request_id"],
                                             "sense-key": row["sense_key"], "approval-ref": "a" * 64})
            enrichment.write_jsonl(root / "catalog.jsonl", catalog)
            ET.ElementTree(overlay).write(root / "overlay.xml", encoding="utf-8")
            enrichment.prepare_editorial_review(root / "catalog.jsonl", root / "overlay.xml", root / "review.jsonl", 3)
            reviews = enrichment.read_jsonl(root / "review.jsonl")
            self.assertTrue(all(row["reviewed"] is False for row in reviews))
            with self.assertRaisesRegex(enrichment.ContractError, "overwrite"):
                enrichment.prepare_editorial_review(root / "catalog.jsonl", root / "overlay.xml", root / "review.jsonl", 1)
            self.assertEqual(enrichment.read_jsonl(root / "review.jsonl"), reviews)
            report = enrichment.audit_release(root / "catalog.jsonl", root / "overlay.xml", root / "review.jsonl")
            self.assertFalse(report["release_ready"])
            self.assertTrue(any("incomplete" in failure for failure in report["failures"]))
            self.assertEqual(report["existing_coverage"], 1)
            self.assertEqual(report["quality_issues"]["missing_definition_or_example"], 3)
            sense = overlay.find("entry/sense")
            ET.SubElement(sense, "expanded-definition").text = "Det är den vanligaste betydelsen."
            ET.SubElement(sense, "example").text = "En fin dag."
            ET.SubElement(sense, "example-contrast").text = "EN FIN DAG!"
            ET.ElementTree(overlay).write(root / "overlay.xml", encoding="utf-8")
            changed = enrichment.audit_release(root / "catalog.jsonl", root / "overlay.xml", root / "review.jsonl")
            self.assertTrue(any("stale" in failure for failure in changed["failures"]))
            self.assertEqual(changed["quality_issues"]["duplicate_or_empty_example"], 1)
            self.assertEqual(changed["quality_issues"]["unsupported_frequency"], 1)


if __name__ == "__main__":
    unittest.main()
