.DEFAULT_GOAL := help
SHELL := /bin/bash

APPS := aml-platform traceflix-platform erp-ai-hybrid otel-demo
SUITE := aml-platform traceflix-platform erp-ai-hybrid

# The four applications are separate repositories, referenced by URL rather
# than vendored here. By default they are expected as sibling directories of
# this one; set APPS_DIR (and KB_APPS_DIR for the harness) to relocate them.
APPS_DIR ?= ..
REPOS := \
	https://github.com/ducanhptitb19cn028/aml-platform \
	https://github.com/ducanhptitb19cn028/traceflix-platform \
	https://github.com/ducanhptitb19cn028/erp-ai-hybrid \
	https://github.com/open-telemetry/opentelemetry-demo

.PHONY: help
help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2}'

# ── Applications ────────────────────────────────────────────────────────────

.PHONY: clone
clone:  ## Clone any application not already checked out beside this repo
	@for url in $(REPOS); do \
		name=$$(basename $$url); \
		if [ -d "$(APPS_DIR)/$$name/.git" ]; then \
			echo "  have     $$name"; \
		else \
			echo "  cloning  $$name"; \
			git clone --quiet $$url "$(APPS_DIR)/$$name" || exit 1; \
		fi; \
	done

.PHONY: pin
pin:  ## Show what each application is currently checked out at
	@for url in $(REPOS); do \
		name=$$(basename $$url); d="$(APPS_DIR)/$$name"; \
		if [ -d "$$d/.git" ]; then \
			printf "  %-22s %s\n" "$$name" "$$(git -C $$d describe --tags --always 2>/dev/null)"; \
		else \
			printf "  %-22s not checked out\n" "$$name"; \
		fi; \
	done

.PHONY: install
install:  ## Install the harness in editable mode
	python -m pip install -e ".[analysis,dev]"

# ── Pre-flight ──────────────────────────────────────────────────────────────

.PHONY: apps
apps:  ## List the suite and its design-space coordinates
	kb apps

.PHONY: verify
verify:  ## Pre-flight every app: backends, live-mode gates, provenance
	@fail=0; for a in $(APPS); do \
		echo "== $$a =="; kb verify $$a || fail=1; echo; \
	done; exit $$fail

.PHONY: independence
independence:  ## Dependency-overlap statistic (paper section 3.2)
	kb independence

# ── Campaign ────────────────────────────────────────────────────────────────
# Not wired yet. See `kb run` -- blocked on the regime-specific SLIs marked
# `status: to-be-instrumented` in slis/*.yaml, which are the point of RQ2.

CAMPAIGN ?= regulatory-detection-matrix

.PHONY: campaign campaign-order analyse
campaign:  ## Execute a campaign matrix (CAMPAIGN=<name>)
	kb run $(CAMPAIGN)

campaign-order:  ## Show a campaign's randomised order without running it
	kb run $(CAMPAIGN) --dry-run

analyse:  ## Collapse a campaign's runs into detection-matrix cells
	kb analyse $(CAMPAIGN)

.PHONY: campaign-all
campaign-all:  ## [BLOCKED] Every context — three of four are not instrumented
	@echo "Only the regulatory context can run: faults/mappings/ has one file,"
	@echo "and slis/transactional.yaml and slis/streaming.yaml query metrics"
	@echo "that no application emits. See docs/campaign.md."
	@exit 1

# ── Quality ─────────────────────────────────────────────────────────────────

.PHONY: lint test
lint:  ## Lint the harness
	ruff check src/

test:  ## Run harness tests
	pytest -q

.PHONY: check-isolation
check-isolation:  ## Enforce the invariant: harness imports no application code
	@if grep -rnE '^\s*(from|import)\s+(apps|aml|traceflix|erp)' src/; then \
		echo "VIOLATION: harness imports application code. See backends/base.py."; \
		exit 1; \
	else echo "ok: harness imports no application code"; fi
