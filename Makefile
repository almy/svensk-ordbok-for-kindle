
PYTHON ?= python3
export PYTHONPATH := $(CURDIR)/src$(if $(PYTHONPATH),:$(PYTHONPATH))
PACKAGE_FILES := $(wildcard src/ordbok/*.py)
PROVIDER ?= claude
ifeq ($(filter $(PROVIDER),claude copilot codex),)
$(error PROVIDER must be claude, copilot or codex)
endif
GENERATION_RUN ?= lexin-generation-$(PROVIDER)-v5
VALIDATION_RUN ?= lexin-validation-$(PROVIDER)-v5
SOURCE_DIR ?= data/sources
BUILD_DIR ?= build
DIST_DIR ?= dist
CHUNK_SIZE ?= 20
CODEX_MODEL ?= gpt-5.6-sol
# gpt-5-mini is API-only; gpt-5.4-mini is the small model a ChatGPT
# subscription account can use through codex.
CODEX_MODEL_BASIC ?= gpt-5.4-mini
CODEX_MODEL_FULL ?= $(CODEX_MODEL)
PARALLEL ?= 3
SOURCE_KINDS ?=
KINDLE_PREVIEWER ?= /Applications/Kindle Previewer 4.app/Contents/MacOS/KindlePreviewer4CLI
COPILOT_MODEL ?= gpt-5.6-sol
CLAUDE_MODEL ?= sonnet
MODEL ?= $(if $(filter claude,$(PROVIDER)),$(CLAUDE_MODEL),$(if $(filter copilot,$(PROVIDER)),$(COPILOT_MODEL),$(CODEX_MODEL_FULL)))
PILOT_DIR ?= $(BUILD_DIR)/pilot-$(PROVIDER)-v4
REVIEW ?= $(BUILD_DIR)/editorial-review-$(if $(QUALITY),quality,balanced).jsonl
CATALOG := $(BUILD_DIR)/catalog-v4.jsonl
INVENTORY := $(BUILD_DIR)/inventory.xml
OVERLAY := $(BUILD_DIR)/active-overlay.xml
# Missing approved inputs must fail closed. DELTA= QUALITY= remains an explicit
# development opt-out; custom experimental deltas do not select the quality edition.
DELTA ?= data/overlays/pilot-approved.xml
QUALITY ?= $(if $(filter data/overlays/pilot-approved.xml,$(DELTA)),data/overlays/quality-overlay.xml)
QUALITY_MANIFEST ?= data/overlays/approved-sha256.json
BASELINE ?= $(BUILD_DIR)/baseline/svsv.epub

RUN_DIR ?= $(BUILD_DIR)/runs/$(GENERATION_RUN)/$(VALIDATION_RUN)
EXPERIMENT_BUILD ?= $(RUN_DIR)/edition
EXPERIMENT_DIST ?= $(RUN_DIR)/dist
# Preserve paid response caches at their established paths. The cache preflight
# verifies both lineages before any model process can run.
GEN_REQUESTS := $(BUILD_DIR)/$(GENERATION_RUN)-requests.jsonl
GEN_RESPONSES := $(BUILD_DIR)/$(GENERATION_RUN)-responses.jsonl
CANDIDATES := $(RUN_DIR)/candidates.jsonl
VAL_REQUESTS := $(BUILD_DIR)/$(VALIDATION_RUN)-requests.jsonl
VAL_RESPONSES := $(BUILD_DIR)/$(VALIDATION_RUN)-responses.jsonl
RUN_OVERLAY := $(RUN_DIR)/approved.xml
GAPS := $(RUN_DIR)/gaps.jsonl
KIND_FLAGS := $(foreach kind,$(SOURCE_KINDS),--source-kind $(kind))
BASIC_MODEL_FLAG := --model $(if $(filter codex,$(PROVIDER)),$(CODEX_MODEL_BASIC),$(MODEL))
FULL_MODEL_FLAG := --model $(MODEL)
BATCH_FLAGS := --provider $(PROVIDER) --chunk-size $(CHUNK_SIZE) --parallel $(PARALLEL)

.PHONY: all sources supplements expression-frequency pilot pilot-smoke benchmark enrich check-run-cache enrichment-requests generate candidates validation-requests validate enrichment-overlay retry-gaps status watch editorial-review audit-release preview-archive kindle test clean distclean

all: $(DIST_DIR)/svsv.epub

$(DIST_DIR)/svsv.epub: $(INVENTORY) $(OVERLAY) $(DIST_DIR)/copyright.html data/linguistic/collocations.json data/linguistic/expression-frequency.json
	$(PYTHON) -m ordbok.learner render --build $(BUILD_DIR) --sources $(SOURCE_DIR) --inventory $(INVENTORY) --dist $(DIST_DIR) --overlay $(OVERLAY)

$(BUILD_DIR)/inventory.xml: $(BUILD_DIR)/lexin_utf8.xml $(SOURCE_DIR)/swe_eng.xml $(SOURCE_DIR)/swe_swe.xml $(SOURCE_DIR)/supplements.xml $(PACKAGE_FILES) data/sources/resources-lock.json data/linguistic/learner-notes.json data/sources/source-lock.json
	$(PYTHON) -m ordbok.learner prepare --build $(BUILD_DIR) --sources $(SOURCE_DIR)

.PHONY: check-overlay
$(OVERLAY): $(CATALOG) $(PACKAGE_FILES) data/overlays/enrichment-overlay.xml $(DELTA) $(QUALITY) $(if $(QUALITY),$(QUALITY_MANIFEST)) check-overlay
	$(PYTHON) -m ordbok.learner merge --build $(BUILD_DIR) --catalog $(CATALOG) $(if $(DELTA),--delta $(DELTA)) $(if $(QUALITY),--quality $(QUALITY) --quality-manifest $(QUALITY_MANIFEST))

$(SOURCE_DIR)/supplements.xml: | $(SOURCE_DIR)/swe_swe.xml
	$(PYTHON) -m ordbok.resources --output $@ --sources $(SOURCE_DIR)

supplements: $(SOURCE_DIR)/swe_swe.xml
	$(PYTHON) -m ordbok.resources --output $(SOURCE_DIR)/supplements.xml --sources $(SOURCE_DIR)

# Explicit import only; ordinary/offline builds use the checked-in aggregate.
# Download the pinned 8 Sidor archive separately, just as for collocations.
expression-frequency: $(INVENTORY)
	$(PYTHON) -m ordbok.expression_frequency $(BUILD_DIR)/attasidor.xml.bz2 $(INVENTORY) data/linguistic/expression-frequency.json

$(SOURCE_DIR)/LEXIN.zip: data/sources/source-lock.json
	$(PYTHON) -m ordbok.enrichment sources --manifest data/sources/source-lock.json --directory $(SOURCE_DIR)
	touch $(SOURCE_DIR)/LEXIN.zip $(SOURCE_DIR)/swe_eng.xml $(SOURCE_DIR)/swe_swe.xml

$(SOURCE_DIR)/swe_eng.xml $(SOURCE_DIR)/swe_swe.xml: | $(SOURCE_DIR)/LEXIN.zip
	$(PYTHON) -m ordbok.enrichment sources --manifest data/sources/source-lock.json --directory $(SOURCE_DIR)

$(DIST_DIR)/copyright.html: $(BUILD_DIR)/lexin_licens.txt $(PACKAGE_FILES) data/sources/source-lock.json data/sources/resources-lock.json $(OVERLAY)
	mkdir -p $(DIST_DIR)
	$(PYTHON) -m ordbok.transform --copyright --source-lock data/sources/source-lock.json --overlay $(OVERLAY) -o $(DIST_DIR)/copyright.html $(BUILD_DIR)/lexin_licens.txt

sources:
	$(PYTHON) -m ordbok.enrichment sources --manifest data/sources/source-lock.json --directory $(SOURCE_DIR) --update-lock

$(CATALOG): $(INVENTORY) $(PACKAGE_FILES)
	$(PYTHON) -m ordbok.enrichment prepare --lexin $< --output $@

pilot pilot-smoke: $(CATALOG)
	$(PYTHON) -m ordbok.pilot --catalog $(CATALOG) --directory $(PILOT_DIR) --provider $(PROVIDER) --model $(MODEL) $(if $(filter pilot-smoke,$@),--smoke-only)

benchmark: all
	$(PYTHON) -m benchmarks.benchmark --epub $(DIST_DIR)/svsv.epub $(if $(wildcard $(BASELINE)),--baseline $(BASELINE)) --cache $(BUILD_DIR)/corpora --output $(BUILD_DIR)/benchmark.json

# One command for the whole enrichment cycle; every stage is resumable, so
# interrupt anytime and run `make enrich` again to continue where it stopped.
enrich: enrichment-overlay
	@$(MAKE) --no-print-directory all BUILD_DIR=$(EXPERIMENT_BUILD) DIST_DIR=$(EXPERIMENT_DIST) INVENTORY=$(INVENTORY) CATALOG=$(CATALOG) DELTA=$(RUN_OVERLAY) QUALITY=
	@$(MAKE) --no-print-directory status
	@echo "Experimental EPUB: $(EXPERIMENT_DIST)/svsv.epub"
	@echo "Run gaps: $(GAPS); run 'make retry-gaps enrich' with the same run IDs to retry."

# Reads on-disk build artifacts directly, so it works from another terminal
# while `make enrich` is still running in the background.
status:
	@$(PYTHON) -m ordbok.enrichment status --catalog $(CATALOG) --requests $(GEN_REQUESTS) --responses $(GEN_RESPONSES) --candidates $(CANDIDATES) --val-requests $(VAL_REQUESTS) --val-responses $(VAL_RESPONSES) --overlay $(OVERLAY) --gaps $(GAPS)

# Re-prints status every 5 minutes (with a live countdown) until no
# `make enrich`/src/ordbok/codex_batch.py process is running anymore (or Ctrl-C).
# Safe to run from another terminal.
watch:
	@while :; do \
		clear; \
		$(MAKE) --no-print-directory status; \
		if ! pgrep -f "make enrich" >/dev/null && ! pgrep -f "ordbok.codex_batch" >/dev/null; then \
			echo; echo "no enrich process running -- final status above."; \
			break; \
		fi; \
		echo; \
		for i in $$(seq 300 -1 1); do \
			printf "\rrefreshing in %3ds (Ctrl-C to stop)" $$i; \
			sleep 1; \
		done; \
		printf "\r"; \
	done

check-run-cache:
	$(PYTHON) -m ordbok.enrichment verify-run-cache --generation-run $(GENERATION_RUN) --validation-run $(VALIDATION_RUN) --generation-response $(GEN_RESPONSES) --validation-response $(VAL_RESPONSES)

enrichment-requests: $(CATALOG) check-run-cache
	$(PYTHON) -m ordbok.enrichment emit-generation --catalog $< --output $(GEN_REQUESTS) --run-id $(GENERATION_RUN)

# Claude/Copilot use MODEL for both depths; Codex sends basic-depth senses
# to CODEX_MODEL_BASIC and full-depth senses to MODEL. Both write into the same responses
# file; resume dedupes by request_id, so re-running either tier is safe.
# SOURCE_KINDS only scopes what actually gets sent to the model here - the
# request file above always covers the full catalog, so import-generation
# (which reads that same file) never mistakes an out-of-scope existing
# response for an unknown/invalid one.
generate: enrichment-requests
	$(PYTHON) -m ordbok.codex_batch generate --input $(GEN_REQUESTS) --output $(GEN_RESPONSES) $(BATCH_FLAGS) --depth basic $(BASIC_MODEL_FLAG) $(KIND_FLAGS)
	$(PYTHON) -m ordbok.codex_batch generate --input $(GEN_REQUESTS) --output $(GEN_RESPONSES) $(BATCH_FLAGS) --depth full $(FULL_MODEL_FLAG) $(KIND_FLAGS)

candidates: generate
	$(PYTHON) -m ordbok.enrichment import-generation --requests $(GEN_REQUESTS) --responses $(GEN_RESPONSES) --output $(CANDIDATES) --run-id $(GENERATION_RUN)

validation-requests: candidates
	$(PYTHON) -m ordbok.enrichment emit-validation --candidates $(CANDIDATES) --output $(VAL_REQUESTS) --generation-run $(GENERATION_RUN) --validation-run $(VALIDATION_RUN)

validate: validation-requests
	$(PYTHON) -m ordbok.codex_batch validate --input $(VAL_REQUESTS) --output $(VAL_RESPONSES) $(BATCH_FLAGS) --depth basic $(BASIC_MODEL_FLAG)
	$(PYTHON) -m ordbok.codex_batch validate --input $(VAL_REQUESTS) --output $(VAL_RESPONSES) $(BATCH_FLAGS) --depth full $(FULL_MODEL_FLAG)

enrichment-overlay: validate
	$(PYTHON) -m ordbok.enrichment build-overlay --catalog $(CATALOG) --candidates $(CANDIDATES) --validations $(VAL_RESPONSES) --output $(RUN_OVERLAY) --gap-report $(GAPS) --generation-run $(GENERATION_RUN) --validation-run $(VALIDATION_RUN) --generation-metadata $(GEN_RESPONSES:.jsonl=.metadata.json) --validation-metadata $(VAL_RESPONSES:.jsonl=.metadata.json)

retry-gaps:
	$(PYTHON) -m ordbok.enrichment prune-rejected --gaps $(GAPS) --errors $(CANDIDATES:.jsonl=.errors.jsonl) --generation-response $(GEN_RESPONSES) --validation-response $(VAL_RESPONSES) --generation-run $(GENERATION_RUN) --validation-run $(VALIDATION_RUN)

# Previewer 4 writes a KPF or MOBI, depending on the book.
kindle: all
	mkdir -p $(BUILD_DIR)/kindle-v4
	"$(KINDLE_PREVIEWER)" $(DIST_DIR)/svsv.epub --convert --output $(BUILD_DIR)/kindle-v4 --locale en
	grep -q '"Success","0","0"' $(BUILD_DIR)/kindle-v4/Summary_Log.csv
	@echo "Conversion OK: 0 errors, 0 quality issues. EPUB: $(DIST_DIR)/svsv.epub"
	@echo "Test lookup on a Kindle device separately using data/linguistic/context-cases.json."

preview-archive: all
	$(PYTHON) -m scripts.package_preview

editorial-review: $(OVERLAY)
	$(PYTHON) -m ordbok.enrichment prepare-editorial-review --catalog $(CATALOG) --overlay $(OVERLAY) --output $(REVIEW) --sample-size 200

audit-release: $(OVERLAY)
	$(PYTHON) -m ordbok.enrichment audit-release --catalog $(CATALOG) --overlay $(OVERLAY) --editorial-review $(REVIEW) --report $(BUILD_DIR)/release-audit-v4.json

test:
	$(PYTHON) -m unittest discover -s tests

$(BUILD_DIR)/lexin_utf8.xml: $(BUILD_DIR)/LEXIN.xml
	iconv -f LATIN1 -t UTF-8 $(BUILD_DIR)/LEXIN.xml | sed s/ISO-8859-1/utf-8/ > $@

$(BUILD_DIR)/LEXIN.xml: $(BUILD_DIR)/LEXIN.zip
	unzip -o $(BUILD_DIR)/LEXIN.zip -d $(BUILD_DIR) LEXIN.xml lexin_licens.txt
	touch $(BUILD_DIR)/LEXIN.xml $(BUILD_DIR)/lexin_licens.txt

$(BUILD_DIR)/lexin_licens.txt: $(BUILD_DIR)/LEXIN.xml
	test -f $@ || unzip -o $(BUILD_DIR)/LEXIN.zip -d $(BUILD_DIR) lexin_licens.txt

$(BUILD_DIR)/LEXIN.zip: $(SOURCE_DIR)/LEXIN.zip
	mkdir -p $(BUILD_DIR)
	cp $(SOURCE_DIR)/LEXIN.zip $@

# clean removes only regenerable output; model responses in build/ cost real
# money to recreate, so they are only removed by distclean.
clean:
	rm -rf $(DIST_DIR) src/ordbok/__pycache__ tests/__pycache__ benchmarks/__pycache__ scripts/__pycache__

distclean: clean
	rm -rf $(BUILD_DIR) $(SOURCE_DIR)/extra
	rm -f $(addprefix $(SOURCE_DIR)/,LEXIN.zip swe_eng.xml swe_swe.xml supplements.xml)
