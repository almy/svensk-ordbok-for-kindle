# Svensk-svensk ordbok

*Svensk-svensk ordbok* is a Kindle dictionary for learners of Swedish.
Look up *händerna* in a book and you'll find the entry for *hand*. You
can also look up compounds like *kaffekoppen* and idioms.

Alongside the LEXIN definitions, you'll find explanations in plain Swedish,
examples, usage notes and, where available, English translations.

## Inside the dictionary

These photos show the dictionary on a Kindle. Select **ovanför** to
look up “above”, or **medan** to see how it can mean either “while”
or “whereas”. Select a photo to enlarge it.

<p>
  <a href="docs/screenshots/kindle-ovanfor.jpg"><img src="docs/screenshots/kindle-ovanfor.jpg" width="49%" alt="Kindle with ovanför selected in a book. The dictionary explains its meaning and gives the example En lampa sitter ovanför dörren."></a>
  <a href="docs/screenshots/kindle-medan.jpg"><img src="docs/screenshots/kindle-medan.jpg" width="49%" alt="Kindle with medan selected. The dictionary shows how it can describe two things happening at once or express a contrast."></a>
</p>

<details>
<summary>More examples from the EPUB: väl and kommer på</summary>

In *lite väl dyrt*, **väl** means “too”. In *du kommer väl?*, it turns
a statement into a request for confirmation. The entry for **kommer på**
shows how the same verb can mean catching someone in the act or coming up
with an idea.

<p>
  <a href="docs/screenshots/val.png"><img src="docs/screenshots/val.png" width="49%" alt="Three meanings of väl, with Swedish examples and the English translations well, too and surely."></a>
  <a href="docs/screenshots/kommer-pa.png"><img src="docs/screenshots/kommer-pa.png" width="49%" alt="The entry for kommer på contrasts catching someone cheating with coming up with a solution."></a>
</p>

These excerpts are rendered from the EPUB. The layout on a Kindle may differ.
Select either image to enlarge it.

</details>

## Install on a Kindle e-reader

This dictionary is designed for Kindle e-readers. You'll need a USB data cable and a Kindle-compatible dictionary file.

### 1. Prepare the dictionary

