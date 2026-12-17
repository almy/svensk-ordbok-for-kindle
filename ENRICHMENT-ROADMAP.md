# Additional enrichments — phased roadmap

This is a historical design note, not the current license or build guide.
See [credits and reuse](ATTRIBUTION.md) for the actual data sources and
[the README](README.md) for the current workflow.

## Current checkout paths

Python entry points now live in `src/ordbok/`; use
`PYTHONPATH=src python3 -m ordbok.<module>` for direct commands or the
existing Make targets. Source locks and inputs live in `data/sources/`,
approved overlays in `data/overlays/`, and curated JSON in `data/linguistic/`.
Run tests with `make test`. Historical filenames and completed-run counts
below describe the original implementation, not additional work to run.

## Context

The full-corpus schema-v2 run (28,589 senses, runs `lexin-generation-vega-v3` / `lexin-validation-polstjarnan-v3`) has completed its main convergence cycle (92.8% overlay coverage). Next layer: add English glosses. User decision (superseding the earlier Folkets-based plan below): use the real **Lexin English edition** ("Lexin: Svensk-engelskt lexikon", maintained by the Institute for Language and Folklore at `sprakresurser.isof.se/lexin/engelska/swe_eng.xml`) instead of Folkets Lexikon.

Verified this session:
- **Same LEXIN family, not a different project.** The file's schema (`LexinSchema.xsd`) is per-sense: each `<Word Value="..." Type="..." Variant="N" VariantID="M">` is one sense, containing `<BaseLang>` (Swedish: `Meaning`/`Comment`/`Phonetic`/`Example`/`Idiom`/`Index`) and `<TargetLang>` (English: `Translation`/`Synonym`/`Comment`/`Example`/`Idiom`), linked by a shared `MatchingID` across languages.
- **`Type` values are identical to our existing `pos` field** — `subst.`, `verb`, `adj.`, `adv.`, `prep.`, `pron.`, `konj.`, `räkn.`, `förk.`, `interj.`, `namn`, plus the same special values our `build_compound_lemmas` already special-cases (`se …`, `förled`, `efterled`). **No POS-mapping table needed** (unlike Folkets' `FOLKETS_POS_MAP`).
- **License: CC BY 4.0** — same as our current Swedish-only source, no share-alike complication (Folkets was CC BY-SA 2.5).
- **Coverage**: 19,251 distinct headwords in the English edition vs. 19,166 lexin-sourced headwords in our catalog — essentially the same lemma population, ~80.1% direct headword overlap on a naive casefold match (before accounting for homograph-number/variant normalization, which should raise this — needs a real alignment script, see Phase 1).
- **Per-sense granularity from day one** — unlike Folkets (word-list only, forcing an entry-level-only Phase 1 and deferring per-sense gloss to a schema-v3 bump), this source can support per-sense `gloss_en` immediately, because its `Word`/`Variant` numbering is expected to correspond to our own `lexeme` ordering within a headword+pos group (needs verification during alignment, not assumed).
- **Idioms come pre-translated too**: `<Idiom>` appears in both `BaseLang` and `TargetLang`, matched by `ID` — no need for the regex-extraction-from-parenthetical-gloss approach the Folkets plan required for idiom translations (that approach still works as a fallback/cross-check for idioms not covered here).
- Key invariant unchanged: request_id = hash of the catalog base row, so **any evidence/schema change regenerates those senses — bundle all such changes into one version bump**.

| Phase | What | Quota cost | Notes |
|---|---|---|---|
| 1 | Alignment script + deterministic per-sense `gloss_en` (no AI) | zero | Rendering + source-lock only |
| 2 | Idiom lemma entries using native English idiom translations | zero | Catalog addition |
| 3 | AI enrichment of idiom entries (basic/mini) | ~1,900 requests | Same run IDs, resume dedupes |
| 4 | Schema bump: evidence bundle + per-sense `gloss_en` as AI-checkable evidence + `common_mistake` | full regen | New run IDs |

## Phase 1 — Alignment + deterministic per-sense `gloss_en` (implemented)

- The build matches each Swedish definition against `BaseLang/Meaning` and assigns a per-sense gloss only when every match is exact and unique. Ambiguous entries use one entry-level gloss. `build/english-alignment.json` records verified, fallback, and unmatched counts.
- `transform.py`:
  - `load_lexin_english_glosses(path) -> dict`: parse `<Word>` elements, build an index keyed by `(headword, pos, sense_position)` for clean 1:1 matches, and a secondary `(headword, pos)` → merged gloss list for entry-level fallback. Cap glosses/synonyms rendered (reuse the cap-5 pattern from the original Folkets design). Skip `TargetLang/Example` (redundant with our own AI-generated examples; avoid clutter).
  - Render as `<p class="gloss-en"><i>Engelska:</i> ...</p>` — per-sense when aligned cleanly (inside the sense's `<li>`, alongside `render_lexeme`'s other per-sense lines), else once at entry level (same position as the old Folkets design: right after the pos/pronunciation block, before overview/pronunciation-hint/word-family).
  - Thread through `prepared_lemmas`/`render_dictionary_files`; `parse_args` adds `--english-lexin`.
  - `render_copyright`: add the new source's citation (title + resource URL; this source has no DOI either, reuse the existing fallback).
  - `render_opf`: `dc:rights` → mention both CC BY 4.0 sources (they're the same license now, simpler than the Folkets dual-license line).
- `source-lock.json`: add `sources.lexin_english` (title, resource_url `https://sprakresurser.isof.se/lexin/engelska/`, download_url `https://sprakresurser.isof.se/lexin/engelska/swe_eng.xml`, license `CC-BY-4.0`, filename, sha256 pinned by `make sources`).
- `Makefile`: EPUB rule gains `--english-lexin $(SOURCE_DIR)/swe_eng.xml` + dependency.
- Tests: loader fixture (per-sense match, entry-level fallback, cap, dedup); `render_entry`/`render_lexeme` gloss line present/absent and correctly positioned per case; `render_copyright` with the new source.

## Phase 2 — Idiom lemma entries (deterministic, using native English idiom data)

Same shape as the original Folkets-based plan's idiom phase, but pull the English gloss straight from this source's matched `<Idiom>` pair (by `ID` within a `Word`) instead of regex-extracting it from the Swedish `("...")` parenthetical — falls back to the parenthetical-regex approach for the small number of idioms this source doesn't cover.

- `transform.py`:
  - `IDIOM_GLOSS_RE = r'^(?P<phrase>.*?)\s*\("(?P<gloss>[^"]+)"\)\s*$'` (fallback path only now).
  - `build_idiom_lemmas(lemmas, english_idioms=None)` mirroring `build_compound_lemmas`: per `./lexeme/idiom`, strip markup, look up an English translation by matching `ID` in the aligned source first; else regex-fallback (skip the handful with neither). Clean phrase via `expand_optional_group` first-variant, reuse the compound "must contain a letter" guard, dedupe against existing headwords. Synthesize lemma-entry: form=phrase, pos="uttryck", definition=Swedish gloss, comment=`Se {parent}: {summary}`; carry the English translation through for Phase 1's gloss rendering on the synthesized entry too.
  - `prepared_lemmas`: add `("idiom", idiom_lemmas)`; `load_overlay` whitelist += `"idiom"`.
- `enrichment.py`: `catalog_lexin` adds `("idiom", …)` rows, `sense_id="idiom-1"`, depth always `basic`, evidence={definition: gloss}; `--source-kind` choices += idiom. Purely additive — existing base rows byte-identical, request_ids untouched (`audit_release` filters to lexin/compound so coverage gate unaffected).
- Tests: idiom synthesis fixture (native-translation path, regex-fallback path, gloss-less skip, duplicate skip); catalog test asserting lexin/compound request_ids unchanged with idioms enabled; overlay accepts `source-kind="idiom"`.

## Phase 3 — AI enrichment of idiom entries

No new code. `make enrich SOURCE_KINDS=idiom`: new request_ids appear under the existing run IDs, resume dedupes, all basic depth → `gpt-5.4-mini`.

## Phase 4 — Schema bump (single request_id-breaking bump)

Accept `common_mistake` (full depth only) and treat per-sense `gloss_en` as **AI-checkable evidence** rather than purely deterministic rendering, once Phase 1's alignment data proves reliable enough to hand to the validator as ground truth (constrained to the supplied translation — validator rejects invention). Reject `word_family`-adjacent etymology claims (no licensed evidence for those).

- `enrichment.py`: bump `SCHEMA_VERSION`; `catalog_lexin` evidence gains valency/grammat_comm/comment/idioms + `entry_evidence.english_translations` from the aligned index (`prepare` gains `--english-lexin`, include only when non-empty); `CONTENT_FIELDS` += `common_mistake` (+ `gloss_en` if not already fully deterministic from Phase 1); `validate_content`: `common_mistake` ≤1 sentence/140 chars + full-depth-only; any AI-touched `gloss_en` ≤60 chars + empty unless `english_translations` present + subset-of-evidence check; `build_overlay` emits `<common-mistake>`.
- `schemas/*.json`: bump `const`, new required properties.
- `codex_batch.py`: `prompt_for` describes new fields, forbids inventing anything not in supplied evidence.
- `transform.py`: `load_overlay` accepts the new schema version; `render_learner_sense` renders `Vanligt fel: …`.
- `Makefile`: bump run IDs.
- Tests: fixture updates; evidence-less rejections; catalog evidence keys; overlay/render round-trip.

## Risks

- `swe_eng.xml` URL is unversioned like the original source; sha256 pin fails on upstream update — `--update-lock` re-pins deliberately (same pattern already used for `LEXIN.zip`).
- Per-sense alignment (Phase 1) may not be as clean as the `Variant`/`VariantID` numbering suggests on paper — the alignment script must actually confirm this before committing to per-sense rendering; fall back to entry-level gloss (safe, already-proven design from the original Folkets plan) wherever alignment is ambiguous.
- Phase 4 regen must be scheduled across quota windows; `--limit 20` smoke per tier first.

## Verification (every phase)

1. `python3 -m unittest` green.
2. `make kindle` → Summary_Log `"Success","0","0"`.
3. Determinism: build EPUB twice, byte-identical (excluding copyright).
4. Phase 1: alignment script report reviewed before implementation; spot-check `gloss-en` lines in dist HTML for both per-sense and entry-level-fallback cases. Phase 2: `build/catalog.jsonl` diff only adds rows before letting `make enrich` resume; idiom searchable in Previewer. Phase 3/4: gaps.jsonl stable, `make audit-release`.
