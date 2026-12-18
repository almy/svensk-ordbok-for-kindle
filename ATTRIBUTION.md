# Credits and reuse

**Suggested credit for the dictionary:**
Ali Myftiu (2026). *Svensk-svensk ordbok*.
Adapted from [Svenska ord, LEXIN](https://doi.org/10.23695/zkzz-bm37)
by Språkbanken, Göteborgs universitet,
[Svenska ord, fourth edition](https://sprakresurser.isof.se/lexin/svenska/), and
[Lexin: Svensk-engelskt lexikon](https://sprakresurser.isof.se/lexin/engelska/)
by Institutet för språk och folkminnen (Isof). Includes selected data from
SALDO and 8 Sidor, and AI-generated explanations and examples.
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Keep the full credits below with the files you share.

If you redistribute the dictionary, overlay, or derived data, include this
credit where appropriate, keep the applicable notices, and describe any
further changes. See [LICENSE-DATA](LICENSE-DATA) and the
[license terms](https://creativecommons.org/licenses/by/4.0/legalcode).

## Original datasets

| File | Source and version | License evidence |
| --- | --- | --- |
| `data/sources/LEXIN.zip` | Språkbanken (2024). *Svenska ord, LEXIN*, second edition. Processed and distributed by Språkbanken, Göteborgs universitet. Updated 2024-01-25. | [Download listing](https://sprakbanken.se/resurser/lexin) and [DOI metadata](https://api.datacite.org/dois/10.23695/zkzz-bm37): CC BY 4.0 |
| `data/sources/swe_swe.xml` | Isof. *Lexin: Svenska ord*, fourth edition, published 2020-03-09. Revision at Göteborgs universitet by Daniel Berg, Sture Berg, Ann-Kristin Hult, Louise Holmer, Christian Sjögreen, Emma Sköldberg, and Maria Toporowska Gronostaj, led by Sven-Göran Malmgren. | [Download listing](https://sprakresurser.isof.se/lexin/svenska/) and [metadata](https://sprakresurser.isof.se/lexin/svenska/metadata.xml): CC BY 4.0 |
| `data/sources/swe_eng.xml` | Institutet för språk och folkminnen (Isof). *Lexin: Svensk-engelskt lexikon*. XML version 2010-04-04, published 2020-03-09. | [Download listing](https://sprakresurser.isof.se/lexin/engelska/) and [metadata](https://sprakresurser.isof.se/lexin/engelska/metadata.xml): CC BY 4.0 |

The preview and transfer archives include the three LEXIN downloads unchanged.
The Git checkout downloads them when you build. [source-lock.json](data/sources/source-lock.json)
records their SHA-256 hashes. Keep these credits with any copies you distribute.

The Swedish ZIP contains a preliminary notice, `lexin_licens.txt`, that
restricts publication and redistribution. Its final paragraph says it applied
through August 2002 and directs readers to Språkbanken for updates. The
current listing mentions limited download but labels the actual ZIP CC BY 4.0.
This project relies on that file-specific listing and the DOI record.
The original notice remains in the ZIP and in the book for reference.

## Supplementary resources

The compact supplement derives from the following [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
resources. [resources-lock.json](data/sources/resources-lock.json) records the versions,
download URLs, and checksums.

| Resource and attribution | Adaptation |
| --- | --- |
| Språkbanken (2017). [SALDO's morphology](https://doi.org/10.23695/agcm-ny22) | Selected word forms, lemma identifiers, and grammatical gender |
| Språkbanken (2021). [Swedish Constructicon](https://doi.org/10.23695/18nd-8m03) | Candidate construction references for editorial review |
| Dana Dannélls, Maria Toporowska Gronostaj, Karin Friberg Heppin, and others. Språkbanken (2021). [Swedish FrameNet](https://doi.org/10.23695/f1sz-0572) | Candidate semantic frame references for editorial review |
| Elena Volodina and Sofie Johansson Kokkinakis (2017). [Kelly](https://doi.org/10.23695/6act-rs25), Språkbanken | Lemma-level priority and CEFR band, not a level for each sense |
| Språkbanken (2025). [8 Sidor](https://doi.org/10.23695/f6ds-f045) | Selected verb-object pairs and expression frequencies, counting distinct source texts |

`data/linguistic/expression-frequency.json` records the pinned corpus checksum,
inventory and candidate checksums, extraction method, and article counts.
Regenerate explicitly with `make expression-frequency` after placing the pinned
archive at `build/attasidor.xml.bz2`; ordinary and preview builds use only the
checked-in aggregate, offline. The importer prefers unambiguous multiword verb
annotations and otherwise uses conservative adjacent, lemmatized matches.
These automatic counts rank expressions, not individual meanings; unattested
phrases tie at zero, with word count and normalized spelling as stable fallback.
No corpus sentences are redistributed.

[Kelly's requested reference](https://sprakbanken.se/en/resources/kelly):
Adam Kilgarriff, Frieda Charalabopoulou, Maria Gavrilidou, Janne Bondi Johannessen,
Saussan Khalil, Sofie Johansson Kokkinakis, Robert Lew, Serge Sharoff,
Ravikiran Vadlapudi, and Elena Volodina (2014).
[Corpus-based vocabulary lists for language learners for nine languages](https://doi.org/10.1007/s10579-013-9251-2).
*Language Resources and Evaluation*, 48, 121-163.

The optional benchmark uses Språkbanken's [CC BY 4.0 word statistics](https://sprakbanken.se/en/faq/what-do-the-corpus-statistic-files-contain)
for [Bonnier novels I](https://doi.org/10.23695/xgmh-y377),
[Norstedts novels](https://doi.org/10.23695/w38w-ag47), and
[8 Sidor](https://doi.org/10.23695/f6ds-f045). It aggregates word counts
by genre and part of speech. The ZIP does not contain these corpora.

## What changed

Ali Myftiu adapted the data for Swedish dictionary lookup. The build converts
the Swedish text to UTF-8, expands inflections, indexes compounds and idioms,
formats pronunciation, and matches English translations to Swedish meanings.
It packages the result as an EPUB with a Kindle lookup index.

OpenAI Codex generated the original learner overlay. GitHub Copilot generated
and reviewed the [included pilot](data/overlays/pilot-approved.xml). The
[extra comparisons](data/linguistic/learner-notes.json) are AI-generated teaching drafts,
separate from the overlay. The [quality edition](data/overlays/quality-overlay.xml) uses
GitHub Copilot for the second review of existing entries and for repairs.
GPT-6.1 Sol assessed the existing entries. GPT-5.6 Sol wrote revisions and
GPT-6.3 Astra evaluated them in separate calls.
For overlay candidates, the pipeline checks structure and runs a
separate AI validation pass. Approval in the overlay means automated approval,
not human review. The additions can contain mistakes. The original LEXIN
publishers did not supply these additions.

## Software and acknowledgments

The [MIT license](LICENSE) applies to Ali Myftiu's original code, schemas,
tests, and software documentation. Keep the copyright and permission notices
in copies or substantial portions of the software. The data license still
applies to any included LEXIN material.

[perkl/sv-sv](https://github.com/perkl/sv-sv) inspired this project.
This acknowledgment does not grant rights to that repository.
The dictionary uses [Amazon's dictionary markup](https://kdp.amazon.com/en_US/help/topic/G2HXJS944GL88DNV).
The archives include the project's own EPUB, not the Kindle Previewer
application, its conversion outputs, or any AI provider's CLI. If you regenerate
content, check the terms for your account:
[Anthropic](https://www.anthropic.com/legal),
[GitHub Copilot](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features),
[OpenAI Europe](https://openai.com/policies/eu-terms-of-use/), and
[OpenAI's publication policy](https://openai.com/policies/sharing-publication-policy/).

This is an independent project. References to Språkbanken, Isof, perkl,
Amazon, Kindle, Anthropic, GitHub, and OpenAI identify sources, inspiration, tools, or
compatibility. They do not imply sponsorship or endorsement. Amazon and all
related marks are trademarks of Amazon.com, Inc. or its affiliates.
