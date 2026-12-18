import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import xml.etree.ElementTree as ET

from ordbok import enrichment, providers, workflows, pilot, linguistic


class WorkflowTests(unittest.TestCase):
    def claude_response(self, command, **kwargs):
        self.assertEqual(command[0], "claude")
        self.assertEqual(command[command.index("--model") + 1], "sonnet")
        rows = json.loads(kwargs["input"].split("\n\nINPUT JSON:\n")[1])
        responses = []
        for row in rows:
            if "run_id" in row:
                response = {name: [] if name in ("nuances", "contrasts", "collocations", "word_family") else ""
                            for name in enrichment.CONTENT_FIELDS}
                response.update({k: row[k] for k in ("request_id", "run_id", "source_hash")})
                response.update(schema_version=2, expanded_definition="En byggnad.",
                                example=f"Vi ser ett {row['entry']['headword']}.")
            else:
                response = {k: row[k] for k in ("request_id", "generation_run_id", "validation_run_id", "candidate_hash")}
                response.update(schema_version=2, decision="approve", issue_codes=[],
                                checks={name: True for name in enrichment.REQUIRED_CHECKS})
            responses.append(response)
        return subprocess.CompletedProcess(command, 0, json.dumps(
            {"type": "result", "subtype": "success", "structured_output": {"responses": responses}}))

    def catalog(self, root):
        lemma = ET.fromstring("<lemma-entry><form>hus</form><pos>subst.</pos>"
                             "<lexeme><definition>byggnad</definition></lexeme></lemma-entry>")
        rows = enrichment.catalog_lexin(root / "source.xml", [lemma])
        path = root / "catalog-v4.jsonl"
        enrichment.write_jsonl(path, rows)
        return path, rows

    def test_claude_pilot_smoke_full_resume_and_provenance(self):
        with tempfile.TemporaryDirectory(dir=".") as directory, patch.object(
                providers.subprocess, "run", side_effect=self.claude_response) as call:
            root = Path(directory)
            catalog, rows = self.catalog(root)
            original = root / "base.xml"
            original.write_text('<enrichment-overlay schema-version="2"><metadata/></enrichment-overlay>')
            work = root / "pilot-claude-v4"
            for smoke_only in (True, False, False):
                pilot.run(catalog, original, work, "claude", None, 1, 1, 1, smoke_only)
            self.assertEqual(call.call_count, 2)
            config = json.loads((work / "run.json").read_text())
            self.assertEqual(config["model"], "sonnet")
            self.assertEqual(enrichment.read_jsonl(work / "requests.jsonl")[0]["request_id"], rows[0]["request_id"])
            metadata = ET.parse(work / "approved.xml").find("metadata")
            self.assertEqual(metadata.get("generation-providers"), "claude")
            self.assertEqual(metadata.get("validation-providers"), "claude")
            self.assertEqual(metadata.get("generation-models"), "sonnet")
            with self.assertRaisesRegex(ValueError, "Pilot inputs changed"):
                pilot.run(catalog, original, work, "copilot", None, 1, 1, 1, True)

    def test_claude_full_generation_validation_depths_resume_and_provenance(self):
        with tempfile.TemporaryDirectory(dir=".") as directory, patch.object(
                providers.subprocess, "run", side_effect=self.claude_response) as call:
            root = Path(directory)
            catalog, rows = self.catalog(root)
            basic = {**rows[0], "request_id": "basic", "depth": "basic"}
            generation_requests = root / "generation-requests.jsonl"
            enrichment.write_jsonl(generation_requests, [
                {**row, "run_id": "gen", "task_type": "learner-content"} for row in [*rows, basic]])
            generated, validated = root / "generated.jsonl", root / "validated.jsonl"
            for depth in ("full", "basic"):
                workflows.run_all("generate", generation_requests, generated, 1, None, depth, 1, None, "low")
                workflows.run_all("generate", generation_requests, generated, 1, None, depth, 1, None, "low")
            candidates, validation_requests = root / "candidates.jsonl", root / "validation-requests.jsonl"
            enrichment.import_generation(generation_requests, generated, candidates, "gen")
            enrichment.emit_validation(candidates, validation_requests, "gen", "val")
            for depth in ("full", "basic"):
                workflows.run_all("validate", validation_requests, validated, 1, None, depth, 1, None, "low")
                workflows.run_all("validate", validation_requests, validated, 1, None, depth, 1, None, "low")
            self.assertEqual(call.call_count, 4)
            self.assertEqual(len(enrichment.read_jsonl(validated)), 2)
            for output in (generated, validated):
                metadata = json.loads(output.with_suffix(".metadata.json").read_text())
                self.assertEqual(set(metadata["tiers"]), {"basic", "full"})
                self.assertTrue(all(info["provider"] == "claude" and info["model"] == "sonnet"
                                    for info in metadata["tiers"].values()))

    def test_claude_linguistic_repair_uses_independent_review_and_accurate_metadata(self):
        def respond(command, **kwargs):
            self.assertEqual(command[0], "claude")
            self.assertNotIn("INPUT", command)
            if kwargs["input"].startswith(linguistic.GENERATE):
                rows = [[1, "En byggnad.", "Vi bor i ett hus.", "", [], "", []]]
            else:
                self.assertTrue(kwargs["input"].startswith((linguistic.REVIEW_REPAIR, linguistic.VALIDATE)))
                rows = [[1, "ok", ""]]
            return subprocess.CompletedProcess(command, 0, json.dumps(
                {"type": "result", "subtype": "success", "structured_output": {"rows": rows}}))
        with tempfile.TemporaryDirectory(dir=".") as directory, patch.object(
                providers.subprocess, "run", side_effect=respond) as call:
            build = Path(directory)
            _, rows = self.catalog(build)
            work = build / "linguistic-claude"
            work.mkdir()
            (work / "before.xml").write_text('<enrichment-overlay schema-version="2">'
                                            '<metadata generation-providers="codex" generation-models="legacy"/>'
                                            '</enrichment-overlay>')
            for name in ("existing", "existing-approved", "unsupported", "ai-assessment"):
                enrichment.write_jsonl(work / f"{name}.jsonl", [])
            enrichment.write_jsonl(work / "repairs.jsonl", [{"request_id": rows[0]["request_id"], "issue": "Missing"}])
            enrichment.write_jsonl(build / "editorial-review-balanced.jsonl", [])
            enrichment.write_jsonl(build / "pilot-claude-v4/gaps.jsonl", [])
            linguistic.repair(build, work, "sonnet", 1, "sonnet")
            self.assertEqual(call.call_count, 2)
            self.assertEqual([c.args[0][c.args[0].index("--effort") + 1] for c in call.call_args_list],
                             ["low", "medium"])
            review = enrichment.read_jsonl(work / "check-1.jsonl")[0]
            self.assertEqual(review["provider"], "claude")
            metadata = ET.parse(work / "quality-overlay.xml").find("metadata")
            self.assertEqual(metadata.get("generation-providers"), "claude,codex")
            self.assertEqual(metadata.get("validation-providers"), "claude")
            self.assertEqual(metadata.get("generation-models"), "legacy,sonnet")
            self.assertEqual(metadata.get("repair-provider"), "claude")
            self.assertEqual(json.loads((work / "summary.json").read_text())["human_review"], "pending")
            (work / "before.xml").write_bytes((work / "quality-overlay.xml").read_bytes())
            enrichment.write_jsonl(work / "flagged-cards.jsonl", [])
            linguistic.prepare(build, work, "sonnet", 1)
            self.assertEqual(enrichment.read_jsonl(work / "existing.jsonl")[0]["provider"], "claude")
            self.assertEqual(enrichment.read_jsonl(work / "existing-approved.jsonl")[0]["request_id"],
                             rows[0]["request_id"])
            self.assertEqual(call.call_count, 3)

    def test_claude_assessment_and_notes_save_provider_metadata(self):
        def respond(command, **kwargs):
            self.assertEqual(command[0], "claude")
            inputs = json.loads(kwargs["input"].splitlines()[-1])
            assessment = kwargs["input"].startswith(linguistic.ASSESS)
            rows = [[number, "ok", "Korrekt.", ""] if assessment else [number, "ok", ""]
                    for number, _ in inputs]
            return subprocess.CompletedProcess(command, 0, json.dumps(
                {"type": "result", "subtype": "success", "structured_output": {"rows": rows}}))
        with tempfile.TemporaryDirectory(dir=".") as directory, patch.object(
                providers.subprocess, "run", side_effect=respond) as call:
            build = Path(directory)
            work = build / "linguistic-claude"
            work.mkdir()
            catalog, rows = self.catalog(build)
            rows[0]["lexical_evidence"]["cue"] = "ett hus"
            enrichment.write_jsonl(catalog, rows)
            cards = [{"request_id": str(i), "headword": "hus", "sense_id": "lexin-1"} for i in range(200)]
            enrichment.write_jsonl(build / "editorial-review-balanced.cards.jsonl", cards)
            enrichment.write_jsonl(build / "editorial-review-balanced.jsonl", cards)
            linguistic.assess(build, work, "sonnet", 1)
            linguistic.check_notes(build, work, "sonnet", 1)
            self.assertEqual(call.call_count, 21)
            for name in ("ai-assessment", "notes"):
                decisions = enrichment.read_jsonl(work / f"{name}.jsonl")
                self.assertTrue(all(r["provider"] == "claude" and r["model"] == "sonnet" for r in decisions))
            self.assertEqual(enrichment.read_jsonl(build / "editorial-review-balanced.jsonl"), cards)

    def test_make_provider_defaults_overrides_and_offline_build(self):
        def recipes(*options):
            return subprocess.run(["make", "--no-print-directory", "-n", "-o", "build/catalog-v4.jsonl",
                                   "pilot", "generate", "validate", *options],
                                  text=True, capture_output=True, check=True).stdout
        for provider in providers.PROVIDERS:
            output = recipes(*([] if provider == "claude" else [f"PROVIDER={provider}"]))
            self.assertIn(f"--directory build/pilot-{provider}-v4", output)
            self.assertIn(f"--provider {provider}", output)
            self.assertIn(f"lexin-generation-{provider}-v5", output)
            self.assertIn(f"lexin-validation-{provider}-v5", output)
            if provider == "claude":
                self.assertEqual(output.count("--model sonnet"), 5)
                self.assertNotIn("gpt-", output)
            elif provider == "codex":
                self.assertEqual(output.count("--model gpt-5.4-mini"), 2)
        for options in (["MODEL=opus"], ["CLAUDE_MODEL=opus"]):
            self.assertEqual(recipes(*options).count("--model opus"), 5)
        output = subprocess.run(["make", "--no-print-directory", "-n", "all",
                                 "-o", "build/inventory.xml", "-o", "build/catalog-v4.jsonl",
                                 "-o", "dist/copyright.html"], text=True, capture_output=True, check=True).stdout
        self.assertIn("ordbok.learner", output)
        for command in ("ordbok.codex_batch", "ordbok.pilot", "ordbok.linguistic", "claude -p", "copilot -p", "codex exec"):
            self.assertNotIn(command, output)

    def test_make_isolates_experimental_outputs_but_preserves_paid_caches(self):
        output = subprocess.run(
            ["make", "--no-print-directory", "-n", "enrich", "retry-gaps", "MAKE=echo",
             "-o", "build/catalog-v4.jsonl", "-o", "build/inventory.xml"],
            text=True, capture_output=True, check=True).stdout
        run = "build/runs/lexin-generation-claude-v5/lexin-validation-claude-v5"
        self.assertIn(f"--gap-report {run}/gaps.jsonl", output)
        self.assertIn(f"--output {run}/candidates.jsonl", output)
        self.assertIn(f"BUILD_DIR={run}/edition DIST_DIR={run}/dist", output)
        self.assertIn(f"DELTA={run}/approved.xml QUALITY=", output)
        self.assertIn("--output build/lexin-generation-claude-v5-responses.jsonl", output)
        self.assertIn("--output build/lexin-validation-claude-v5-responses.jsonl", output)
        self.assertLess(output.index("verify-run-cache"), output.index("ordbok.codex_batch"))
        self.assertNotIn("build/gaps-v4.jsonl", output)

    def test_make_requires_both_default_overlays_and_allows_explicit_opt_out(self):
        makefile = Path("Makefile").resolve()
        with tempfile.TemporaryDirectory(dir=".") as directory:
            root = Path(directory)
            overlays = root / "data/overlays"
            overlays.mkdir(parents=True)
            (overlays / "enrichment-overlay.xml").touch()
            command = ["make", "--no-print-directory", "-n", "-f", str(makefile),
                       "build/active-overlay.xml", "-o", "build/catalog-v4.jsonl"]
            missing_pilot = subprocess.run(command, cwd=root, text=True, capture_output=True)
            self.assertNotEqual(missing_pilot.returncode, 0)
            self.assertIn("pilot-approved.xml", missing_pilot.stderr)
            (overlays / "pilot-approved.xml").touch()
            missing_quality = subprocess.run(command, cwd=root, text=True, capture_output=True)
            self.assertNotEqual(missing_quality.returncode, 0)
            self.assertIn("quality-overlay.xml", missing_quality.stderr)
            development = subprocess.run([*command, "DELTA=", "QUALITY="], cwd=root,
                                         text=True, capture_output=True, check=True)
            self.assertNotIn("--delta", development.stdout)
            self.assertNotIn("--quality", development.stdout)

    def test_cache_preflight_reuses_verified_legacy_paths_without_changing_bytes(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            root = Path(directory)
            generation, validation = root / "g-responses.jsonl", root / "v-responses.jsonl"
            enrichment.write_jsonl(generation, [{"request_id": "r", "run_id": "g"}])
            enrichment.write_jsonl(validation, [{"request_id": "r", "generation_run_id": "g", "validation_run_id": "v"}])
            before = generation.read_bytes(), validation.read_bytes()
            enrichment.verify_run_cache([generation], [validation], "g", "v")
            with self.assertRaisesRegex(enrichment.ContractError, "Never delete paid caches"):
                enrichment.verify_run_cache([generation], [validation], "another-generation", "v")
            with self.assertRaises(enrichment.ContractError):
                enrichment.verify_run_cache([generation], [validation], "g", "another-validation")
            self.assertEqual((generation.read_bytes(), validation.read_bytes()), before)

    def test_pilot_resumes_without_resending_saved_rows(self):
        rows = [{"request_id": name} for name in ("a", "b", "c")]
        with tempfile.TemporaryDirectory(dir=".") as directory:
            root = Path(directory)
            output = root / "generate.jsonl"
            providers.ensure_run_metadata(output, "generate", "full", None, "low", "copilot")
            enrichment.write_jsonl(output, rows[:1])
            with patch.object(providers, "run_batch", side_effect=lambda mode, chunk, *args, **kwargs: chunk) as call:
                workflows.collect_pilot("generate", rows, root, "copilot", None, 1, 2)
                self.assertCountEqual([c.args[1] for c in call.call_args_list], [[rows[1]], [rows[2]]])
                self.assertTrue(all(c.kwargs["retries"] is False for c in call.call_args_list))
                self.assertEqual(enrichment.read_jsonl(output), rows)
                workflows.collect_pilot("generate", rows, root, "copilot", None, 1, 2)
                self.assertEqual(call.call_count, 2)

    def test_full_catalog_resumes_the_selected_depth_only(self):
        rows = [{"request_id": name, "depth": depth} for name, depth in
                (("a", "full"), ("b", "full"), ("c", "basic"))]
        with tempfile.TemporaryDirectory(dir=".") as directory:
            root = Path(directory)
            requests, output = root / "requests.jsonl", root / "responses.jsonl"
            enrichment.write_jsonl(requests, rows)
            providers.ensure_run_metadata(output, "generate", "full", None, "low", "copilot")
            enrichment.write_jsonl(output, rows[:1])
            with patch.object(workflows, "run_batch", side_effect=lambda mode, chunk, *args: chunk) as call:
                workflows.run_all("generate", requests, output, 2, None, "full", 1, None, "low",
                                  provider="copilot")
                self.assertEqual(call.call_args.args[1], [rows[1]])
                self.assertEqual(enrichment.read_jsonl(output), rows[:2])
                workflows.run_all("generate", requests, output, 2, None, "full", 1, None, "low",
                                  provider="copilot")
                self.assertEqual(call.call_count, 1)
