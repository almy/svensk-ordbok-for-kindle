import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from ordbok import providers as batch
from ordbok import context
from ordbok import enrichment
from ordbok import learner
from ordbok import linguistic
from ordbok import pilot
from ordbok import codex_batch


class ProviderTests(unittest.TestCase):
    def test_malformed_single_draft_is_deferred_without_losing_good_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = {"a": "first", "b": "second", "c": "third"}
            args = (Path(tmp), "write-1", "draft", data, "test", 3, 1, linguistic.check_draft)
            draft = ["En sak.", "Här är en sak.", "", [], "", []]
            failures = {}
            with patch.object(linguistic, "ask", side_effect=[[[1, *draft], [3, *draft]], [], []]):
                self.assertEqual(linguistic.run_batches(*args, failures=failures), {"a": draft, "c": draft})
            self.assertEqual(list(failures), ["b"])
            with patch.object(linguistic, "ask", return_value=[[1, *draft]]) as call:
                self.assertEqual(list(linguistic.run_batches(*args, failures={})), list(data))
                self.assertEqual(json.loads(call.call_args.args[0].splitlines()[-1]), [[1, "second"]])
                self.assertEqual(call.call_count, 1)

    def test_repair_review_uses_medium_effort_and_preserves_low_effort_drafts(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(linguistic, "ask", return_value=[[1, "ok", ""]]) as call:
            data = {"one": "ord"}
            for stage in ("write-1", "check-1", "check-2"):
                model = "gpt-5.6-sol" if stage == "write-1" else linguistic.REPAIR_REVIEWER
                args = (Path(tmp), stage, "prompt", data, model, 1, 4, linguistic.check_decision)
                with patch.object(linguistic, "REPAIR_EFFORT", "low"):
                    linguistic.run_batches(*args)
                call.reset_mock()
                linguistic.run_batches(*args)
                if stage == "write-1":
                    call.assert_not_called()
                else:
                    self.assertEqual(call.call_args.args[1:], ("gpt-6.3-astra", "medium"))

    def test_partial_batch_resumes_only_missing_malformed_and_duplicate_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = {w: w for w in ("a", "b", "c", "d", "e")}
            args = (Path(tmp), "check", "review", data, "test", 5, 4, linguistic.check_decision)
            first = [[5, "ok", ""], [3, "ok", ""], [3, "revise", "duplicate"],
                     [1, "uncertain", "ambiguous"], [4, "ok", "unexpected"]]
            with patch.object(linguistic, "ask", side_effect=[first, RuntimeError("interrupted")]):
                with self.assertRaisesRegex(RuntimeError, "interrupted"):
                    linguistic.run_batches(*args)
            retry = [[3, "ok", ""], [2, "revise", "wrong sense"], [1, "ok", ""]]
            with patch.object(linguistic, "ask", return_value=retry) as call:
                result = linguistic.run_batches(*args)
                self.assertEqual(json.loads(call.call_args.args[0].splitlines()[-1]), [[1, "b"], [2, "c"], [3, "d"]])
                self.assertEqual(result["a"], ["uncertain", "ambiguous"])
                self.assertEqual(result["c"], ["revise", "wrong sense"])
                self.assertEqual(linguistic.run_batches(*args), result)
                self.assertEqual(call.call_count, 1)

    def test_shifted_numbering_does_not_reuse_untrustworthy_rows(self):
        with self.assertRaisesRegex(ValueError, "Out-of-range"):
            linguistic.valid_rows([[0, "ok", ""], [1, "ok", ""]], 2, linguistic.check_decision)

    def test_review_workers_refill_without_waiting_for_slow_siblings(self):
        from threading import Event
        third_started = Event()

        def answer(prompt, model, effort, **kwargs):
            word = json.loads(prompt.splitlines()[-1])[0][1]
            if word == "first":
                self.assertTrue(third_started.wait(3))
            elif word == "third":
                third_started.set()
            return [[1, "ok", ""]]

        with tempfile.TemporaryDirectory() as tmp, patch.object(linguistic, "ask", side_effect=answer) as call:
            data = {w: w for w in ("first", "second", "third")}
            args = (Path(tmp), "check", "review", data, "test", 1, 2, linguistic.check_decision)
            self.assertEqual(list(linguistic.run_batches(*args)), list(data))
            self.assertEqual(list(linguistic.run_batches(*args)), list(data))
            self.assertEqual(call.call_count, 3)

    def test_all_transports_require_the_same_validation_and_reject_mixed_runs(self):
        row = {"schema_version": 2, "request_id": "r", "validation_run_id": "validation",
               "generation_run_id": "generation", "candidate_hash": "h", "decision": "approve",
               "checks": {name: True for name in enrichment.REQUIRED_CHECKS}, "issue_codes": []}
        payload = json.dumps({"responses": [row]})

        def respond(cmd, **kw):
            if cmd[0] == "claude":
                self.assertEqual(kw["input"], "test")
                self.assertNotIn("test", cmd)
                self.assertIn("-p", cmd)
                self.assertEqual(cmd[cmd.index("--output-format") + 1], "json")
                self.assertEqual(json.loads(cmd[cmd.index("--json-schema") + 1]),
                                 json.loads(batch.batch_schema("validate").read_text()))
                self.assertEqual(cmd[cmd.index("--tools") + 1], "")
                self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "")
                self.assertIn("--strict-mcp-config", cmd)
                self.assertIn("--no-session-persistence", cmd)
                self.assertEqual(cmd[cmd.index("--model") + 1], "sonnet")
                return subprocess.CompletedProcess(cmd, 0, json.dumps(
                    {"type": "result", "subtype": "success", "is_error": False,
                     "structured_output": json.loads(payload)}))
            if cmd[0] == "copilot":
                self.assertIn("--available-tools", cmd)
                self.assertNotIn("--allow-all", cmd)
                events = [{"type": "assistant.message", "data": {"content": payload}}, {"type": "result"}]
                return subprocess.CompletedProcess(cmd, 0, "\n".join(map(json.dumps, events)))
            self.assertIn("--output-schema", cmd)
            self.assertEqual(kw["input"], "test")
            Path(cmd[cmd.index("--output-last-message") + 1]).write_text(payload, encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, "")

        with patch.object(batch, "prompt_for", return_value="test"), patch.object(batch.subprocess, "run", side_effect=respond):
            for provider in batch.PROVIDERS:
                self.assertEqual(batch.run_batch("validate", [row], batch.batch_schema("validate"), None, "low",
                                                 provider=provider, retries=False), [row])
                with self.assertRaisesRegex(SystemExit, "mismatched request_ids"):
                    batch.run_batch("validate", [{"request_id": "wrong"}], batch.batch_schema("validate"),
                                    None, "low", provider=provider, retries=False)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.jsonl"
            batch.ensure_run_metadata(path, "generate", "basic", None, "low", "codex")
            with self.assertRaisesRegex(SystemExit, "another provider"):
                batch.ensure_run_metadata(path, "generate", "full", None, "low", "copilot")
            with self.assertRaisesRegex(SystemExit, "another provider"):
                batch.ensure_run_metadata(path, "generate", "basic", None, "low")

    def test_claude_envelope_failures_never_fall_back_to_result_text(self):
        for envelope in ([], {"type": "result", "subtype": "error_max_turns", "structured_output": {}},
                         {"type": "result", "subtype": "success", "is_error": True, "structured_output": {}},
                         {"type": "result", "subtype": "success", "result": '{"responses":[]}'},
                         {"type": "result", "subtype": "success", "structured_output": "not an object"}):
            with self.subTest(envelope=envelope), self.assertRaises(ValueError):
                batch.claude_result(json.dumps(envelope))
        with patch.object(batch.subprocess, "run", return_value=subprocess.CompletedProcess(
                ["claude"], 0, json.dumps({"type": "result", "subtype": "success", "structured_output": {"responses": []}}))):
            with patch.object(batch, "prompt_for", return_value="data"):
                with self.assertRaisesRegex(SystemExit, "mismatched request_ids"):
                    batch.run_batch("validate", [{"request_id": "r"}], batch.batch_schema("validate"),
                                    None, "low", retries=False)

    def test_claude_retries_failures_and_rejects_schema_invalid_success(self):
        response = subprocess.CompletedProcess(["claude"], 0, json.dumps(
            {"type": "result", "subtype": "success", "structured_output": {"responses": []}}))
        failure = subprocess.CalledProcessError(1, ["claude"])
        with patch.object(batch.subprocess, "run", side_effect=[failure, response]) as call, patch.object(
                batch, "prompt_for", return_value="data"), patch.object(batch.time, "sleep") as sleep:
            self.assertEqual(batch.run_batch("validate", [], batch.batch_schema("validate"), None, "low"), [])
            self.assertEqual(call.call_count, 2)
            sleep.assert_called_once_with(60)
        invalid = subprocess.CompletedProcess(["claude"], 0, json.dumps(
            {"type": "result", "subtype": "success", "structured_output": {"responses": [{"request_id": "r"}]}}))
        with patch.object(batch.subprocess, "run", return_value=invalid), patch.object(
                batch, "prompt_for", return_value="data"):
            with self.assertRaisesRegex(SystemExit, "missing or unexpected fields"):
                batch.run_batch("validate", [{"request_id": "r"}], batch.batch_schema("validate"),
                                None, "low", retries=False)

    def test_claude_models_and_fingerprints_are_resolved_without_changing_legacy_metadata(self):
        implicit = batch.run_fingerprint("generate", "full", None, "low")
        self.assertEqual(implicit, batch.run_fingerprint("generate", "full", "sonnet", "low", "claude"))
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            path = Path(tmp) / "responses.jsonl"
            batch.ensure_run_metadata(path, "generate", "full", None, "low")
            batch.ensure_run_metadata(path, "generate", "full", "sonnet", "low")
            with self.assertRaisesRegex(SystemExit, "different prompt or model"):
                batch.ensure_run_metadata(path, "generate", "full", "opus", "low")
        for provider in ("codex", "copilot"):
            fingerprint = batch.run_fingerprint("generate", "full", None, "low", provider)
            self.assertEqual(fingerprint["model"], f"{provider}-default")
            self.assertEqual(fingerprint["provider"], provider)

    def test_direct_batch_cli_defaults_and_explicit_provider_model_overrides(self):
        for provider in batch.PROVIDERS:
            args = ["batch", "generate", "--input", "requests.jsonl", "--output", "responses.jsonl"]
            if provider != "claude":
                args += ["--provider", provider]
            with patch("sys.argv", args), patch.object(codex_batch, "run_all") as run:
                self.assertEqual(codex_batch.main(), 0)
                self.assertEqual(run.call_args.args[-1], provider)
            with patch("sys.argv", args + ["--model", "custom"]), patch.object(codex_batch, "run_all") as run:
                codex_batch.main()
                self.assertEqual(run.call_args.args[7], "custom")

    def test_linguistic_transports_and_provider_specific_cache_reuse(self):
        def respond(cmd, **kw):
            payload = {"rows": [[1, "ok", ""]]}
            if cmd[0] == "claude":
                self.assertEqual(kw["input"], "lexical data")
                self.assertNotIn("lexical data", cmd)
                self.assertEqual(cmd[cmd.index("--model") + 1], "opus")
                self.assertEqual(cmd[cmd.index("--effort") + 1], "medium")
                return subprocess.CompletedProcess(cmd, 0, json.dumps(
                    {"type": "result", "subtype": "success", "structured_output": payload}))
            if cmd[0] == "copilot":
                return subprocess.CompletedProcess(cmd, 0, json.dumps(
                    {"type": "assistant.message", "data": {"content": json.dumps(payload)}}))
            self.assertEqual(kw["input"], "lexical data")
            self.assertEqual(json.loads(Path(cmd[cmd.index("--output-schema") + 1]).read_text()), linguistic.ROWS_SCHEMA)
            Path(cmd[cmd.index("--output-last-message") + 1]).write_text(json.dumps(payload))
            return subprocess.CompletedProcess(cmd, 0, "")
        with patch.object(batch.subprocess, "run", side_effect=respond):
            for provider in batch.PROVIDERS:
                self.assertEqual(linguistic.ask("lexical data", "opus", "medium", provider), [[1, "ok", ""]])
        with tempfile.TemporaryDirectory(dir=".") as tmp, patch.object(
                linguistic, "ask", return_value=[[1, "ok", ""]]) as ask:
            args = (Path(tmp), "check-1", "review", {"id": "ord"}, "same-model", 1, 1, linguistic.check_decision)
            for provider in batch.PROVIDERS:
                linguistic.run_batches(*args, provider=provider)
                linguistic.run_batches(*args, provider=provider)
            self.assertEqual(ask.call_count, 3)
            self.assertEqual({c.kwargs["provider"] for c in ask.call_args_list}, set(batch.PROVIDERS))

    def test_linguistic_cli_dispatches_all_modes_with_provider_paths_and_models(self):
        functions = {"assess": "assess", "notes": "check_notes", "prepare": "prepare", "repair": "repair"}
        for provider in batch.PROVIDERS:
            for mode, function in functions.items():
                args = ["linguistic", mode]
                if provider != "claude":
                    args += ["--provider", provider]
                with self.subTest(provider=provider, mode=mode), patch("sys.argv", args), patch.object(
                        linguistic, function) as call:
                    linguistic.main()
                    expected_dir = "linguistic" if provider == "copilot" else f"linguistic-{provider}"
                    self.assertEqual(call.call_args.args[:2], (Path("build"), Path("build") / expected_dir))
                    self.assertEqual(call.call_args.args[2], linguistic.default_model(
                        provider, "repair" if mode == "repair" else "review"))
                    self.assertIn(provider, call.call_args.args)
                    if mode == "repair":
                        self.assertEqual(call.call_args.args[4], linguistic.default_model(provider, "writer"))
        with patch("sys.argv", ["linguistic", "repair", "--model", "reviewer", "--writer", "writer",
                                "--directory", "custom", "--pilot-directory", "old-pilot"]), patch.object(
                                    linguistic, "repair") as repair:
            linguistic.main()
            repair.assert_called_once_with(Path("build"), Path("custom"), "reviewer", 3, "writer",
                                           "claude", Path("old-pilot"))

    def test_pilot_cli_defaults_and_explicit_legacy_provider_paths(self):
        for provider in batch.PROVIDERS:
            args = ["pilot", "--catalog", "catalog.jsonl"]
            if provider != "claude":
                args += ["--provider", provider]
            with patch("sys.argv", args), patch.object(pilot, "run") as run:
                pilot.main()
                self.assertEqual(run.call_args.kwargs["provider"], provider)
                self.assertEqual(run.call_args.kwargs["directory"], Path(f"build/pilot-{provider}-v4"))

    def test_pilot_does_not_scale_after_failed_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            overlay = root / "base.xml"
            overlay.write_text('<enrichment-overlay schema-version="2"/>', encoding="utf-8")
            catalog = root / "catalog.jsonl"
            lemmas = [ET.fromstring(f"<lemma-entry><form>ord{i}</form><pos>subst.</pos>"
                                    "<lexeme><definition>sak</definition></lexeme></lemma-entry>") for i in range(12)]
            enrichment.write_jsonl(catalog, enrichment.catalog_lexin(catalog, lemmas))
            def reject(mode, rows, *args, **kwargs):
                self.assertEqual(len(rows), 10)
                if mode == "generate":
                    return [{"schema_version": 2, "request_id": r["request_id"], "run_id": r["run_id"],
                             "source_hash": r["entry"]["source_hash"], "expanded_definition": "En sak.",
                             "example": f"Jag ser {r['entry']['headword']}."} for r in rows]
                return [{**{k: r[k] for k in ("request_id", "generation_run_id", "validation_run_id", "candidate_hash")},
                         "schema_version": 2, "decision": "reject", "checks": {}, "issue_codes": ["STYLE"]} for r in rows]
            with patch.object(batch, "run_batch", side_effect=reject) as provider:
                with self.assertRaisesRegex(ValueError, "stopped before scaling"):
                    pilot.run(catalog, overlay, root / "work", "copilot", None, 12, 10, 1, False)
                self.assertEqual(provider.call_count, 2)
            self.assertFalse((root / "work/smoke.json").exists())


