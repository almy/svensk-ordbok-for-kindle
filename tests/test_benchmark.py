import hashlib
from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from benchmarks import benchmark


def epub_with(entries):
    epub = BytesIO()
    with ZipFile(epub, "w") as archive:
        archive.writestr("dictionary.xhtml", f"""
            <html xmlns="http://www.w3.org/1999/xhtml" xmlns:idx="urn:kindle">
            <body>{entries}</body></html>""")
    epub.seek(0)
    return epub


class CorpusTests(unittest.TestCase):
    def test_fiction_excludes_pm_rows_not_same_spelling_in_other_tags(self):
        rows = (
            ' "\tPAD\t|\t-\t100\t3.0\n'
            "Sa\u030ag\tVB.PRT.AKT\t|\t-\t3\t1.5\n"
            "såg\tNN.UTR\t|\t-\t2\t1.0\n"
            "Såg\tPM.NOM\t|\t-\t7\t3.5\n"
            "sag\tNN\t|\t-\t4\t2.0\n"
            "e-post\tNN\t|\t-\t10\t5.0\n"
            "en\tDT\t|\t-\t8\t4.0\n"
        )
        groups = benchmark.frequencies(BytesIO(rows.encode()), news=False)
        self.assertEqual(groups["content"], {"såg": 5, "sag": 4})
        result = benchmark.coverage(groups["all"], {"såg"})
        self.assertEqual(result["unique"]["rate"], 1 / 3)
        self.assertEqual(result["weighted"]["rate"], 5 / 17)
        self.assertEqual(result["top_misses"], [{"word": "en", "count": 8}, {"word": "sag", "count": 4}])

    def test_news_uses_last_column_and_separates_content_counts(self):
        rows = (
            "token\tPOS\tlemma\tSALDO sense\tlemgram\tcompound\tcount\r\n"
            "Idé\tNN\tidé\t\t\t\t9\r\n"
            "Så\tAB\t\t\t\t\t3\r\n"
            "så\tKN\t\t\t\t\t4\r\n"
            "fin\tJJ.POS\t\t\t\t\t1\r\n"
        )
        groups = benchmark.frequencies(BytesIO(rows.encode()), news=True)
        self.assertEqual(groups["content"], {"idé": 9, "så": 3, "fin": 1})
        self.assertEqual(groups["all"]["så"], 7)

    def test_refuses_invalid_download_and_invalid_cache(self):
        digest = hashlib.sha256(b"original").hexdigest()
        with patch.object(Path, "exists", return_value=False), \
                patch("benchmarks.benchmark.urlopen", return_value=BytesIO(b"unexpected")), \
                patch.object(Path, "write_bytes") as write:
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                benchmark.cached_archive(Path("build"), "source.zip", digest)
            write.assert_not_called()
        with patch.object(Path, "exists", return_value=True), \
                patch.object(Path, "open", return_value=BytesIO(b"corrupt")), \
                patch("benchmarks.benchmark.urlopen") as download:
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                benchmark.cached_archive(Path("build"), "source.zip", digest)
            download.assert_not_called()


class DictionaryTests(unittest.TestCase):
    def test_keeps_all_candidates_but_requires_headword_and_pos(self):
        epub = epub_with("""
            <idx:entry id="1"><idx:orth value="såg"/><p><i>subst.</i></p></idx:entry>
            <idx:entry id="2"><idx:orth value="ser"><idx:infl>
              <idx:iform value="såg"/><idx:iform value="Såg"/>
            </idx:infl></idx:orth><p class="gloss-en"><i>Engelska:</i> see</p>
            <p><i>verb</i></p></idx:entry>
            <idx:entry id="3"><idx:orth value="kommer på"><idx:infl>
              <idx:iform value="kom på"/>
            </idx:infl></idx:orth><p><i>verb</i></p></idx:entry>""")
        cases = [
            {"lookup": "såg", "expected_headword": "ser", "expected_pos": "verb"},
            {"lookup": "såg", "expected_headword": "såg", "expected_pos": "verb"},
            {"lookup": "Kom på", "expected_headword": "kommer på", "expected_pos": "verb"},
        ]
        index, report = benchmark.read_epub(epub, cases)
        self.assertEqual(index["såg"], 2)
        self.assertNotIn("kom", index)
        results = report["context"]["cases"]
        self.assertTrue(results[0]["collision"])
        self.assertEqual([r["expected_candidate"] for r in results], [True, False, True])

    def test_checks_primary_example_only_within_its_sense(self):
        epub = epub_with(f"""
            <idx:entry id="1"><idx:orth value="går"/>
            <p class="sense-guide">{"a" * 501}</p>
            <ol><li><ul>
              <li class="example"><em>hon går</em></li>
              <li class="learner-example">Hon går!</li>
            </ul></li><li><ul>
              <li class="example">Tåget går</li>
              <li class="learner-example">Hon går.</li>
              <li class="learner-example">Tåget går.</li>
            </ul></li></ol></idx:entry>
            <idx:entry id="2"><idx:orth value="får"/>
            <ul><li class="example">Får vi?</li></ul></idx:entry>""")
        _, report = benchmark.read_epub(epub, [])
        self.assertEqual(report["duplicate_primary_examples"], {"hits": 1, "total": 2, "rate": 0.5})
        visibility = report["visibility"]
        self.assertEqual(visibility["second_sense_after_500_characters"]["hits"], 1)
        self.assertEqual(visibility["multi_sense_entries_with_guide"]["total"], 1)
        self.assertIsNone(report["context"]["headword_and_pos"]["rate"])

    def test_matches_moved_examples_to_their_numbered_sense(self):
        epub = epub_with("""
            <idx:entry id="14"><idx:orth value="går"/>
            <ol>
              <li><ul><li class="example">Hon går hem.</li></ul></li>
              <li><ul><li class="example">Tåget går.</li></ul></li>
              <li><ul><li class="learner-example">Filmen går på bio.</li></ul></li>
            </ol>
            <div class="sense-detail" id="detail-14-2">
              <ul><li class="learner-example">Hon går hem.</li></ul>
            </div>
            <div class="sense-detail" id="detail-14-3">
              <ul><li class="example">filmen går på bio</li></ul>
            </div></idx:entry>""")
        _, report = benchmark.read_epub(epub, [])
        self.assertEqual(report["duplicate_primary_examples"], {"hits": 1, "total": 2, "rate": 0.5})


if __name__ == "__main__":
    unittest.main()
