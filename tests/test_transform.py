import io
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from ordbok import transform
from ordbok.expressions import _citation, _verb_forms, discover_expressions


class TransformTests(unittest.TestCase):
    def test_expression_discovery_surfaces_passa_pa_without_changing_sources_or_lookups(self):
        lemmas = [
            ET.fromstring(
                '<lemma-entry><form>passar</form><pos>verb</pos>'
                '<inflection>passade passat passa(!)</inflection><lookup>passas</lookup>'
                '<lexeme><definition>vara lämplig</definition></lexeme>'
                '<lexeme><definition>se efter, vakta</definition></lexeme></lemma-entry>'
            ),
            ET.fromstring(
                '<lemma-entry><form>passar på</form><pos>verb</pos>'
                '<inflection>passade passat passa(!)</inflection>'
                '<lexeme><definition>vara vaksam; ta tillfället i akt</definition>'
                '<english>take the chance</english></lexeme></lemma-entry>'
            ),
        ]
        before = [(ET.tostring(lemma), transform.lemma_source_hash(lemma)) for lemma in lemmas]
        index = discover_expressions(iter(lemmas))
        baseline = transform.render_entry(lemmas[0], 1)
        rendered = transform.render_entry(lemmas[0], 1, expressions=index[id(lemmas[0])])
        self.assertIn('<b>passa på</b> → ta tillfället i akt, <span lang="en">take the chance</span>', rendered)
        self.assertIn('value="passade"', rendered)
        self.assertIn('value="passa"', rendered)
        self.assertIn('value="passas"', rendered)
        self.assertLess(rendered.index('sense-guide'), rendered.index('class="expressions"'))
        self.assertLess(rendered.index('class="expressions"'), rendered.index('<ol>'))
        self.assertEqual(rendered[:rendered.index('</idx:orth>')], baseline[:baseline.index('</idx:orth>')])
        self.assertEqual(
            [(ET.tostring(lemma), transform.lemma_source_hash(lemma)) for lemma in lemmas], before,
        )
        self.assertNotIn('href=', rendered)

        # Long definitions leave no room for a preview before the second sense.
        lemmas[0].find("lexeme/definition").text = "lämplig " * 60
        crowded = transform.render_entry(lemmas[0], 1, expressions=index[id(lemmas[0])])
        self.assertLess(crowded.index("</ol>"), crowded.index('class="expressions"'))
        self.assertEqual(crowded.count("<b>passa på</b>"), 1)

    def test_expression_discovery_prioritizes_three_distinct_phrases_and_defers_rest(self):
        verb = ET.fromstring(
            '<lemma-entry saldo_lemgram="ta..vb.1"><form>tar</form><pos>verb</pos>'
            '<inflection>tog tagit ta(g)! ta(ga)</inflection>'
            '<lexeme><definition>gripa</definition></lexeme></lemma-entry>'
        )
        phrases = [
            ("tar av", "avlägsna", "verb"),
            ("ta del av", "få veta", "uttryck"),
            ("tar reda på", "skaffa sig kännedom om", "verb"),
            ("ta hänsyn till", "ta med i beräkningen", "uttryck"),
            ("ta hand om", "vårda", "uttryck"),
            ("tar hand om någon/något", "vårdar någon; tar ansvar för något", "uttryck"),
        ]
        lemmas = [verb] + [
            ET.fromstring(
                f'<lemma-entry><form>{phrase}</form><pos>{pos}</pos>'
                f'<lexeme><definition>{meaning}</definition></lexeme></lemma-entry>'
            )
            for phrase, meaning, pos in phrases
        ]
        frequencies = {
            "ta reda på": {"articles": 30},
            "ta hänsyn till": {"articles": 20},
            "ta hand om": {"articles": 10},
        }
        expressions = discover_expressions(lemmas, frequencies=frequencies)[id(verb)]
        self.assertEqual([item.phrase for item in expressions[:3]], ["ta reda på", "ta hänsyn till", "ta hand om"])
        rendered = transform.render_entry(verb, 1, expressions=expressions)
        top, remaining = rendered.split('<p>gripa</p>')
        self.assertEqual(top.count('<li><b>'), 3)
        self.assertEqual(remaining.count('<li><b>'), 2)
        self.assertIn("Fler partikelverb och uttryck", remaining)
        self.assertEqual(rendered.count('<b>ta hand om</b>'), 1)
        reversed_index = discover_expressions(reversed(lemmas), frequencies=frequencies)
        self.assertEqual(expressions, reversed_index[id(verb)])
        tied = discover_expressions(lemmas, frequencies={})[id(verb)]
        self.assertEqual([item.phrase for item in tied], [
            "ta av", "ta del av", "ta hand om", "ta hänsyn till", "ta reda på",
        ])
        self.assertEqual(tied, discover_expressions(reversed(lemmas), frequencies={})[id(verb)])

    def test_expression_discovery_uses_generated_idioms_and_only_aligned_english(self):
        verb = ET.fromstring(
            '<lemma-entry><form>kommer</form><pos>verb</pos><inflection>kom kommit komma</inflection>'
            '<lexeme><definition>anlända</definition>'
            '<idiom>komma ihåg ("minnas")</idiom></lexeme></lemma-entry>'
        )
        particle = ET.fromstring(
            '<lemma-entry><form>kommer på</form><pos>verb</pos>'
            '<lexeme><definition>ertappa</definition></lexeme>'
            '<lexeme><definition>komma ihåg, upptäcka</definition></lexeme></lemma-entry>'
        )
        glosses = {
            ("kommer på", "verb", ""): {
                "per_sense": ["chance upon", ""], "entry_level": "unverified",
            },
        }
        english_idioms = {("kommer", 'komma ihåg ("minnas")'): "remember"}
        items = transform.prepared_lemmas([verb, particle], None, glosses, english_idioms)
        frequencies = {"komma på": {"articles": 2}}
        expressions = discover_expressions(
            (lemma for lemma, _ in items), glosses, frequencies=frequencies,
        )[id(verb)]
        self.assertEqual([item.phrase for item in expressions], ["komma på", "komma ihåg"])
        self.assertEqual(expressions[0].meanings, (("ertappa", "chance upon"), ("komma ihåg, upptäcka", "")))
        self.assertEqual(expressions[1].meanings, (("minnas", "remember"),))
        glosses[("kommer på", "verb", "")]["per_sense"] = None
        expressions = discover_expressions(
            (lemma for lemma, _ in items), glosses, frequencies=frequencies,
        )[id(verb)]
        self.assertEqual(expressions[0].meanings, (("ertappa", ""), ("komma ihåg, upptäcka", "")))

    def test_expression_discovery_excludes_nonverbs_substrings_and_ambiguous_matches(self):
        def lemma(form, pos, meaning, inflection=""):
            return ET.fromstring(
                f'<lemma-entry><form>{form}</form><pos>{pos}</pos><inflection>{inflection}</inflection>'
                f'<lexeme><definition>{meaning}</definition></lexeme></lemma-entry>'
            )

        base = lemma("passar", "verb", "vara lämplig", "passade passat passa")
        ambiguous = lemma("passar 2", "verb", "annan betydelse", "passade passat passa")
        particle = lemma("passar på", "verb", "ta tillfället i akt")
        self.assertEqual(discover_expressions([base, ambiguous, particle]), {})
        noun = lemma("pass", "subst.", "tillstånd")
        nonverb_phrase = lemma("passar in", "subst.", "inte ett verb")
        substring = lemma("anpassar sig", "verb", "anpassa sig")
        self.assertEqual(discover_expressions([base, noun, nonverb_phrase, substring]), {})
        conflicting = lemma("passar på 2", "verb", "annan betydelse")
        index = discover_expressions([base, particle, conflicting])
        self.assertFalse(index.get(id(base)))
        unknown = lemma("passar till", "verb", "")
        self.assertFalse(discover_expressions([base, unknown]).get(id(base)))

    def test_expression_discovery_rejects_inflected_idioms_and_unreliable_citations(self):
        bases = [
            ("är", "var varit var! vara"),
            ("vill", "ville velat vilja"),
            ("roffar", "roffde rofft roff(!)"),
            ("varder", "vart"),
        ]
        lemmas = [
            ET.fromstring(
                f'<lemma-entry><form>{form}</form><pos>verb</pos><inflection>{forms}</inflection>'
                '<lexeme><definition>verb</definition></lexeme></lemma-entry>'
            )
            for form, forms in bases
        ]
        lemmas += [
            ET.fromstring(
                f'<lemma-entry><form>{phrase}</form><pos>{pos}</pos>'
                '<lexeme><definition>källbetydelse</definition></lexeme></lemma-entry>'
            )
            for phrase, pos in [
                ("var fjortonde dag", "uttryck"),
                ("vill ni vara vänliga och gå nu", "uttryck"),
                ("roffar åt sig", "uttryck"),
                ("roffar åt sig", "verb"),
                ("vart skall du hän?", "uttryck"),
            ]
        ]
        before = [ET.tostring(lemma) for lemma in lemmas]
        self.assertEqual(discover_expressions(lemmas), {})
        self.assertEqual([ET.tostring(lemma) for lemma in lemmas], before)

    def test_expression_discovery_preserves_infinitive_idiom_wording(self):
        lemmas = [
            ET.fromstring(
                '<lemma-entry><form>tar</form><pos>verb</pos><inflection>tog tagit ta(g)! ta(ga)</inflection>'
                '<lexeme><definition>gripa</definition></lexeme></lemma-entry>'
            ),
            ET.fromstring(
                '<lemma-entry><form>Ta hand om någon</form><pos>uttryck</pos>'
                '<lexeme><definition>vårda någon</definition></lexeme></lemma-entry>'
            ),
            ET.fromstring(
                '<lemma-entry><form>tar någon på orden</form><pos>uttryck</pos>'
                '<lexeme><definition>tror på vad någon säger</definition></lexeme></lemma-entry>'
            ),
            ET.fromstring(
                '<lemma-entry><form>tar av</form><pos>verb</pos>'
                '<lexeme><definition>avlägsna</definition></lexeme></lemma-entry>'
            ),
        ]
        expressions = discover_expressions(
            lemmas, frequencies={"ta hand om": {"articles": 3}},
        )[id(lemmas[0])]
        self.assertEqual([item.phrase for item in expressions], ["Ta hand om någon", "ta av"])
        rendered = transform.render_entry(lemmas[0], 1, expressions=expressions)
        self.assertIn('<b>Ta hand om någon</b> → vårda någon', rendered)
        self.assertNotIn("ta någon på orden", rendered)

    def test_expression_citations_require_infinitive_evidence_not_a_last_inflected_form(self):
        cases = [
            ("passar", "passade passat passa(!)", "passa"),
            ("kommer", "kom kommit kom! komma", "komma"),
            ("lägger", "la(de) lagt lägg! lägga", "lägga"),
            ("tar", "tog tagit ta(g)! ta(ga)", "ta"),
            ("håller", "höll hållit håll! hålla", "hålla"),
            ("är", "var varit var! vara", "vara"),
            ("ser", "såg sett se(!)", "se"),
            ("syns", "syntes synts synas", "synas"),
            ("avfolkas", "avfolkades avfolkats avfolkas", "avfolkas"),
            ("förlikas", "förlikades förlikats förlikas(!)", "förlikas"),
            ("sanna", "sannade", "sanna"),
            ("roffar", "roffde rofft roff(!)", ""),
            ("varder", "vart", ""),
            ("må", "måtte", ""),
            ("månde", "", ""),
            ("kommer", "kom kommit kom!", ""),
        ]
        for form, inflection, expected in cases:
            with self.subTest(form=form, inflection=inflection):
                lemma = ET.fromstring(
                    f'<lemma-entry><form>{form}</form><pos>verb</pos>'
                    f'<inflection>{inflection}</inflection></lemma-entry>'
                )
                self.assertEqual(_citation(lemma, _verb_forms(lemma)), expected)
        saldo = ET.fromstring(
            '<lemma-entry saldo_lemgram="bli..vb.1"><form>blir</form><pos>verb</pos>'
            '<lookup>bli</lookup></lemma-entry>'
        )
        self.assertEqual(_citation(saldo, _verb_forms(saldo)), "bli")
        saldo.set("saldo_lemgram", "gissa..vb.1")
        self.assertEqual(_citation(saldo, _verb_forms(saldo)), "")

    def test_expression_discovery_is_shared_by_single_and_split_dictionary_rendering(self):
        lemmas = [
            ET.fromstring(
                '<lemma-entry source-kind="lexin"><form>lägger</form><pos>verb</pos>'
                '<inflection>la(de) lagt lägg! lägga</inflection>'
                '<lexeme><definition>placera</definition></lexeme></lemma-entry>'
            ),
            ET.fromstring(
                '<lemma-entry source-kind="idiom"><form>lägga märke till</form><pos>uttryck</pos>'
                '<lexeme><definition>uppmärksamma</definition></lexeme></lemma-entry>'
            ),
        ]
        output = io.StringIO()
        transform.render_dictionary(iter(lemmas), output)
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            paths = transform.render_dictionary_files(iter(lemmas), Path(tmp), max_bytes=2000)
            split = "".join(path.read_text(encoding="utf-8") for path in paths)
        for rendered in (output.getvalue(), split):
            self.assertIn('<b>lägga märke till</b> → uppmärksamma', rendered)
            self.assertEqual(rendered.count('<idx:entry '), 2)
            self.assertEqual(rendered.count('<idx:orth value="lägga märke till">'), 1)
            self.assertIn('<idx:iform value="la" exact="yes" />', rendered)
            self.assertIn('<idx:iform value="lade" exact="yes" />', rendered)

    def test_expression_guides_follow_only_unambiguous_explicit_verb_references(self):
        def entry(form, pos, inflection="", definition=""):
            node = ET.Element("lemma-entry", {"source-kind": "lexin"})
            for tag, value in (("form", form), ("pos", pos), ("inflection", inflection)):
                ET.SubElement(node, tag).text = value
            ET.SubElement(ET.SubElement(node, "lexeme"), "definition").text = definition
            return node

        for form, target, paradigm, phrase in [
            ("kom", "kommer", "kom kommit kom! komma", "kommer på"),
            ("höll", "håller", "höll hållit håll! hålla", "håller med"),
        ]:
            with self.subTest(form=form):
                owner = entry(target, "verb", paradigm, "källbetydelse")
                redirect = entry(form, f"se {target}")
                expression = entry(phrase, "verb", definition="uttryckets betydelse")
                lemmas = [owner, redirect, expression]
                before = [(ET.tostring(node), transform.lemma_source_hash(node)) for node in lemmas]
                index = discover_expressions(lemmas, frequencies={})
                self.assertEqual(index[id(redirect)], index[id(owner)])
                baseline = transform.render_entry(redirect, 1)
                rendered = transform.render_entry(redirect, 1, expressions=index[id(redirect)])
                self.assertEqual(rendered.split("</idx:orth>")[0], baseline.split("</idx:orth>")[0])
                self.assertEqual([(ET.tostring(node), transform.lemma_source_hash(node)) for node in lemmas], before)
                output = io.StringIO()
                transform.render_dictionary(iter(lemmas), output)
                with tempfile.TemporaryDirectory(dir=".") as tmp:
                    paths = transform.render_dictionary_files(iter(lemmas), Path(tmp), max_bytes=2000)
                    split = "".join(path.read_text(encoding="utf-8") for path in paths)
                for document in (output.getvalue(), split):
                    alias_entry = document.split(f'<idx:orth value="{form}">', 1)[1].split("</idx:entry>", 1)[0]
                    self.assertIn("uttryckets betydelse", alias_entry)
                    self.assertIn(f"se {target}", alias_entry)
                    self.assertNotIn("källbetydelse", alias_entry)

                for extra in [
                    entry(form + " 2", "subst."),
                    entry(target + " 2", "verb", paradigm),
                    entry(target, "subst."),
                ]:
                    self.assertNotIn(id(redirect), discover_expressions([*lemmas, extra], frequencies={}))
                for bad_form, bad_pos in [
                    (form + " 1", f"se {target}"),
                    ("okänd", f"se {target}"),
                    (form, f"se {target} 1"),
                    (form, f"se {target}, annat"),
                    (form, "se annat"),
                    (form, "subst."),
                ]:
                    bad = entry(bad_form, bad_pos)
                    self.assertNotIn(id(bad), discover_expressions([owner, bad, expression], frequencies={}))
                owner.find("form").text = target + " 1"
                self.assertNotIn(id(redirect), discover_expressions(lemmas, frequencies={}))

    def test_lookup_form_strips_lexin_markup(self):
        self.assertEqual(transform.lookup_form("abort~rådgivning 2"), "abortrådgivning")
        self.assertEqual(transform.lookup_form("arbetsmarknads~institut (AMI)"), "arbetsmarknadsinstitut")
        self.assertEqual(transform.lookup_form("allihop(a)"), "allihop")
        self.assertEqual(transform.split_headword("absolut 1"), ("absolut", "1"))

    def test_inflections_expand_alternatives_and_compound_prefixes(self):
        self.assertEqual(
            transform.inflection_forms("abcet (el. abct) abcn (el. abc) abcna", "abc"),
            ["abcet", "abct", "abcn", "abcna"],
        )
        self.assertEqual(
            transform.inflection_forms("-rådgivningen -rådgivningar", "abort~rådgivning"),
            ["abortrådgivningen", "abortrådgivningar"],
        )
        self.assertEqual(transform.inflection_forms("den det absoluta", "absolut 1"), ["absoluta"])
        self.assertEqual(transform.inflection_forms("ett aber", "aber"), [])
        self.assertEqual(transform.inflection_forms("en action", "action"), [])
        self.assertEqual(
            transform.inflection_forms("androg andragit andra(g)! andra(ga)", "andrar"),
            ["androg", "andragit", "andra", "andrag", "andraga"],
        )
        self.assertEqual(transform.inflection_forms("(el. bed!) be!)", "ber"), ["bed", "be"])
        self.assertEqual(
            transform.inflection_forms("-stugan -stugor", "gille(s)~stuga"),
            ["gillestugan", "gillesstugan", "gillestugor", "gillesstugor"],
        )
        self.assertEqual(transform.inflection_forms("-litrar)na", "centi~liter"), ["centilitrarna"])
        self.assertEqual(
            transform.inflection_forms("-kassan -kassor", "A-kassa"),
            ["A-kassan", "A-kassor"],
        )
        self.assertEqual(
            transform.inflection_forms("-nämnde -nämnt -nämn! -nämna", "benämner"),
            ["benämnde", "benämnt", "benämn", "benämna"],
        )
        self.assertEqual(transform.inflection_forms("driften -er", "drift"), ["driften", "drifter"])
        self.assertEqual(
            transform.inflection_forms("-mannen -män -männen", "rikeman"),
            ["rikemannen", "rikemän", "rikemännen"],
        )
        self.assertEqual(
            transform.inflection_forms("-vänligt -vänliga", "-vänlig"),
            ["-vänligt", "-vänliga"],
        )

    def test_inflections_preserve_multiword_verb_tail(self):
        self.assertEqual(
            transform.inflection_forms("skyndade skyndat skynda(!)", "skyndar på", "verb"),
            ["skyndade på", "skyndat på", "skynda på"],
        )
        self.assertEqual(
            transform.inflection_forms("snodde snott sno", "snor sig", "verb"),
            ["snodde sig", "snott sig", "sno sig"],
        )
        self.assertEqual(transform.verb_phrase_tail("au pair", "subst."), "")
        self.assertEqual(transform.inflection_forms("au pairen", "au pair", "subst."), ["au pairen"])
        self.assertEqual(
            transform.inflection_forms("trappade trappat trappa(!)", "trappar upp", "subst."),
            ["trappade upp", "trappat upp", "trappa upp"],
        )
        self.assertEqual(
            transform.inflection_forms("skilde skilt skilj! skilja", "skiljer sig 1", "se skils"),
            ["skilde sig", "skilt sig", "skilj sig", "skilja sig"],
        )
        self.assertEqual(
            transform.inflection_forms("checkade checkat checka(!)+in", "checkar in", "verb"),
            ["checkade in", "checkat in", "checka in"],
        )

    def test_inflections_exclude_labels_without_losing_alternatives(self):
        self.assertEqual(
            transform.inflection_forms("komp.: bättre superlativ: bäst", "bra", "adj."),
            ["bättre", "bäst"],
        )
        self.assertEqual(
            transform.inflection_forms("dagen (vard. även dan) dagar (vard. även dar)", "dag", "subst."),
            ["dagen", "dan", "dagar", "dar", "dagarna", "darna"],
        )
        self.assertEqual(transform.inflection_forms("niten niter/ar", "nit"), ["niten", "niter", "nitar"])
        self.assertEqual(transform.inflection_forms("TV:n", "TV"), ["TV:n"])

    def test_nouns_gain_regular_definite_plural_forms(self):
        self.assertEqual(
            transform.inflection_forms("handen händer", "hand", "subst."),
            ["handen", "händer", "händerna"],
        )
        self.assertEqual(
            transform.inflection_forms("vågen vågor", "våg", "subst."),
            ["vågen", "vågor", "vågorna"],
        )
        self.assertEqual(
            transform.inflection_forms("klarare", "klar", "adj."),
            ["klarare"],
        )

    def test_compounds_become_entries_and_inherit_final_element_inflections(self):
        kopp = ET.fromstring(
            """
            <lemma-entry>
                <form>kopp</form><inflection>koppen koppar</inflection><pos>subst.</pos>
                <lexeme><definition>liten skål</definition><compound>kaffekopp</compound></lexeme>
            </lemma-entry>
            """
        )
        generated = transform.build_compound_lemmas([kopp])

        self.assertEqual(len(generated), 1)
        self.assertEqual(transform.child_text(generated[0], "form"), "kaffekopp")
        self.assertEqual(
            transform.inflection_forms(
                transform.child_text(generated[0], "inflection"), "kaffekopp", "subst."
            ),
            ["kaffekoppen", "kaffekoppar", "kaffekopparna"],
        )
        rendered = transform.render_entry(generated[0], 1)
        self.assertIn("Sammansättning: kaffe + kopp", rendered)
        self.assertIn('<idx:iform value="kaffekoppen" exact="yes" />', rendered)

    def test_ambiguous_compound_keeps_hash_but_not_guessed_final_or_inflections(self):
        lemmas = [
            ET.fromstring(
                f"<lemma-entry><form>bank {number}</form><inflection>banken {plural}</inflection>"
                f"<pos>subst.</pos><lexeme><definition>{meaning}</definition></lexeme></lemma-entry>"
            )
            for number, plural, meaning in [(1, "bankar", "sandrygg"), (2, "banker", "företag")]
        ]
        lemmas.append(ET.fromstring(
            "<lemma-entry><form>affär</form><lexeme><definition>uppgörelse</definition>"
            "<compound>affärs~bank -en</compound></lexeme></lemma-entry>"
        ))
        compound, = transform.build_compound_lemmas(lemmas)
        rendered = transform.render_entry(compound, 1)
        self.assertIn('value="affärsbanken"', rendered)
        self.assertNotIn("affärsbankar", rendered)
        self.assertNotIn("affärsbanker", rendered)
        self.assertNotIn("Efterledet bank", rendered)
        self.assertEqual(
            transform.lemma_source_hash(compound),
            "3d9dae82dc4cdadf34b3ffaafe04179f15c74ec5adcf19b58f9174feb598fbbd",
        )

    def test_tilde_compound_inherits_explicit_final_element(self):
        station = ET.fromstring(
            """
            <lemma-entry>
                <form>station</form><inflection>stationen stationer</inflection><pos>subst.</pos>
                <lexeme><definition>hållplats för tåg</definition></lexeme>
            </lemma-entry>
            """
        )
        railway = ET.fromstring(
            """
            <lemma-entry>
                <form>järnväg</form><inflection>järnvägen järnvägar</inflection><pos>subst.</pos>
                <lexeme><definition>bana för tåg</definition><compound>järnvägs~station -en</compound></lexeme>
            </lemma-entry>
            """
        )

        generated = transform.build_compound_lemmas([station, railway])
        compound = next(item for item in generated if transform.child_text(item, "form") == "järnvägsstation")
        forms = transform.inflection_forms(
            transform.child_text(compound, "inflection"), "järnvägsstation", "subst."
        )

        self.assertEqual(forms, ["järnvägsstationen", "järnvägsstationer", "järnvägsstationerna"])

    def test_compound_field_fragments_reconstruct_full_forms(self):
        self.assertEqual(
            transform.compound_field_inflections("abnormitet -en", "abnormitet"),
            ["abnormiteten"],
        )
        self.assertEqual(
            transform.compound_field_inflections("abonnent~nummer -~numret", "abonnentnummer"),
            ["abonnentnumret"],
        )
        self.assertEqual(transform.compound_field_headword("dubbel~LP:n"), ("", ""))

    def test_render_entry_indexes_inflected_multiword_verbs(self):
        lemma = ET.fromstring(
            """
            <lemma-entry>
                <form>skyndar på</form>
                <pronunciation>$yn:darpÅ:</pronunciation>
                <inflection>skyndade skyndat skynda(!)</inflection>
                <pos>verb</pos>
                <lexeme><definition>(få att) öka takten</definition></lexeme>
            </lemma-entry>
            """
        )

        entry = transform.render_entry(lemma, 1)

        self.assertIn('<idx:orth value="skyndar på"><b>skyndar på</b>', entry)
        self.assertIn('<idx:iform value="skynda på" exact="yes" />', entry)
        self.assertNotIn('<idx:iform value="skynda"', entry)
        self.assertIn('<p class="forms"><i>Former:</i> skyndade på · skyndat på · skynda på</p>', entry)

    def test_literal_lookups_preserve_phrases_and_deduplicate_exact_diacritics(self):
        lemma = ET.fromstring(
            "<lemma-entry><form>går</form><pos>verb</pos><inflection>gick gått gå</inflection>"
            "<lookup>gå</lookup><lookup>ga\u030a</lookup><lookup>ga</lookup><lookup>går</lookup><lookup>komp.:</lookup>"
            "<lookup>gick &amp; såg</lookup><lookup>gick &amp; såg</lookup></lemma-entry>"
        )
        entry = transform.render_entry(lemma, 1)
        self.assertEqual(entry.count('<idx:iform value="gå" exact="yes" />'), 1)
        self.assertEqual(entry.count('<idx:iform value="ga" exact="yes" />'), 1)
        self.assertEqual(entry.count('<idx:iform value="gick &amp; såg" exact="yes" />'), 1)
        self.assertNotIn('<idx:iform value="går"', entry)
        self.assertNotIn('<idx:iform value="såg"', entry)
        self.assertNotIn("komp.:", entry)

    def test_render_entry_escapes_text_and_adds_kindle_lookup_tags(self):
        lemma = ET.fromstring(
            """
            <lemma-entry>
                <form>å 1</form>
                <pronunciation>a</pronunciation>
                <inflection>ån åar</inflection>
                <pos>subst.</pos>
                <lexeme>
                    <definition>A &amp; B</definition>
                    <example>2 &lt; 3</example>
                </lexeme>
            </lemma-entry>
            """
        )

        entry = transform.render_entry(lemma, 7)

        self.assertIn('<idx:entry name="swedish" scriptable="yes" spell="yes" id="7">', entry)
        self.assertIn('<idx:orth value="å"><b>å</b><sup>1</sup>', entry)
        self.assertIn('<idx:iform value="ån" exact="yes" />', entry)
        self.assertIn("<p>A &amp; B</p>", entry)
        self.assertIn('<li class="example"><em>2 &lt; 3</em></li>', entry)

    def test_render_entry_adds_optional_headword_variants(self):
        lemma = ET.fromstring(
            """
            <lemma-entry>
                <form>allihop(a)</form>
                <pronunciation></pronunciation>
                <inflection></inflection>
                <pos>pron.</pos>
                <lexeme><definition>alla</definition></lexeme>
            </lemma-entry>
            """
        )

        entry = transform.render_entry(lemma, 1)

        self.assertIn('<idx:orth value="allihop"><b>allihop(a)</b>', entry)
        self.assertIn('<idx:iform value="allihopa" exact="yes" />', entry)

    def test_render_entry_skips_empty_source_stub(self):
        lemma = ET.fromstring("<lemma-entry><form>akne</form><lexeme /></lemma-entry>")

        self.assertEqual(transform.render_entry(lemma, 1), "")

    def test_render_entry_strips_lexin_tildes_from_metadata(self):
        lemma = ET.fromstring(
            """
            <lemma-entry>
                <form>bondpermis</form>
                <pronunciation>2bOn:dper:mis:</pronunciation>
                <pos>se bond~permission</pos>
            </lemma-entry>
            """
        )

        entry = transform.render_entry(lemma, 1)

        self.assertIn("<i>se bondpermission</i>", entry)
        self.assertNotIn("~", entry)

    def test_render_lexeme_strips_lexin_tildes_from_visible_text(self):
        lexeme = ET.fromstring(
            """
            <lexeme>
                <definition>abonnent~nummer &amp; register</definition>
                <usage>telefon~språk</usage>
                <comment>kund~uppgift</comment>
                <example>skriv abonnent~numret</example>
                <idiom>slå upp ett ~nummer</idiom>
                <compound>abonnent~nummer -~numret</compound>
            </lexeme>
            """
        )

        rendered = transform.render_lexeme(lexeme)

        self.assertNotIn("~", rendered)
        self.assertIn("abonnentnummer &amp; register (telefonspråk)", rendered)
        self.assertIn("Sammansättning: abonnentnummer -numret", rendered)

    def test_render_lexeme_strips_caret_cross_reference_markup(self):
        lexeme = ET.fromstring(
            "<lexeme><definition>motsats ^konkret^</definition>"
            "<comment>se även ^befogenhet^</comment></lexeme>"
        )

        rendered = transform.render_lexeme(lexeme)

        self.assertIn("motsats konkret", rendered)
        self.assertIn("se även befogenhet", rendered)
        self.assertNotIn("^", rendered)

    def test_illustrations_drop_without_hiding_other_source_notes(self):
        lexeme = ET.fromstring(
            "<lexeme><definition>bild av en byggnad</definition>"
            "<definition_comm>bild 1:2, 2:4-5</definition_comm>"
            "<definition_comm>motsats ^mörker^; bild 12:24</definition_comm></lexeme>"
        )
        rendered = transform.render_lexeme(lexeme)
        self.assertIn("bild av en byggnad", rendered)
        self.assertIn("motsats mörker", rendered)
        self.assertNotIn("bild 1", rendered)
        self.assertEqual(rendered.count("Definitionskommentar"), 1)

    def test_phrase_like_compound_fields_do_not_become_one_word_entries(self):
        parent = ET.fromstring(
            """
            <lemma-entry><form>blodkropp</form><pos>subst.</pos><lexeme>
              <definition>cell i blodet</definition>
              <compound>röda blodkroppar</compound>
              <compound>röd~blodkropp -en</compound>
            </lexeme></lemma-entry>
            """
        )

        generated = transform.build_compound_lemmas([parent])
        forms = [transform.child_text(lemma, "form") for lemma in generated]

        self.assertNotIn("röda", forms)
        self.assertIn("rödblodkropp", forms)

    def test_comma_list_keeps_transparent_compound_of_parent(self):
        parent = ET.fromstring(
            """
            <lemma-entry><form>fusk</form><pos>subst.</pos><lexeme>
              <definition>oärligt beteende</definition>
              <compound>skattefusk, valfusk</compound>
            </lexeme></lemma-entry>
            """
        )

        generated = transform.build_compound_lemmas([parent])

        self.assertEqual([transform.child_text(lemma, "form") for lemma in generated], ["skattefusk"])

    def test_render_document_wraps_entries_in_frameset(self):
        lemma = ET.fromstring(
            """
            <lemma-entry>
                <form>a</form>
                <pronunciation>a</pronunciation>
                <inflection></inflection>
                <pos>subst.</pos>
                <lexeme><definition>första bokstaven</definition></lexeme>
            </lemma-entry>
            """
        )
        out = io.StringIO()

        transform.render_dictionary([lemma], out)

        self.assertIn("<body>\n<mbp:frameset>", out.getvalue())
        self.assertIn("</mbp:frameset>", out.getvalue())

    def test_render_document_sorts_entries_by_swedish_lookup_order(self):
        lemmas = [
            ET.fromstring("<lemma-entry><form>å</form><pronunciation></pronunciation><inflection></inflection><pos></pos><lexeme><definition>å</definition></lexeme></lemma-entry>"),
            ET.fromstring("<lemma-entry><form>z</form><pronunciation></pronunciation><inflection></inflection><pos></pos><lexeme><definition>z</definition></lexeme></lemma-entry>"),
            ET.fromstring("<lemma-entry><form>a</form><pronunciation></pronunciation><inflection></inflection><pos></pos><lexeme><definition>a</definition></lexeme></lemma-entry>"),
            ET.fromstring("<lemma-entry><form>ä</form><pronunciation></pronunciation><inflection></inflection><pos></pos><lexeme><definition>ä</definition></lexeme></lemma-entry>"),
            ET.fromstring("<lemma-entry><form>ö</form><pronunciation></pronunciation><inflection></inflection><pos></pos><lexeme><definition>ö</definition></lexeme></lemma-entry>"),
        ]
        out = io.StringIO()

        transform.render_dictionary(lemmas, out)
        rendered = out.getvalue()

        self.assertLess(rendered.index('value="a"'), rendered.index('value="z"'))
        self.assertLess(rendered.index('value="z"'), rendered.index('value="å"'))
        self.assertLess(rendered.index('value="å"'), rendered.index('value="ä"'))
        self.assertLess(rendered.index('value="ä"'), rendered.index('value="ö"'))

    def test_decode_word_stress_on_real_lexin_transcriptions(self):
        cases = [
            ("abånemA@:", "Betoningen ligger på sista stavelsen."),  # abonnemang
            ("2fÖ:rmida:(ge)n", "Ordet har grav accent, med betoning på första stavelsen."),  # förmiddagen
            ("2A:in:kÅm:st", "Ordet har grav accent, med betoning på första stavelsen."),  # A-inkomst
            ("gabar+dI:n", "Betoningen ligger på sista stavelsen."),  # gabardin
        ]
        for pronunciation, expected in cases:
            self.assertEqual(transform.decode_word_stress(pronunciation), expected, pronunciation)

    def test_decode_word_stress_skips_monosyllables_and_default_stress(self):
        self.assertEqual(transform.decode_word_stress(""), "")
        self.assertEqual(transform.decode_word_stress("fi:n"), "")  # monosyllabic
        self.assertEqual(transform.decode_word_stress("2glA:d"), "")  # monosyllabic even with leading 2
        self.assertEqual(transform.decode_word_stress("fA:bel"), "")  # acute, first-syllable stress: default, not flagged
        self.assertEqual(transform.decode_word_stress("bageri:"), "")  # no marked stress at all -- ambiguous, skipped

    def test_lexin_to_ipa_on_real_transcriptions(self):
        cases = [
            ("", ""),
            ("fi:n", "/fiːn/"),
            ("abånemA@:", "/abɔnɛmˈaŋː/"),
            ("2fÖ:rmida:(ge)n", "/fˈøːrmˌɪdɑː(gɛ)n/"),
            ("2A:in:kÅm:st", "/ˈɑːˌɪnːkɔmːst/"),
            ("gabar+dI:n", "/gabardˈiːn/"),
        ]
        for pronunciation, expected in cases:
            self.assertEqual(transform.lexin_to_ipa(pronunciation), expected, pronunciation)

    def test_decode_valency_on_real_patterns(self):
        cases = [
            ("A &", "abdikerar", "någon abdikerar"),
            ("& (om x/att+SATS)", "undrar", "undrar (om något eller att + en bisats)"),
            ("& (mot A för/om x)", "kämpar", "kämpar (mot någon för eller om något)"),
            ("& (till x); & mot B", "byter", "byter (till något), byter mot någon"),
            ("A & om B/x/att+INF", "tycker", "någon tycker om någon annan eller något eller att + en infinitiv"),
            ("A (och B) &", "samarbetar", "någon (och någon annan) samarbetar"),
            ("& (om x/ att + S)", "informerar", "informerar (om något eller att + en bisats)"),
        ]
        for valency, headword, expected in cases:
            self.assertEqual(transform.decode_valency(valency, headword), expected, valency)

    def test_render_lexeme_decodes_valency_using_headword(self):
        lexeme = ET.fromstring("<lexeme><definition>avgå</definition><valency>A &amp;</valency></lexeme>")

        rendered = transform.render_lexeme(lexeme, "abdikerar")

        self.assertIn('<p class="valency">någon abdikerar</p>', rendered)
        self.assertNotIn("Valens", rendered)

    def test_load_lexin_english_glosses_orders_by_variant_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "swe_eng.xml"
            path.write_text(
                '<Dictionary BaseLang="Swedish" TargetLang="English">'
                '<Word Value="prova" Type="verb" VariantID="2">'
                '<TargetLang><Translation>rehearse</Translation></TargetLang></Word>'
                '<Word Value="prova" Type="verb" VariantID="1">'
                '<TargetLang><Translation>try</Translation><Synonym>test</Synonym></TargetLang></Word>'
                '</Dictionary>',
                encoding="utf-8",
            )
            glosses = transform.load_lexin_english_glosses(path)
            self.assertEqual(glosses[("prova", "verb")], [["try", "test"], ["rehearse"]])

    def test_load_lexin_english_glosses_missing_path_returns_empty(self):
        self.assertEqual(transform.load_lexin_english_glosses(None), {})
        self.assertEqual(transform.load_lexin_english_glosses(Path("/no/such/file.xml")), {})

    def test_verified_english_alignment_uses_meanings_and_falls_back_safely(self):
        lemmas = [ET.fromstring(
            "<lemma-entry><form>prova</form><pos>verb</pos>"
            "<lexeme><definition>testa</definition></lexeme>"
            "<lexeme><definition>repetera</definition></lexeme></lemma-entry>"
        )]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "swe_eng.xml"
            report = Path(tmp) / "report.json"
            path.write_text(
                '<Dictionary><Word Value="prova" Type="verb" Variant="1" VariantID="2">'
                '<BaseLang><Meaning>repetera</Meaning></BaseLang><TargetLang><Translation>rehearse</Translation></TargetLang></Word>'
                '<Word Value="prova" Type="verb" Variant="1" VariantID="1">'
                '<BaseLang><Meaning>testa</Meaning></BaseLang><TargetLang><Translation>try</Translation></TargetLang></Word></Dictionary>',
                encoding="utf-8",
            )
            aligned = transform.align_lexin_english_glosses(lemmas, path, report)
            self.assertEqual(aligned[("prova", "verb", "")]["per_sense"], ["try", "rehearse"])
            self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["verified_senses"], 2)

            path.write_text(path.read_text(encoding="utf-8").replace("repetera", "öva"), encoding="utf-8")
            partial = transform.align_lexin_english_glosses(lemmas, path, report)
            self.assertEqual(partial[("prova", "verb", "")]["per_sense"], ["try", ""])
            self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["partial_entries"], 1)
            rendered = transform.render_entry(lemmas[0], 1, english_glosses=partial)
            self.assertEqual(rendered.count("Engelska:"), 1)
            self.assertNotIn("rehearse", rendered)
            self.assertLess(rendered.index("try"), rendered.index("repetera"))

            lemmas[0].findall("lexeme/definition")[1].text = "testa"
            fallback = transform.align_lexin_english_glosses(lemmas, path)
            self.assertIsNone(fallback[("prova", "verb", "")]["per_sense"])
            self.assertEqual(fallback[("prova", "verb", "")]["status"], "entry-level-fallback")

    def test_resolve_english_glosses_per_sense_when_counts_match(self):
        glosses = {("prova", "verb"): [["try", "test"], ["rehearse"]]}
        per_sense, entry_level = transform.resolve_english_glosses(glosses, "prova", "verb", 2)
        self.assertEqual(per_sense, ["try, test", "rehearse"])
        self.assertEqual(entry_level, "")

    def test_resolve_english_glosses_falls_back_to_entry_level_on_mismatch(self):
        glosses = {("prova", "verb"): [["try", "test"], ["rehearse"]]}
        per_sense, entry_level = transform.resolve_english_glosses(glosses, "prova", "verb", 1)
        self.assertIsNone(per_sense)
        self.assertEqual(entry_level, "try, test, rehearse")

    def test_resolve_english_glosses_caps_at_five_and_dedupes(self):
        glosses = {("mångsidig", "adj."): [["a", "b", "a", "c", "d", "e", "f"]]}
        per_sense, entry_level = transform.resolve_english_glosses(glosses, "mångsidig", "adj.", 0)
        self.assertIsNone(per_sense)
        self.assertEqual(entry_level, "a, b, c, d, e")

    def test_resolve_english_glosses_not_found_returns_empty(self):
        per_sense, entry_level = transform.resolve_english_glosses({}, "obefintlig", "subst.", 1)
        self.assertIsNone(per_sense)
        self.assertEqual(entry_level, "")

    def test_render_entry_shows_per_sense_gloss_when_aligned(self):
        lemma = ET.fromstring(
            "<lemma-entry><form>prova</form><inflection>provade provat</inflection><pos>verb</pos>"
            "<lexeme><definition>testa</definition></lexeme>"
            "<lexeme><definition>repetera</definition></lexeme></lemma-entry>"
        )
        glosses = {("prova", "verb"): [["try", "test"], ["rehearse"]]}

        rendered = transform.render_entry(lemma, 1, None, glosses)

        self.assertIn('<p class="gloss-en"><i>Engelska:</i> try, test</p>', rendered)
        self.assertIn('<p class="gloss-en"><i>Engelska:</i> rehearse</p>', rendered)
        self.assertLess(rendered.index("testa"), rendered.index("try, test"))

    def test_render_entry_shows_entry_level_gloss_on_sense_count_mismatch(self):
        lemma = ET.fromstring(
            "<lemma-entry><form>prova</form><inflection>provade provat</inflection><pos>verb</pos>"
            "<lexeme><definition>testa</definition></lexeme></lemma-entry>"
        )
        glosses = {("prova", "verb"): [["try", "test"], ["rehearse"]]}

        rendered = transform.render_entry(lemma, 1, None, glosses)

        self.assertIn('<p class="gloss-en"><i>Engelska:</i> try, test, rehearse</p>', rendered)
        self.assertLess(rendered.index("</idx:orth>"), rendered.index("gloss-en"))
        self.assertLess(rendered.index("gloss-en"), rendered.index("<p>testa</p>"))

    def test_build_idiom_lemmas_synthesizes_entry_from_inline_gloss(self):
        parent = ET.fromstring(
            "<lemma-entry><form>trumma</form><pos>subst.</pos>"
            '<lexeme><definition>musikinstrument</definition>'
            '<idiom>slå på stora trumman ("skryta mycket")</idiom></lexeme></lemma-entry>'
        )
        generated, idiom_glosses = transform.build_idiom_lemmas([parent])

        self.assertEqual(len(generated), 1)
        self.assertEqual(transform.child_text(generated[0], "form"), "slå på stora trumman")
        self.assertEqual(transform.child_text(generated[0], "pos"), "uttryck")
        self.assertEqual(transform.child_text(generated[0], "lexeme/definition"), "skryta mycket")
        self.assertIn("Se trumma:", transform.child_text(generated[0], "lexeme/comment"))
        self.assertEqual(idiom_glosses, {})

    def test_build_idiom_lemmas_skips_idioms_without_inline_gloss_and_duplicates(self):
        parent = ET.fromstring(
            "<lemma-entry><form>trumma</form><pos>subst.</pos>"
            "<lexeme><definition>musikinstrument</definition>"
            "<idiom>en fras utan glansning</idiom>"
            '<idiom>trumma ("samma som huvudordet")</idiom></lexeme></lemma-entry>'
        )
        generated, _ = transform.build_idiom_lemmas([parent])
        self.assertEqual(generated, [])

    def test_build_idiom_lemmas_attaches_native_english_translation(self):
        parent = ET.fromstring(
            "<lemma-entry><form>trumma</form><pos>subst.</pos>"
            '<lexeme><definition>musikinstrument</definition>'
            '<idiom>slå på stora trumman ("skryta mycket")</idiom></lexeme></lemma-entry>'
        )
        english_idioms = {("trumma", 'slå på stora trumman ("skryta mycket")'): "beat your own drum"}

        generated, idiom_glosses = transform.build_idiom_lemmas([parent], english_idioms)

        self.assertEqual(idiom_glosses, {("slå på stora trumman", "uttryck"): [["beat your own drum"]]})

    def test_load_lexin_english_idiom_glosses_matches_by_shared_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "swe_eng.xml"
            path.write_text(
                '<Dictionary BaseLang="Swedish" TargetLang="English">'
                '<Word Value="trumma" Type="subst.">'
                '<BaseLang><Idiom ID="1">slå på stora trumman ("skryta mycket")</Idiom></BaseLang>'
                '<TargetLang><Idiom ID="1">beat your own drum</Idiom></TargetLang>'
                "</Word></Dictionary>",
                encoding="utf-8",
            )
            result = transform.load_lexin_english_idiom_glosses(path)
            self.assertEqual(result, {("trumma", 'slå på stora trumman ("skryta mycket")'): "beat your own drum"})

    def test_prepared_lemmas_includes_idiom_entries_and_merges_glosses(self):
        parent = ET.fromstring(
            "<lemma-entry><form>trumma</form><pos>subst.</pos>"
            '<lexeme><definition>musikinstrument</definition>'
            '<idiom>slå på stora trumman ("skryta mycket")</idiom></lexeme></lemma-entry>'
        )
        english_idioms = {("trumma", 'slå på stora trumman ("skryta mycket")'): "beat your own drum"}
        english_glosses: dict = {}

        items = transform.prepared_lemmas([parent], None, english_glosses, english_idioms)

        idiom_forms = [transform.child_text(lemma, "form") for lemma, _ in items if transform.child_text(lemma, "pos") == "uttryck"]
        self.assertEqual(idiom_forms, ["slå på stora trumman"])
        self.assertEqual(english_glosses[("slå på stora trumman", "uttryck", "")]["per_sense"], ["beat your own drum"])

    def test_render_entry_merges_approved_idiom_sense(self):
        lemma = ET.fromstring(
            '<lemma-entry><form>a och o</form><pos>uttryck</pos>'
            '<lexeme><definition>det viktigaste</definition></lexeme></lemma-entry>'
        )
        sense = ET.fromstring(
            '<sense id="idiom-1" kind="enrichment">'
            '<expanded-definition>Det som är allra viktigast.</expanded-definition>'
            '<example>Sömn är a och o.</example></sense>'
        )
        rendered = transform.render_entry(lemma, 1, {"senses": {"idiom-1": [sense]}})
        self.assertIn("Det som är allra viktigast.", rendered)
        self.assertIn("Sömn är a och o.", rendered)

    def test_omission_report_includes_all_skips_and_checks_only_emitted_lookup_keys(self):
        lemmas = [
            ET.fromstring(
                f'<lemma-entry source-kind="lexin" legacy-hash="source-{number}">'
                f"<form>{form}</form><lexeme /></lemma-entry>"
            )
            for number, form in enumerate(("", "koppar", "CAFÉ", "socker &amp; salt", "saknas"))
        ]
        lemmas.extend([
            ET.fromstring(
                '<lemma-entry source-kind="lexin"><form>kopp</form><pos>subst.</pos>'
                '<inflection>koppen koppar</inflection><lookup>socker &amp; salt</lookup></lemma-entry>'
            ),
            ET.fromstring(
                '<lemma-entry source-kind="lexin"><form>cafe\u0301</form><pos>subst.</pos></lemma-entry>'
            ),
        ])
        before = [ET.tostring(lemma) for lemma in lemmas]
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            directory = Path(tmp)
            baseline = transform.render_dictionary_files(lemmas, directory / "baseline", max_bytes=1200)
            report_path = directory / "reports" / "omissions.json"
            paths = transform.render_dictionary_files(
                iter(lemmas), directory / "reported", max_bytes=1200, omission_report=report_path,
            )
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual([path.name for path in paths], [path.name for path in baseline])
            self.assertEqual([path.read_bytes() for path in paths], [path.read_bytes() for path in baseline])
            self.assertEqual(
                (directory / "reported" / "dictionary.css").read_bytes(),
                (directory / "baseline" / "dictionary.css").read_bytes(),
            )
            for name, rendered_paths in (("baseline", baseline), ("reported", paths)):
                output = directory / name
                (output / "copyright.html").write_text("<html />", encoding="utf-8")
                opf = output / "svsv.opf"
                with opf.open("w", encoding="utf-8") as stream:
                    transform.render_opf(rendered_paths, stream)
                transform.write_epub(rendered_paths, opf, output / "svsv.epub")
            self.assertEqual(
                (directory / "baseline" / "svsv.epub").read_bytes(),
                (directory / "reported" / "svsv.epub").read_bytes(),
            )

        self.assertEqual([ET.tostring(lemma) for lemma in lemmas], before)
        self.assertEqual((report["inventory_entries"], report["rendered_entries"], report["omitted_entries"]),
                         (7, 2, 5))
        self.assertEqual((report["indexed_omissions"], report["unindexed_omissions"]), (3, 2))
        rows = {row["headword"]: row for row in report["omissions"]}
        for spelling in ("koppar", "CAFÉ", "socker & salt"):
            self.assertTrue(rows[spelling]["indexed"])
            self.assertEqual(rows[spelling]["alias"]["status"], "already-indexed")
        for spelling in ("", "saknas"):
            self.assertFalse(rows[spelling]["indexed"])
            self.assertEqual(rows[spelling]["alias"]["status"], "unresolved")
        self.assertEqual(rows[""]["reason"], "missing-form")
        self.assertEqual(rows["saknas"]["reason"], "no-visible-content")
        self.assertEqual(rows["koppar"]["source_hash"], "source-1")
        self.assertEqual(rows["koppar"]["source_kind"], "lexin")

    def test_cached_spelling_suggestions_are_report_only_and_serviett_stays_unresolved(self):
        source = Path(__file__).resolve().parents[1] / "data" / "sources" / "swe_eng.xml"
        if not source.is_file():
            self.skipTest("authoritative Lexin English cache is unavailable")
        lemmas = [
            ET.fromstring(f'<lemma-entry source-kind="lexin"><form>{spelling}</form><lexeme /></lemma-entry>')
            for spelling in ("all round", "maskara", "serviett")
        ]
        lemmas.extend(
            ET.fromstring(f'<lemma-entry source-kind="lexin"><form>{spelling}</form><pos>{pos}</pos></lemma-entry>')
            for spelling, pos in (("allround", "adj."), ("mascara", "subst."), ("servett", "subst."))
        )
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            directory = Path(tmp)
            report_path = directory / "omissions.json"
            paths = transform.render_dictionary_files(
                lemmas, directory, omission_report=report_path, alias_source=source,
            )
            report = json.loads(report_path.read_text(encoding="utf-8"))
            rendered = "".join(path.read_text(encoding="utf-8") for path in paths)
        rows = {row["headword"]: row for row in report["omissions"]}
        self.assertFalse(report["aliases_applied"])
        self.assertEqual(report["unindexed_omissions"], 3)
        for spelling, target, word_id in (("all round", "allround", "234"), ("maskara", "mascara", "9730")):
            alias = rows[spelling]["alias"]
            self.assertEqual((alias["status"], alias["target"], alias["target_indexed"]),
                             ("verified", target, True))
            self.assertTrue(any(item["word_id"] == word_id and item["value"] == spelling
                                and item["field"] == "BaseLang/Alternate" for item in alias["evidence"]))
            self.assertNotIn(f'value="{spelling}"', rendered)
        self.assertEqual(rows["serviett"]["alias"]["status"], "unresolved")
        self.assertNotIn("target", rows["serviett"]["alias"])
        self.assertNotIn('value="serviett"', rendered)

    def test_omission_report_does_not_guess_from_references_or_ambiguous_alternatives(self):
        lemma = ET.fromstring('<lemma-entry source-kind="lexin"><form>variant</form></lemma-entry>')
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            directory = Path(tmp)
            source = directory / "english.xml"
            report_path = directory / "omissions.json"
            cases = (
                None,
                '<Word ID="1" Value="variant"><BaseLang><Reference TYPE="see" VALUE="target" />'
                '</BaseLang></Word>',
                '<Word ID="2" Value="target"><BaseLang><Alternate>variant</Alternate></BaseLang></Word>'
                '<Word ID="3" Value="other"><BaseLang><Alternate>variant</Alternate></BaseLang></Word>',
            )
            for contents in cases:
                with self.subTest(contents=contents):
                    if contents is not None:
                        source.write_text(f"<Dictionary>{contents}</Dictionary>", encoding="utf-8")
                    transform.render_dictionary_files(
                        [lemma], directory, omission_report=report_path, alias_source=source,
                    )
                    report = json.loads(report_path.read_text(encoding="utf-8"))
                    self.assertEqual(report["omissions"][0]["alias"]["status"], "unresolved")
                    self.assertNotIn("target", report["omissions"][0]["alias"])
            transform.render_dictionary_files([], directory, omission_report=report_path, alias_source=source)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["omissions"], [])
            self.assertEqual(report["omitted_entries"], 0)

    def test_render_learner_sense_orders_nuance_fields(self):
        sense = ET.fromstring(
            '<sense id="lexin-1" kind="enrichment">'
            "<expanded-definition>Något som är vackert.</expanded-definition>"
            "<example>En fin dag.</example>"
            "<example-contrast>En vacker dag.</example-contrast>"
            "<usage-note>Ofta om något litet och prydligt.</usage-note>"
            '<nuance word="vacker">mer formellt, starkare</nuance>'
            '<nuance word="snygg">vardagligt</nuance>'
            "<contrast>ful</contrast>"
            "<collocation>en fin dag</collocation>"
            "<register>vardagligt</register>"
            "</sense>"
        )

        rendered = transform.render_learner_sense(sense)

        self.assertIn('<p class="learner-usage">Ofta om något litet och prydligt.</p>', rendered)
        self.assertIn("Nyanser: vacker (mer formellt, starkare) · snygg (vardagligt)", rendered)
        self.assertIn("Motsatser: ful · Vanliga kombinationer: en fin dag · Stil: vardagligt", rendered)
        positions = [
            rendered.index('<p class="learner">'),
            rendered.index('<p class="learner-usage">'),
            rendered.index("En fin dag."),
            rendered.index("En vacker dag."),
            rendered.index('<p class="learner-nuance">'),
            rendered.index('<p class="learner-notes">'),
        ]
        self.assertEqual(positions, sorted(positions))

    def test_entry_overview_renders_once_after_sense_list(self):
        lemma = ET.fromstring(
            "<lemma-entry><form>fin</form><inflection>fint fina</inflection><pos>adj.</pos>"
            "<lexeme><definition>vacker</definition></lexeme>"
            "<lexeme><definition>av hög kvalitet</definition></lexeme></lemma-entry>"
        )
        sense = ET.fromstring('<sense id="lexin-1" kind="enrichment"><expanded-definition>Vackert.</expanded-definition></sense>')
        enrichments = {"overview": "Fin kan också beskriva kvalitet.", "senses": {"lexin-1": [sense], "lexin-2": [sense]}}

        rendered = transform.render_entry(lemma, 1, enrichments)

        self.assertEqual(rendered.count('<p class="sense-overview">'), 1)
        self.assertLess(rendered.index("</ol>"), rendered.index("sense-overview"))

    def test_first_screen_shows_numbered_context_before_long_material(self):
        lemma = ET.fromstring(
            "<lemma-entry><form>får 2</form><pos>verb</pos><inflection>fick fått få</inflection>"
            "<lexeme><definition>ta emot</definition><construction>ngn får ngt</construction>"
            "<comment>En längre anmärkning.</comment></lexeme>"
            "<lexeme><definition>ha tillåtelse</definition><example>får jag gå?</example></lexeme>"
            "<lexeme><definition>vara tvungen</definition><cue>nu får du → måste</cue>"
            "<construction>någon får göra något</construction></lexeme>"
            "<lexeme><definition>uppleva</definition></lexeme></lemma-entry>"
        )
        rendered = transform.render_entry(lemma, 1, {
            "overview": "Den vanligaste betydelsen är att ta emot.",
            "word_family": [("mottagare", "tar emot")],
        })
        guide = rendered.split('<p class="sense-guide">')[1].split("</p>")[0]
        for cue in ("1.</b> någon får något → ta emot", "2.</b> får jag gå? → ha tillåtelse",
                    "3.</b> nu får du → måste", "4.</b> uppleva"):
            self.assertIn(cue, guide)
        self.assertIn("någon får göra något", rendered)
        self.assertNotIn("vanligaste", rendered)
        self.assertLess(rendered.index("sense-guide"), rendered.index("<ol>"))
        self.assertLess(rendered.index("</ol>"), rendered.index('id="detail-1-1"'))
        self.assertLess(rendered.index('id="detail-1-1"'), rendered.index("En längre anmärkning."))
        self.assertLess(rendered.index("</ol>"), rendered.index("word-family"))

    def test_source_examples_win_and_comparisons_stay_separate(self):
        lemma = ET.fromstring(
            "<lemma-entry><form>fin</form><lexeme><definition>vacker</definition>"
            "<example>en fin dag</example><comparison>en vacker kväll</comparison></lexeme></lemma-entry>"
        )
        sense = ET.fromstring(
            "<sense><example>En fin dag.</example><example-contrast>En vacker kväll!</example-contrast>"
            "<usage-note>Det är den vanligaste betydelsen.</usage-note></sense>"
        )
        rendered = transform.render_entry(lemma, 1, {"senses": {"lexin-1": [sense]}})
        self.assertEqual(rendered.casefold().count("en fin dag"), 1)
        self.assertEqual(rendered.casefold().count("en vacker kväll"), 1)
        self.assertIn('<p class="comparison"><i>Jämför:</i> en vacker kväll</p>', rendered)
        self.assertNotIn("learner-example", rendered)
        self.assertNotIn("vanligaste", rendered)
        self.assertIn('<i>Jämför:</i> En vacker kväll!', transform.render_learner_sense(sense))

    def test_pronunciation_hint_and_word_family_render_after_meta_and_overview(self):
        lemma = ET.fromstring(
            "<lemma-entry><form>abonnemang</form><pronunciation>abånemA@:</pronunciation><inflection>abonnemanget abonnemangen</inflection><pos>subst.</pos>"
            "<lexeme><definition>beställning</definition></lexeme></lemma-entry>"
        )
        enrichments = {"overview": "", "word_family": [("abonnera", "verb: att beställa")], "senses": {}}

        rendered = transform.render_entry(lemma, 1, enrichments)

        self.assertIn('<p class="pronunciation-hint">Betoningen ligger på sista stavelsen.</p>', rendered)
        self.assertIn('<p class="word-family">Ordfamilj: abonnera (verb: att beställa)</p>', rendered)
        self.assertLess(rendered.index("/abɔnɛmˈaŋː/"), rendered.index("pronunciation-hint"))
        self.assertLess(rendered.index("pronunciation-hint"), rendered.index("word-family"))
        self.assertNotIn("[abånemA@:]", rendered)

    def test_render_copyright_escapes_license_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "license.txt"
            path.write_text("LEXIN & <licens för åäö>", encoding="latin-1")
            out = io.StringIO()

            transform.render_copyright(path, out)

        self.assertIn("LEXIN &amp; &lt;licens för åäö&gt;", out.getvalue())


if __name__ == "__main__":
    unittest.main()
