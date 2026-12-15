GW ?= http://localhost:8080
RESULTS := benchmarks/results
MODEL ?= llama3.2:1b
# IoT tier (Class C) — device-sim is the harness: telemetry source + ground-truth oracle.
SIM ?= http://localhost:8005
DURATION ?= 120
SKU ?= SKU-900
UNITS ?= 1
# Host toolchains for the `compile` and `test` targets below.
MVN ?= mvn
PY ?= python3

# ---------------- Shell ----------------
# Every recipe below is POSIX sh. GNU Make on Windows only uses a POSIX shell if it finds
# one; otherwise it falls back to cmd.exe and the first `|| { ...; }` dies with
# "'{' is not recognized as an internal or external command". Git for Windows ships a
# POSIX sh, so point SHELL at it and put its coreutils (mkdir, curl, rm) on PATH.
# The 8.3 short path avoids the space in "Program Files", which make cannot quote here.
ifeq ($(OS),Windows_NT)
  GIT_SH := $(firstword $(wildcard C:/PROGRA~1/Git/usr/bin/sh.exe \
                                   C:/PROGRA~2/Git/usr/bin/sh.exe \
                                   $(subst \,/,$(LOCALAPPDATA))/Programs/Git/usr/bin/sh.exe))
  ifeq ($(GIT_SH),)
    $(warning No POSIX sh found. Install Git for Windows, or run these targets from Git Bash.)
  else
    SHELL := $(GIT_SH)
    .SHELLFLAGS := -c
    export PATH := $(dir $(GIT_SH));$(PATH)
  endif
endif

.PHONY: build compile compile-java compile-python compile-ui \
        test test-java test-python test-it \
        up up-gpu down down-volumes seed logs \
        ollama-pull ollama-list \
        k8s-load k8s-up k8s-forward k8s-seed k8s-status k8s-down \
        bench-b1 bench-b2 bench-b4-baseline bench-b4-ai \
        bench-b5 bench-b6-sync bench-b6-async stats \
        iot-up iot-truth iot-report iot-reset iot-shrink \
        bench-b7-c0 bench-b7-c1 bench-b8 api-test \
        up-multimodal up-edge-fusion bench-b7-c2 bench-b7-c3 \
        research-test research-train research-agents

# ---------------- Compile gate ----------------
# `docker compose build` compiles each Java service INSIDE its own image with
# -DskipTests, one image at a time, from that module's pom alone. So a broken module is
# reported only when its turn comes — minutes into a 16-image build — and test sources
# are never compiled at all. These targets compile every tier on the host first, in one
# pass, in ~15 s.
#
# Compiling only proves it BUILDS. It does not run tests: a compile-clean service can
# still be wrong (the AssistResult Map.copyOf NPE type-checked perfectly and degraded
# every Class B sync request). Run `make test` for that.
#
# SKIP_COMPILE=1 bypasses the gate on a Docker-only host with no JDK/Node installed —
# the images carry their own toolchains, so `make build` still works there:
#   SKIP_COMPILE=1 make build
compile: compile-java compile-python compile-ui

# test-compile, not package: compiles main AND test sources without running tests or
# building jars. The image rebuilds the jar anyway, so packaging here is pure waste.
compile-java:
	@command -v $(MVN) >/dev/null 2>&1 || { echo "$(MVN) not found: install Maven, or run 'SKIP_COMPILE=1 make build'"; exit 1; }
	$(MVN) -q -B test-compile

# Syntax check only, stdlib-only so it needs no venv: catches the typo, not the bad
# import. Covers the AI layer (ai/) and the IoT edge agent (devices/).
compile-python:
	$(PY) -m compileall -q ai devices research

# The ui image builds its own copy; this just fails fast on a type error first.
compile-ui:
	@test -d ui/node_modules || { echo "ui/node_modules missing: run 'npm ci --prefix ui', or 'SKIP_COMPILE=1 make build'"; exit 1; }
	cd ui && npm run typecheck

# --profile multimodal also builds perception-service and tools-mcp, which k8s-load
# side-loads; building an image starts nothing, so the default `up` is unchanged.
build: $(if $(SKIP_COMPILE),,compile)
	docker compose --profile multimodal build

# ---------------- Tests ----------------
# `compile` proves it BUILDS; this proves it WORKS. Deliberately not wired into `build`:
# it is far slower than the compile gate, and `test-it` needs a Docker daemon.
#
# The split mirrors the poms: surefire runs the fast *Test classes, failsafe runs the
# Testcontainers *IT classes against real PostgreSQL 16. `mvn test` never runs an *IT.
test: test-java test-python

test-java:
	$(MVN) -B test