For [v0.2.0](https://github.com/almy/svensk-ordbok-for-kindle/releases/tag/v0.2.0),
download [svensk-ordbok.mobi][mobi] and skip to step 2. **This preview MOBI
has not been tested on a physical Kindle.** Keep a copy of your previous
dictionary if you're upgrading.

If only an EPUB is available:

1. Download and install [Kindle Previewer](https://kdp.amazon.com/en_US/help/topic/G202131170) on your computer.
2. Open `svensk-ordbok.epub` in Kindle Previewer.
3. Select **Export** and choose MOBI if available.

> [!IMPORTANT]
> If Kindle Previewer doesn't offer MOBI export, you need an alternative
> dictionary-compatible conversion method. KPF files cannot be installed
> directly on Kindle devices.
>
> Use a USB connection for installation. Wireless delivery through Send
> to Kindle hasn't been verified to preserve dictionary functionality.

### 2. Transfer the dictionary

1. Connect your Kindle to your computer using a USB data cable.
2. Open your Kindle's storage.
3. Copy [svensk-ordbok.mobi][mobi] to `documents/dictionaries/`. If that subfolder
   doesn't exist, copy it to `documents/`.
4. Safely disconnect your Kindle.

[mobi]: https://github.com/almy/svensk-ordbok-for-kindle/releases/download/v0.2.0/svensk-ordbok.mobi

> [!TIP]
> **Mac users:** Kindle Scribe and newer Kindle models may not appear
> directly in Finder. Use the USB File Manager in Amazon's Send to
> Kindle application. See [Amazon's USB file transfer instructions](https://www.amazon.com/gp/help/customer/display.html?nodeId=TCUBEdEkbIhK07ysFu).

### 3. Select the dictionary

1. Open **Settings** on your Kindle.
2. Navigate to **Language & Dictionaries > Dictionaries**.
3. Select **Swedish**.
4. Choose **Svensk-svensk ordbok** as your default dictionary.

The exact menu location may vary depending on your Kindle model,
firmware version, and interface language.

### 4. Verify installation

Open a Swedish book and press and hold a word to look it up.

Try the following examples:

| Word in the book | Expected dictionary entry | Meaning |
|---|---|---|
| *abonnerade* | *abonnerar* | subscribed |
| *händerna* | *hand* | the hands |
| *kaffekoppen* | *kaffekopp* | the coffee cup |
| *poliserna* | *polis* | the police officers |
| *skrevs* | *skriver* | was written |

If selecting a whole phrase opens translation instead of the dictionary,
try selecting just the verb. In *Vi passade på att bada*, press and hold
**passade**. From v0.2.0, the entry for
**passar** also shows *passa på* (“take the chance”). Up to three
expressions appear near the top, with the rest after the definitions.

Try **kom** in *Jag kom på en idé*. Whether Kindle opens **kom** or
**kommer**, scroll past the definitions if *komma på* isn't among the
first expressions. The order reflects
usage in [8 Sidor](https://sprakbanken.se/en/resources/attasidor), a
Swedish news source, not the sentence you're reading. These expression
guides aren't in v0.1.0.

### Compatibility

This project targets Kindle e-readers, including Kindle, Kindle Paperwhite,
Kindle Oasis, Kindle Colorsoft, and Kindle Scribe.

Dictionary recognition has been confirmed on a Kindle Scribe Colorsoft
with an earlier build. Full lookup functionality hasn't yet been verified
across all models and firmware versions.

Compatibility with Kindle applications for iOS, Android, Windows,
and macOS has not been verified.

### Troubleshooting

If the dictionary doesn't appear or word lookup doesn't work:

- Confirm that you transferred a Kindle-compatible dictionary file,
  not the original EPUB or a KPF file.
- Check that the file is in the correct folder.
- Confirm that the book's language metadata is set to Swedish.
- Verify that **Svensk-svensk ordbok** is selected as the default
  Swedish dictionary.
- Restart your Kindle and try again.

If the problem persists, [open an issue](https://github.com/almy/svensk-ordbok-for-kindle/issues/new)
and include your Kindle model, firmware version, installation method,
and an example of a word that didn't resolve correctly.

### References

- [Amazon's Kindle dictionary guidelines](https://kdp.amazon.com/en_US/help/topic/G2HXJS944GL88DNV)
- [Kindle Previewer user guide](https://driz46fl8b4jf.cloudfront.net/UserGuideKPR4_EN.pdf)
- [Amazon's USB file transfer instructions](https://www.amazon.com/gp/help/customer/display.html?nodeId=TCUBEdEkbIhK07ysFu)

## Build from source

You'll need Python 3.11, Make, `unzip`, `iconv` and `sed`. From the project
root, run:

```sh
make
```

You don't need an AI account to build the dictionary. The first build
downloads missing files to `data/sources/` and checks their hashes against
the lists for [LEXIN](data/sources/source-lock.json) and
[supplementary data](data/sources/resources-lock.json). After that, you
can build offline.

The build writes `dist/svsv.epub`, `dist/svsv.opf` and the dictionary's
XHTML files. To check conversion with Kindle Previewer 4, run `make kindle`.
If Previewer isn't at the [default location](Makefile), set `KINDLE_PREVIEWER`
to the path of its command-line executable. Previewer checks conversion
and layout. Testing which entry opens when you select a word in another
book [requires a Kindle e-reader](https://kdp.amazon.com/en_US/help/topic/G2HXJS944GL88DNV).

To [install your build](#install-on-a-kindle-e-reader), use `dist/svsv.epub`
or `dist/svsv.opf` in Previewer instead of the downloaded EPUB.

### Try a sentence on your computer

After `make`, you can give the offline lookup tool a whole sentence. It
compares nearby words with examples and patterns and suggests possible
meanings.

```sh
PYTHONPATH=src python3 -m ordbok.context går "Tåget går klockan åtta."
PYTHONPATH=src python3 -m ordbok.context "kom på" "Jag kom på en idé."
PYTHONPATH=src python3 -m ordbok.context väl
```

The last command prompts you for a sentence so it stays out of your shell
history. The tool doesn't save sentences, contact an AI service or read
anything from your Kindle.

## How the dictionary is built

The [LEXIN importer](src/ordbok/lexin4.py) preserves the definitions and
order of meanings in the second edition. It adds entries, meanings and
examples from the fourth edition. The build attaches an English translation
to a specific meaning only when the Swedish definitions match unambiguously.
Otherwise, it shows the translation for the whole entry or leaves it out.

An **overlay** is an XML file that adds explanations and examples
without changing the source dictionaries. The default build and preview
archive use [quality-overlay.xml](data/overlays/quality-overlay.xml).
This file replaces the original and pilot overlays so rejected explanations
don't slip back into the book. The build checks the hashes of the catalog
and the combined overlays before applying the replacement. If the pilot or
quality file is missing, the default build stops rather than silently
switching editions.

The [checksum manifest](data/overlays/approved-sha256.json) pins the approved
edition. Update it only after reviewing a replacement, not to bypass a
failed build.

The [linguistic review](src/ordbok/linguistic.py) checks existing material
and allows up to two rounds of revision and independent AI review. Meanings
and parts of speech must agree with the source. Examples and comparisons
can go beyond the wording in LEXIN. Where no explanation passed review,
readers still see the available source material.

### Code and data

| Path | What you'll find |
| --- | --- |
| [src/ordbok/](src/ordbok/) | Dictionary assembly, Swedish word forms, translation matching, pronunciation and Kindle output |
| [providers.py](src/ordbok/providers.py) and [workflows.py](src/ordbok/workflows.py) | AI provider settings, batch processing and resume checks |
| [data/overlays/](data/overlays/) | Original, pilot and quality editions of the learner text |
| [data/linguistic/](data/linguistic/) | Teaching notes, word combinations and lookup examples |
| [tests/](tests/), [benchmarks/](benchmarks/) and [scripts/](scripts/) | Automated tests, evaluation and preview packaging |

Make sets `PYTHONPATH` for you. To run a module directly from the project
root, use `PYTHONPATH=src python3 -m ordbok.transform --help` or
`PYTHONPATH=src python3 -m ordbok.enrichment --help`.

### Check the source data

See `build/migration.json` for unresolved matches between editions and
`build/english-alignment.json` for translation counts. Approvals without
a current match appear in `build/unmatched-approvals.jsonl` and stay in the
original overlay.

`build/rendering-omissions.json` lists entries skipped during rendering and
whether their spelling is still searchable through another entry. Suggested
spellings are for review only. They don't change the Kindle index.

Run `make supplements` to rebuild `data/sources/supplements.xml` from the
files in `data/sources/extra/`. The FrameNet and Constructicon links in
`build/resource-candidates.jsonl` are suggestions for review, not confirmed
matches to individual meanings.

To refresh the news examples and expression rankings, run `make` to
prepare the inventory, then download the
[8 Sidor XML](https://sprakbanken.se/nedladdningar/attasidor.xml.bz2) and run:

```sh
PYTHONPATH=src python3 -m ordbok.collocations attasidor.xml.bz2 data/linguistic/collocations.json
PYTHONPATH=src python3 -m ordbok.expression_frequency attasidor.xml.bz2 build/inventory.xml data/linguistic/expression-frequency.json
```

Each article counts at most once per expression. Ties and expressions
without a match are ordered by word count, then alphabetically. The
build uses the checked-in counts, so it doesn't need the news archive.

## Optional: generate learner text with AI

### Choose an AI provider

The pilot and full catalog use Claude Code with Sonnet by default. Install
the `claude` CLI and sign in before running `make pilot-smoke`. To use
another Claude model, set `MODEL` to its alias or full name.

You can also use GitHub Copilot or OpenAI Codex. Sign in to the corresponding
CLI and run `export PROVIDER=copilot` or `export PROVIDER=codex` before the
commands below. Run `unset PROVIDER` to return to Claude.

Generating text sends dictionary entries to your provider and uses your
account's quota. Keep raw requests, responses, rejected drafts and review
records private in `build/`. Only independently approved text belongs in an
overlay. Plain `make` doesn't call any AI provider.

### Start with a pilot

```sh
make pilot-smoke
make pilot
```

The pilot selects one missing meaning for each of 500 headwords.
It starts with 10 and stops
unless at least eight pass both the content checks and independent review.

Repeat the same command to resume. Look for `approved.xml` and `gaps.jsonl`
in `build/pilot-<provider>-v4/`. To switch models, set `MODEL` and choose
a new `PILOT_DIR`. The pilot doesn't replace the published files.

| Command | Learner text included in the build |
| --- | --- |
| `make` | Quality edition |
| `make QUALITY=` | Original plus the included pilot |
| `make DELTA=` | Original only |
| `make DELTA=path/to/approved.xml` | Original plus your local pilot |

### Run the full catalog

`make enrich` generates text for LEXIN entries, compounds and idioms,
checks the responses, then runs a separate blind review. Its experimental
dictionary stays separate from the default `dist/svsv.epub`.
Look in `build/runs/<generation-run>/<validation-run>/` for `approved.xml`,
`gaps.jsonl` and `dist/svsv.epub`. Saved model responses keep their existing
paths under `build/` so you can resume without paying for the same work twice.

To resume, use the same provider, model and run names. Run `make retry-gaps`
before `make enrich` to retry rejected items. Don't reuse a gap report from
another run. `make status` distinguishes missing learner text in the
dictionary from the results of a particular run.

The [Makefile](Makefile) defines `GENERATION_RUN` and `VALIDATION_RUN` for
run names, `CHUNK_SIZE` for requests per call and `MODEL` for full-depth
requests. Set `SOURCE_KINDS=lexin` to process only source entries. See the
[provider contracts](schemas/enrichment-contracts.schema.json) for the
request and response formats.

## Review before release

Run `make test` for automated checks and `make benchmark` to measure exact
word matches in two fiction collections and one news corpus. To compare
editions, run `make benchmark BASELINE=path/to/previous.epub`.
`build/benchmark.json` also reports duplicate examples and lookup results
for [25 sentences](data/linguistic/context-cases.json). Finding a word
doesn't tell you whether a reader found the right meaning.

For the human review:

1. Run `make editorial-review` to create a reproducible sample of 200
   meanings in `build/editorial-review-quality.jsonl`.
2. Match each `request_id` to its entry in
   `build/editorial-review-quality.cards.jsonl`. Compare the learner text
   with the source and the other meanings of the word.
3. In the sample file, record `meaning_error`, `part_of_speech_error` and
   `minor_style_issue` as booleans. Set `reviewed` to `true` for each
   completed row. Leave the cards unchanged.
4. Run `make audit-release`. To start another sample without overwriting
   your work, pass the same new `REVIEW=path/to/sample.jsonl` to both commands.

The audit requires at least 99% approved coverage across source entries
and compounds, no meaning or part-of-speech errors in the sample, and
minor style issues in at most 2% of reviewed meanings. It also checks for
duplicate examples and unsupported rankings. Check conversion in Kindle
Previewer and test lookups on a Kindle before release.

### Publish a preview

Before tagging a new edition, build it with plain `make`. If the dictionary
changed, update both files in `release/` and commit them together:

```sh
cp dist/svsv.epub release/svensk-ordbok.epub
(cd release && shasum -a 256 svensk-ordbok.epub > SHA256SUMS)
```

[CI](.github/workflows/ci.yml) runs the tests on branch pushes and pull
requests. It checks the committed EPUB's checksum and looks for the expected
headword and part of speech in each contextual example.

Push a new version tag such as `v0.2.0` to start the
[release workflow](.github/workflows/release.yml). It repeats the CI checks
and compares a fresh build byte for byte with the committed EPUB. Only a
match can create a draft pre-release. This doesn't run the editorial audit
or publish the draft.

Review the draft in [GitHub Releases](https://github.com/almy/svensk-ordbok-for-kindle/releases).
If you have a device-tested `svensk-ordbok.mobi` for the same edition,
download the draft EPUB, run `shasum -a 256 svensk-ordbok.epub svensk-ordbok.mobi > SHA256SUMS`
and replace the checksum file when you attach the MOBI. Publish the
pre-release manually.

## Credits and licenses

When crediting the Kindle adaptation, please link to
[almy/svensk-ordbok-for-kindle](https://github.com/almy/svensk-ordbok-for-kindle).
The project was inspired by [perkl/sv-sv](https://github.com/perkl/sv-sv).

The main sources are
[Svenska ord, LEXIN](https://doi.org/10.23695/zkzz-bm37) from Språkbanken,
Göteborgs universitet, and [Lexin: Svensk-engelskt lexikon](https://sprakresurser.isof.se/lexin/engelska/)
and [Svenska ord, fourth edition](https://sprakresurser.isof.se/lexin/svenska/)
from Institutet för språk och folkminnen (Isof).

The original software and documentation use the [MIT license](LICENSE).
The dictionary, overlays and data use [CC BY 4.0](LICENSE-DATA).
See [ATTRIBUTION.md](ATTRIBUTION.md) for the full credits, suggested
citation, modifications and historical notice in the Swedish LEXIN archive.