class LearnerTests(unittest.TestCase):
    def test_pilot_recognizes_only_pinned_legacy_approvals(self):
        with tempfile.TemporaryDirectory() as directory:
            overlay = Path(directory) / "original.xml"
            overlay.write_text(
                '<enrichment-overlay schema-version="2"><entry headword="hand" source-kind="lexin" '
                f'source-hash="h"><sense id="lexin-1" kind="enrichment" approval-ref="{"a" * 64}"/>'
                '</entry></enrichment-overlay>', encoding="utf-8")
            row = {"request_id": "r", "sense_key": "s", "sense_id": "lexin-1", "depth": "full",
                   "lexical_evidence": {"definition": "En kroppsdel."},
                   "entry": {"headword": "hand", "source_hash": "h", "source_kind": "lexin",
                             "part_of_speech": "subst."}}
            manifest = {"schema_version": 1, "legacy_base_sha256": "b" * 64, "overlays": {
                "enrichment-overlay.xml": enrichment.digest_bytes(overlay.read_bytes())}}
            with patch("ordbok.quality.json.loads", return_value=manifest):
                self.assertEqual(pilot.select([row], overlay, 1), [])
                overlay.write_bytes(overlay.read_bytes() + b"\n")
                with self.assertRaises(enrichment.ContractError):
                    pilot.select([row], overlay, 1)

    def test_quality_requires_explicit_sense_identities_and_approved_content_hash(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            root = Path(directory)
            row = {"request_id": "r", "sense_key": "s", "sense_id": "lexin-1",
                   "entry": {"headword": "hand", "source_hash": "h", "source_kind": "lexin"}}
            catalog = root / "catalog-v4.jsonl"
            enrichment.write_jsonl(catalog, [row])
            original = root / "original.xml"
            original.write_text('<enrichment-overlay schema-version="2"><metadata/></enrichment-overlay>', encoding="utf-8")
            learner.merge(root, original, None)
            baseline = (root / "active-overlay.xml").read_bytes()
            overlay = ET.Element("enrichment-overlay", {"schema-version": "2"})
            ET.SubElement(overlay, "metadata", {"approved-count": "1",
                          "catalog-sha256": enrichment.digest_bytes(catalog.read_bytes()),
                          "base-sha256": enrichment.digest_bytes(baseline)})
            entry = ET.SubElement(overlay, "entry", {"headword": "hand", "source-kind": "lexin", "source-hash": "h"})
            identity = {"id": "lexin-1", "kind": "enrichment", "request-id": "r",
                        "sense-key": "s", "approval-ref": "a" * 64}
            sense = ET.SubElement(entry, "sense", identity)
            ET.SubElement(sense, "expanded-definition").text = "En kroppsdel."
            ET.SubElement(sense, "example").text = "Min hand är varm."
            quality = root / "quality.xml"
            for field in ("request-id", "sense-key", "approval-ref"):
                for value in (None, "", "wrong"):
                    with self.subTest(field=field, value=value):
                        sense.attrib.clear()
                        sense.attrib.update(identity)
                        if value is None:
                            del sense.attrib[field]
                        else:
                            sense.set(field, value)
                        ET.ElementTree(overlay).write(quality, encoding="utf-8")
                        with self.assertRaises(enrichment.ContractError):
                            enrichment._approved_senses([row], quality)
            sense.attrib.clear()
            sense.attrib.update(identity)
            ET.ElementTree(overlay).write(quality, encoding="utf-8")
            manifest = root / "approved.json"
            manifest.write_text(json.dumps({"schema_version": 1, "overlays": {
                quality.name: enrichment.digest_bytes(quality.read_bytes())}}), encoding="utf-8")
            learner.merge(root, original, None, quality, quality_manifest=manifest)
            approved = (root / "active-overlay.xml").read_bytes()
            sense.find("example").text = "Unapproved changed content."
            ET.ElementTree(overlay).write(quality, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SHA256"):
                learner.merge(root, original, None, quality, quality_manifest=manifest)
            self.assertEqual((root / "active-overlay.xml").read_bytes(), approved)

    def test_only_repairs_can_offer_unlisted_nuance_for_independent_review(self):
        row = {"request_version": enrichment.REQUEST_VERSION, "depth": "full",
               "entry": {"headword": "fattar", "part_of_speech": "verb", "source_kind": "lexin"},
               "lexical_evidence": {"definition": "begripa"}}
        draft = {"expanded_definition": "Att fatta är att begripa något.",
                 "example": "Nu fattar jag varför tåget står stilla.",
                 "nuances": [{"word": "förstå", "difference": "kan låta neutralare i ett formellt svar"}]}
        self.assertNotIn("nuances", linguistic.trim_optional(row, draft))
        self.assertEqual(linguistic.trim_optional(row, draft, teaching_notes=True), draft)
        for field, value in (("contrasts", ["glömma"]), ("register", "vardagligt"),
                             ("usage_note", "Den vanligaste betydelsen är att förstå.")):
            with self.assertRaises(enrichment.ContractError):
                enrichment.validate_content({**draft, field: value}, row, teaching_notes=True)
        with tempfile.TemporaryDirectory() as tmp, patch.object(linguistic, "run_batches", return_value={}) as run:
            for name, expected in (("existing", linguistic.VALIDATE), ("check-1", linguistic.REVIEW_REPAIR),
                                   ("check-2", linguistic.REVIEW_REPAIR)):
                linguistic.evaluate({}, {}, Path(tmp), name, "test", 1)
                self.assertEqual(run.call_args.args[2], expected)

    def test_idiom_aliases_are_literal_and_do_not_expand_unresolved_placeholders(self):
        lemma = ET.fromstring("<lemma-entry><form>lägga märke till</form></lemma-entry>")
        learner.idiom_forms(lemma, {"lägga": ["lade", "lagt"]})
        self.assertIn("lade märke till", [node.text for node in lemma.findall("lookup")])
        self.assertIn("la märke till", [node.text for node in lemma.findall("lookup")])
        other = ET.fromstring("<lemma-entry><form>lägga något på minnet</form></lemma-entry>")
        learner.idiom_forms(other, {"lägga": ["lade"]})
        self.assertIsNone(other.find("lookup"))

    def test_context_prefers_an_explained_clue_but_abstains_without_one(self):
        lemma = ET.fromstring("<lemma-entry><form>går</form><pos>verb</pos><lexeme>"
                              "<definition>går till fots</definition><example>går till skolan</example></lexeme>"
                              "<lexeme><definition>avgår</definition><cue>tåget går → avgår</cue></lexeme></lemma-entry>")
        rows = enrichment.catalog_lexin(Path("unused"), [lemma])
        self.assertEqual(context.suggest(rows, "Tåget går nu.", "går")[0][1]["sense_id"], "lexin-2")
        self.assertIn("Ingen säker", context.explain(rows, "Hon går.", "går"))
        with self.assertRaises(ValueError):
            context.suggest(rows, "Det fungerar.", "går")

    def test_merge_quarantines_legacy_orphans_and_rejects_stale_additions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / "old.xml"
            original.write_text('<enrichment-overlay schema-version="2"><metadata/>'
                                '<entry headword="hus" source-kind="compound" source-hash="old">'
                                '<sense id="compound-1" kind="enrichment"/></entry></enrichment-overlay>', encoding="utf-8")
            enrichment.write_jsonl(root / "catalog-v4.jsonl", [])
            learner.merge(root, original, None)
            self.assertIsNone(ET.parse(root / "active-overlay.xml").find("entry"))
            self.assertEqual(len(enrichment.read_jsonl(root / "unmatched-approvals.jsonl")), 1)
            with self.assertRaisesRegex(ValueError, "Stale"):
                learner.merge(root, original, original)