# Integration tests — boots real containers, so Docker must be running.
test-it:
	$(MVN) -B verify

# Each ai/<service> is its own pytest rootdir — that is what the otherwise-empty
# conftest.py marks. One top-level pytest run would collide on the duplicate main.py
# and tests/ basenames, so they run a directory at a time. Every suite runs even if an
# earlier one fails: a missing dependency in one service should not hide the rest.
test-python:
	@$(PY) -m pytest --version >/dev/null 2>&1 || { echo "pytest not found for '$(PY)': run '$(PY) -m pip install pytest', or 'make test PY=python'"; exit 1; }
	@fail=0; \
	for d in ai/*/ devices/edge/edge-agent/ devices/edge/fusion-agent/ research/; do \
	  [ -d "$$d/tests" ] || continue; \
	  echo "==> $$d"; \
	  ( cd "$$d" && $(PY) -m pytest -q ) || fail=1; \
	done; \
	[ $$fail -eq 0 ] || { echo "one or more Python suites failed (a service's own requirements.txt may not be installed on the host)"; exit 1; }

up:
	docker compose up -d
	@echo "Grafana:    http://localhost:3000"
	@echo "Prometheus: http://localhost:9090"
	@echo "Tempo:      http://localhost:3200"
	@echo "Gateway:    $(GW)"

# Same as `up` but runs Ollama on an NVIDIA GPU (needs the nvidia container runtime)
up-gpu:
	docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d
	@echo "Ollama on GPU. Gateway: $(GW)"

down:
	docker compose down

down-volumes:
	docker compose down -v

seed:
	./scripts/seed.sh

logs:
	docker compose logs -f --tail=50

# Pull an LLM into the in-network Ollama service (e.g. make ollama-pull MODEL=llama3.1)
ollama-pull:
	docker compose exec ollama ollama pull $(MODEL)

ollama-list:
	docker compose exec ollama ollama list

# ---------------- Kubernetes ----------------
# Namespaces: observability | microservice | ai-services. See docs/k8s.md.
# k8s-forward maps the cluster onto the same localhost ports compose used, so every
# bench-* target below runs against the cluster unchanged.

# Side-load the images built by `make build` into the kind nodes' containerd.
k8s-load:
	./scripts/k8s-load-images.sh

# Full deploy (run `make build && make k8s-load` first, and `make down` to free ports).
k8s-up:
	./scripts/k8s-deploy.sh

k8s-forward:
	./scripts/k8s-forward.sh

# Seed through the forwarded gateway — reuses the exact same script as compose.
k8s-seed:
	./scripts/seed.sh

k8s-status:
	@kubectl get pods -n observability -o wide
	@kubectl get pods -n microservice -o wide
	@kubectl get pods -n ai-services -o wide

k8s-down:
	kubectl delete namespace observability microservice ai-services --ignore-not-found

$(RESULTS):
	mkdir -p $(RESULTS)

# Benchmark 1: end-to-end latency per request class (A, A', B)
bench-b1: $(RESULTS)
	k6 run -e GW=$(GW) benchmarks/k6/b1_latency.js --summary-export $(RESULTS)/b1.json

# Benchmark 2: dependency complexity from traces (run after b1 has produced traffic)
bench-b2: $(RESULTS)
	python3 scripts/trace_metrics.py --tempo http://localhost:3200 \
		--service api-gateway --limit 200 --out $(RESULTS)/b2_metrics.csv

# Benchmark 4: scalability ramps
bench-b4-baseline: $(RESULTS)
	k6 run -e GW=$(GW) -e CLASS=A benchmarks/k6/b4_scalability.js \
		--summary-export $(RESULTS)/b4_baseline.json

bench-b4-ai: $(RESULTS)
	k6 run -e GW=$(GW) -e CLASS=B_ai benchmarks/k6/b4_scalability.js \
		--summary-export $(RESULTS)/b4_ai.json

# Benchmark 5: resilience — run alongside steady b1 load in another terminal
bench-b5:
	./benchmarks/chaos/b5_kill_ai_layer.sh rag-service 60

# Benchmark 6: sync vs event-driven AI (the headline experiment)
bench-b6-sync: $(RESULTS)
	k6 run -e GW=$(GW) -e MODE=sync benchmarks/k6/b6_sync_vs_async.js \
		--summary-export $(RESULTS)/b6_sync.json

bench-b6-async: $(RESULTS)
	k6 run -e GW=$(GW) -e MODE=async benchmarks/k6/b6_sync_vs_async.js \
		--summary-export $(RESULTS)/b6_async.json

# ---------------- IoT tier / Class C (docs/iot/) ----------------
# Bring up just the IoT tier against an already-running core stack.
iot-up:
	docker compose up -d mosquitto iot-ingest edge-agent device-sim
	@echo "device-sim: $(SIM)  ·  edge-agent: http://localhost:8006/stats  ·  iot-ingest: http://localhost:8087"

# Physical truth vs the ERP's belief, per shelf.
iot-truth:
	@curl -s $(SIM)/truth | python3 -m json.tool

# Decision accuracy + belief-truth divergence for the current run.
iot-report:
	@curl -s $(SIM)/oracle/report | python3 -m json.tool

# Clear scoring between repetitions without restarting containers.
iot-reset:
	@curl -s -X POST $(SIM)/oracle/reset | python3 -m json.tool

# Inject a discrepancy by hand: take stock without scanning it out (shrinkage).
iot-shrink:
	@curl -s -X POST $(SIM)/shelves/$(SKU)/pick -H 'Content-Type: application/json' \
		-d '{"units": $(UNITS), "scanned": false}' | python3 -m json.tool

# Benchmark 7: actuation path, C0 (rule) vs C1 (AI). Run BOTH — the paired contrast is
# the finding, exactly as with B5's fail_open/fail_closed pair.
bench-b7-c0: $(RESULTS)
	./benchmarks/iot/b7_actuation.sh C0 $(DURATION)

bench-b7-c1: $(RESULTS)
	./benchmarks/iot/b7_actuation.sh C1 $(DURATION)

# ---------------- Multimodal track (docs/design/multimodal-agents.md) ----------------
# The new services sit behind compose profiles so the default stack — and every baseline
# measured on it — is unchanged.
up-multimodal:
	docker compose --profile multimodal up -d
	@curl -s http://localhost:8009/health | python3 -m json.tool || true

# Edge placement arm: fusion-agent fuses on the "Pi"; perception-service prefers its beliefs.
up-edge-fusion:
	FUSION_PLACEMENT=edge docker compose --profile multimodal --profile edge-fusion up -d

# C2: the small multimodal model alone. C3: C2 escalating to the LLM when unsure or
# when its sensors disagree. Same oracle, same discrepancies, same actuation as C0/C1.
# Turn the extra sensors on in device-sim first, or C2 decides from weight alone:
#   IOT_MODALITIES=weight,tof,imu,temp docker compose up -d device-sim
bench-b7-c2: $(RESULTS)
	./benchmarks/iot/b7_actuation.sh C2 $(DURATION)

bench-b7-c3: $(RESULTS)
	./benchmarks/iot/b7_actuation.sh C3 $(DURATION)

# Research plane: torch/TF/MCP live in the gitignored .venv, never in a runtime image.
#   python -m venv --system-site-packages .venv && .venv/Scripts/pip install -r research/requirements.txt
RPY ?= .venv/Scripts/python.exe
research-test:
	cd research && ../$(RPY) -m pytest -q

# Train the default C2 model on simulated data (≈3 min on a laptop CPU), then publish:
#   cd research && python -m ml.cli publish --run runs/c2-default
research-train:
	cd research && ../$(RPY) -m ml.cli train --config-json '{"seed": 0, "epochs": 20}' --out runs/c2-default

# .claude/ is gitignored here; the versioned subagent definitions live in research/agents.
research-agents:
	mkdir -p .claude/agents && cp research/agents/*.md .claude/agents/

# Benchmark 8: ambient telemetry load as an orthogonal factor over the B1 workload.
# Reuses b1_latency.js unchanged — that is the point: it answers "do the findings hold
# when the mesh is not otherwise idle?" without a new load model.
bench-b8: $(RESULTS)
	./benchmarks/iot/b8_ambient_load.sh

# API tests over the HTTP surface (49 requests, 80 assertions), organised by request
# class so a failure names the class rather than a controller. Needs the stack up and
# seeded. WRITES TO THE DATABASE — do not run against a stack mid-benchmark.
#   ERP_DEPTH=full make api-test   asserts the real stock position instead of the 501
api-test:
	@command -v newman >/dev/null 2>&1 || { echo "newman not found: npm install -g newman"; exit 1; }
	@mkdir -p benchmarks/results
	newman run postman/erp-ai-hybrid.postman_collection.json \
	  -e postman/local.postman_environment.json \
	  --env-var erp_depth=$${ERP_DEPTH:-thin} \
	  --delay-request 500 \
	  --reporters cli,json --reporter-json-export benchmarks/results/api-test.json

# Statistical comparison of two CSV result sets
stats:
	@echo "usage: python3 scripts/stats_compare.py baseline.csv treatment.csv --column latency_ms"
