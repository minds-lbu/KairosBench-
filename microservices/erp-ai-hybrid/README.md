# ERP AI-Hybrid Microservices Testbed

Research platform for: **Design and Empirical Evaluation of an AI-Hybrid Microservices Architecture — LLM-RAG Services as First-Class Citizens in ERP Systems.**

Main keyword: **microservices architecture**. AI-hybrid = architectural extension. Observability (OpenTelemetry → Tempo/Prometheus/Grafana) = **measurement instrument only**.

## Layout

```
services/          ERP core (Spring Boot 3, Java 21) + llm-gateway
  api-gateway/       Spring Cloud Gateway — single entry point, root of every trace; JWT gate
  auth-service/      JPA users (BCrypt), issues HS256 JWTs validated statelessly at the gateway
  customer-service/  JPA; membership tier, status, and a credit line (check/charge/release)
  product-service/   JPA catalog; price, tax class, active flag, volume-discount line quotes
  inventory-service/ JPA; on-hand vs reserved, reservation lifecycle (hold/commit/release) + TTL sweeper + ledger
  order-service/     composite saga (customer→product→inventory→credit) + order state machine + AI-replacement endpoint
  llm-gateway/       the AI choke point: circuit breaker, fail_open/fail_closed, sync + Kafka async
  iot-ingest/        IoT tier entry (Class C): ingest → detect divergence → resolve (C0 rule | C1 via llm-gateway) → ERP write
devices/           IoT device + edge tier (docs/iot/)
  edge/edge-agent/   fog node: MQTT dedupe + triage, forwards to iot-ingest (the protocol boundary)
  edge/mosquitto/    broker config (ACL/TLS template for the physical rig)
  firmware/          ESP32 sensor nodes — shelf-node (PlatformIO, hexagonal) + a calibration sketch.
                     83 host tests green, links for S3 and WROOM-32; not yet flashed (README §4)
ai/                AI layer (Python 3.12, FastAPI)
  rag-service/       LangGraph retrieve→generate pipeline (LangChain adapters over HTTP)
  knowledge-service/ chunking + pluggable embeddings + vector search
  rag-worker/        Kafka consumer — event-driven architecture (Benchmark 6B)
  mock-llm/          calibrated lognormal latency model + chaos knobs (controlled baseline)
  local-llm/         adapter to a real self-hosted OpenAI-compatible LLM (Ollama/vLLM/llama.cpp/…)
  device-sim/        IoT HARNESS — controlled telemetry source + ground-truth oracle (mock-llm's role, for sensors)
observability/     otel-collector, Tempo, Prometheus, Grafana provisioning
ui/                operations console (React + TypeScript, nginx-served, proxies /api) — http://localhost:3001
                   eight panes covering every route in the gateway's table: the Class-A saga
                   end to end, the material ledger incl. reversal and counts, master data,
                   and Class A′/B over both the sync and the queued path
postman/           API tests — 49 requests, 80 assertions, organised BY REQUEST CLASS (`make api-test`)
benchmarks/        k6 scripts (B1, B4, B6) + chaos (B5)
scripts/           seed data, trace-derived metrics (B2), statistics
docs/              manual.md (INSTALL / OPERATE / MEASURE / TROUBLESHOOT — start here),
                   metrics.md (RQ→metric table), architecture.md, experiment-protocol.md
  design/            NEXT — scalable warehouse: BLE device tier, deepened ERP domain, RBAC knowledge, admin + recommendation (design only)
data/knowledge/    seed corpus for RAG (ERP policy documents)
```

## Quickstart

> Running this for the first time, or something is broken? **[docs/manual.md](docs/manual.md)**
> is the operator's manual: prerequisites, a first run with verification checkpoints, how to
> use the console, the four mistakes that invalidate a measurement run, and a
> symptom-indexed troubleshooting section. This README stays the reference.

```bash
cp .env.example .env
make compile        # optional: compile every service on the host (~15 s) without Docker
make build          # runs `make compile` first; first build downloads Maven deps + OTel agents (needs network)
make up
make seed
```

`make build` gates on `make compile` — Java (`mvn test-compile`, all 8 modules), Python
(`compileall` over `ai/` and `devices/`) and the console (`tsc`). Each image otherwise
compiles its own service in isolation with `-DskipTests`, so without the gate a broken
module surfaces minutes into a 16-image build and test sources are never compiled at
all. On a Docker-only host with no JDK/Node, bypass it with `SKIP_COMPILE=1 make build`.

On Kubernetes instead (namespaces `observability` / `microservice` / `ai-services`) —
see [docs/k8s.md](docs/k8s.md):

```bash
make build && make down     # build images, free the ports compose holds
make k8s-load               # side-load images into the cluster nodes
make k8s-up
make k8s-forward            # maps the cluster onto the same localhost ports
make k8s-seed
```

`k8s-forward` reuses compose's ports (8080/3000/9090/3200), so every `make bench-*`
target and `scripts/trace_metrics.py` run against the cluster unchanged.

Smoke test (the gateway enforces JWT by default — log in first):

```bash
# Authenticate (the seed account is created on startup)
TOKEN=$(curl -s -X POST localhost:8080/api/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"erp-admin","password":"erp-admin-pw"}' | python -c 'import sys,json;print(json.load(sys.stdin)["token"])')
H="Authorization: Bearer $TOKEN"

# Class A — baseline ERP flow (saga: customer→product→inventory→credit).
# Single line, or multi-line via "lines":[{"sku":...,"quantity":...}, ...]
curl -X POST localhost:8080/api/orders -H "$H" -H 'Content-Type: application/json' \
  -d '{"customerId":1,"sku":"SKU-100","quantity":1}'

# Order lifecycle: advance CONFIRMED→PICKING→PACKED→SHIPPED (ships = commit stock); or cancel (release + refund)
curl -X POST localhost:8080/api/orders/1/advance -H "$H"
curl -X POST localhost:8080/api/orders/1/cancel  -H "$H"

# Class A' — AI replacement (natural-language order lookup)
curl -X POST localhost:8080/api/orders/nl-lookup -H "$H" -H 'Content-Type: application/json' \
  -d '{"query":"What is the status of order 1?"}'

# Class B — AI augmentation (knowledge Q&A)
curl -X POST localhost:8080/api/v1/assist -H "$H" -H 'Content-Type: application/json' \
  -d '{"query":"What is the return policy for opened electronics?"}'

# Architecture B — async submit + poll
curl -X POST localhost:8080/api/v1/assist/async -H "$H" -H 'Content-Type: application/json' \
  -d '{"query":"How long do stock reservations last?"}'
```

Set `GATEWAY_AUTH_ENABLED=false` in `.env` to drop the JWT gate for a clean baseline (auth becomes an experimental factor rather than a fixed cost).

Grafana: http://localhost:3000 (anonymous admin) · Prometheus: :9090 · Tempo: :3200 · cAdvisor: :8088

## RAG pipeline: LangGraph + LangChain

`rag-service` orchestrates RAG as a LangGraph `StateGraph`:

```
retrieve ──▶ generate ──▶ END
```

Two constraints keep the framework from quietly changing the system under measurement.
Read them before "modernising" this code:

1. **Retrieval is a network hop, not an in-process vector store.**
   `KnowledgeServiceRetriever` (a LangChain `BaseRetriever`, in `ai/rag-service/adapters.py`)
   calls **knowledge-service over HTTP**. The tutorial setup — FAISS/Chroma inside
   rag-service — would delete a service from the request path, and the dependency-complexity
   metrics this study reports (service hops, trace depth, AIS/ADS) are measurements *of that
   topology*. LangChain orchestrates the architecture here; it must not absorb it.

2. **Generation goes through the LLM service's own `/v1/completions`, not a stock chat model.**
   mock-llm's contract carries `mode` and `query` so its deterministic extraction (first
   integer in the query → `orderId`) happens server-side. That determinism is a methodology
   invariant, and **Class A′ depends on it** — a generic `ChatOpenAI` would silently break
   the NL order lookup. A test (`tests/test_graph.py`) guards exactly this.

The graph is **linear** on purpose. A self-correcting / re-retrieving graph (CRAG-style)
would make hop count and latency input-dependent and invalidate every B1/B4/B6 number —
add conditional re-retrieval only together with a full re-baseline.

The pipeline stays hexagonal: `retrieve`/`generate` are injected ports passed through the
graph's `configurable`, so it runs under test with fakes, and rag-worker still drives the
*same* pipeline over HTTP (invariant #4). Node spans (`rag.retrieve`, `rag.generate`) are
INTERNAL-kind, which keeps service-hop and RPC-count metrics comparable — see the
collection-change note in `docs/metrics.md` for what *did* shift (depth +1, spans +2).

## LLM backend: real vs. controlled

`rag-service` talks to whatever `LLM_URL` points at — the two backends share an
identical `/v1/completions` contract, so nothing else changes:

| Backend | `LLM_URL` | Role |
|---|---|---|
| **local-llm** (default) | `http://local-llm:8004` | Real self-hosted model — ecological validity |
| **mock-llm** | `http://mock-llm:8003` | Calibrated lognormal latency — controlled baseline that isolates the *architectural* effect |

`local-llm` is a thin adapter; by default it talks to the **in-network `ollama` service**
that ships with the compose stack. `make up` starts Ollama and a one-shot `ollama-pull`
that downloads the default model (`llama3.2:1b`, ~1.3 GB) into a persistent `ollama` volume
— so the real LLM works out of the box, no host setup.

```bash
make up                              # brings up Ollama + auto-pulls llama3.2:1b
make ollama-pull MODEL=llama3.1      # pull another model
make ollama-list                     # list installed models
# then set LOCAL_LLM_MODEL=<model> in .env and: docker compose up -d local-llm
```

**GPU:** run Ollama on an NVIDIA GPU with `make up-gpu` (or
`docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d`). It needs an NVIDIA
GPU + the nvidia container runtime; the default `make up` stays CPU-only so the stack is
portable. GPU is dramatically faster — on an RTX 3060 Laptop, `llama3.2:1b` warm generation
runs ~250–460 ms vs ~7 s on CPU. Keep the GPU override in a separate file so it never breaks
CPU-only hosts.

To use a **different runtime** instead of the bundled Ollama, override `LOCAL_LLM_BASE_URL`
in `.env` — any OpenAI-compatible `/v1` endpoint works (vLLM, llama.cpp, LM Studio, TGI, or
a host process via `http://host.docker.internal:11434/v1`; `extra_hosts` makes that resolve
on Linux too).

If the backend is unreachable (or the model is still downloading), the call surfaces as a
502 and the llm-gateway circuit breaker degrades exactly as with the mock path — B5
resilience semantics are unchanged. Flip back to the controlled baseline any time with
`LLM_URL=http://mock-llm:8003`.

A provisioned Grafana dashboard **ERP AI-Hybrid — Overview** (folder *ERP AI-Hybrid*) ships
latency-by-request-class (p95), throughput, error-rate-per-service (B5), the llm-gateway→rag
circuit breaker, Kafka consumer lag, and per-service CPU/memory.

## ERP domain model

The ERP core carries real business logic (persisted in PostgreSQL) so the Class-A baseline
is a genuine microservices transaction, not a trivial CRUD write — which makes the A-vs-A′
comparison and the RQ1 dependency-coupling metrics meaningful. Placing an order runs a saga:

1. **auth-service** — the gateway validates the caller's JWT (HS256, issued by auth-service).
2. **customer-service** — the customer must be `ACTIVE`; the membership tier sets an order
   discount (STANDARD 0 % / SILVER 5 % / GOLD 10 %); the total must fit inside the credit line.
3. **product-service** — each line is priced from the catalog (unit price, tax class, and a
   volume discount: 5 % from 10 units, 10 % from 50); inactive products are rejected.
4. **inventory-service** — stock is *held* (available = on-hand − reserved) with a 15-minute
   TTL; a scheduled sweeper auto-releases expired holds; every change is written to a ledger.
5. **order-service** — composes the above, charges the credit line, and persists the order.
   If any step fails, earlier holds/charges are **compensated** (released). The order then
   advances through a state machine `CONFIRMED → PICKING → PACKED → SHIPPED → DELIVERED`
   (shipping **commits** the reservations; on-hand leaves) or is cancelled (holds released,
   credit refunded) — mirroring the states in `data/knowledge/order-states.md`.

Pricing, tax, and the 15-minute reservation window match the RAG knowledge corpus, so the
Class-B / A′ AI answers stay truthful about how the system actually behaves.

## IoT tier — Class C, the actuation path

Full design in [docs/iot/](docs/iot/README.md); the architecture is drawn in
[docs/architecture.drawio](docs/architecture.drawio).

**Multimodal track (C2/C3).** A small multimodal fusion model (C2) and a cascade that
escalates to a bounded LLM agent over MCP (C3), paired with C0/C1 on the same oracle —
separate from the KairosBench campaigns. Opt-in via `make up-multimodal`; the default stack
is unchanged. See [docs/design/multimodal-agents.md](docs/design/multimodal-agents.md) and
[research/](research/README.md).

Classes A, A′ and B are all **user-initiated reads**. Class C is **machine-initiated and
writes ERP state**, which is what makes it a different kind of question:

| Class | Definition | Decides with |
|---|---|---|
| **C0** | Telemetry discrepancy resolved by a deterministic threshold rule | one instantaneous number |
| **C1** | Same discrepancy, same three available outcomes, resolved by a RAG decision | the same number **plus** recent reading history and how long the divergence has been open |

C0↔C1 is the A↔A′ pairing applied to the write path. The comparison is meaningful because
a shelf sensor gives **physical ground truth**: `ai/device-sim` knows whether stock actually
left unscanned, so every decision is scoreable. That turns `fail_open` from apparently free
into a measurable wrong-mutation rate, and `fail_closed` into belief−truth divergence in
unit·minutes.

The case that separates the two classes is a **pick in flight** — stock lifted off the shelf
but not yet scanned at the RFID gate. On an instantaneous reading it is identical to
shrinkage, so no threshold classifies both correctly; only the gate-scan window from the
retrieved policy separates them. This is a genuine trade-off, not a rigged win: waiting out
the window costs C1 early detection, so net accuracy depends on the pick-to-shrinkage ratio
(`IOT_PICK_RATE` vs `IOT_DISCREPANCY_RATE`) — sweep it rather than fixing it.

```bash
make up && make iot-up          # adds mosquitto, iot-ingest, edge-agent, device-sim
make iot-truth                  # physical truth vs the ERP's belief, per shelf
make iot-shrink SKU=SKU-900 UNITS=1   # take stock without scanning it out
make iot-report                 # decision accuracy + belief-truth divergence
make bench-b7-c0 && make bench-b7-c1  # the paired comparison
```

Two invariants hold on this path exactly as they do for A′/B: **all AI goes through
llm-gateway** (iot-ingest has no rag-service URL), and **device telemetry never enters the
observability plane** — it is product data on MQTT→HTTP→Kafka, while OTel remains the
instrument. Class C also runs on a **disjoint SKU partition (`SKU-9xx`)** so it cannot
contaminate the Class-A baseline it mutates alongside.

## Benchmarks → RQs

| Target | Benchmark | RQ | Notes |
|---|---|---|---|
| `make bench-b1` | B1 end-to-end latency by request class | RQ1/RQ3 | A vs A′ vs B; B3 (communication overhead) is derived from the same traces |
| `make bench-b2` | B2 dependency complexity | RQ1 | hops, depth, critical path from Tempo |
| `make bench-b4-*` | B4 scalability 100/500/1000 VUs | RQ2 | run baseline and AI separately |
| `make bench-b5` | B5 resilience (kill AI layer) | RQ4 | repeat under `AI_FAILURE_MODE=fail_open` and `fail_closed` — that contrast is the finding |
| `make bench-b6-*` | B6 sync vs event-driven AI | RQ3/RQ4 | the headline experiment |
| `make bench-b7-c0` / `bench-b7-c1` | B7 actuation path, C0 rule vs C1 AI | RQ1/RQ4 | run **both** — the paired contrast is the finding; repeat per failure mode |
| `make bench-b8` | B8 ambient telemetry load | RQ2/RQ4 | re-runs B1 across `IOT_RATE` — closes the "your mesh was idle" validity threat |

Requires [k6](https://k6.io) and Python 3 with `pip install -r benchmarks/requirements.txt` on the host.

## Methodology notes

- **Workload model:** three request classes (baseline / AI-replacement / AI-augmentation) prevent the apples-to-oranges "AI is slower" triviality — see `docs/metrics.md`.
- **Mock LLM:** lognormal latency calibrated from real provider measurements isolates the architectural effect; sensitivity analysis via `MOCK_LLM_P50_MS` profiles. Real self-hosted-LLM runs (`ai/local-llm`) go in an appendix for ecological validity.
- **Statistics:** ≥10 reps, warm-up discarded, Mann-Whitney U + Cliff's delta (`scripts/stats_compare.py`).
- Full protocol: `docs/experiment-protocol.md`.

## Status / known gaps

Compile-verified and smoke-tested end-to-end (all 17 containers up; Classes A, A′, B and the
async submit→Kafka→poll loop exercised; all 11 services appear in Tempo traces; Prometheus,
actuator metrics, and the Grafana dashboard verified live). Fixes applied during that pass:

- **llm-gateway** imported `ClientHttpRequestFactories` from the wrong package (compile error) — corrected to `org.springframework.boot.web.client`.
- **Kafka**: the former `bitnami/kafka:3.7` tag was removed from Docker Hub (2025); switched to the official `apache/kafka:3.7.1` (KRaft) with plain `KAFKA_*` env config.
- **AI-layer images**: `opentelemetry-bootstrap` needs `pkg_resources`, which `python:3.12-slim` no longer bundles; pinned `setuptools<80` in the four AI Dockerfiles.
- **Metrics**: `micrometer-registry-prometheus` was missing, so the `services-actuator` scrape job (and the Resilience4j circuit-breaker metrics that B5 depends on) was dead — added to all seven Java services.
- **Resource limits** (`deploy.resources`) added for every container via shared anchors; tune per experiment and keep identical across compared runs.
- **cAdvisor** added for per-container CPU/memory across the whole system (incl. the Python AI layer). Its `name` label resolves on Linux Docker hosts; on Docker Desktop (Windows/Mac) the docker factory can't read names, so run measurement passes on a Linux host (or use `docker stats`).

Also done since:

- **Class A′ extraction semantics fixed.** Extraction now operates on the user's *query*, not the RAG context: `mock-llm` takes the first integer in the query, and `local-llm` prompts the model to extract the order id from the question only (with a query-scoped regex fallback). A′ now returns the intended order — verified end-to-end on both backends (`"status of order 1?"` → order id 1 → the real order).
- **Real self-hosted LLM** added (`ai/local-llm`, default `LLM_URL`), served by a bundled in-network **Ollama** (auto-pulls `llama3.2:1b`; `make up-gpu` for NVIDIA GPU). mock-llm kept as the controlled-baseline toggle.
- **Observability resource limits raised** — Tempo was OOM-killed at 512M under trace load; the obs tier now gets 1536M. The instrument must never die mid-run.
- **Full ERP business logic** (see *ERP domain model*): all services on JPA/Postgres; JWT auth enforced at the gateway; order saga with credit + reservation compensation and a fulfilment state machine. Verified end-to-end (multi-line pricing, tier/volume discounts, credit reject → 402, suspend → 409, ship→commit, cancel→release+refund, ledger). Note the Class-A baseline is now a real multi-hop saga (p95 ≈ 175 ms vs the earlier trivial ~100 ms) — a deliberate departure from the "keep scaffolding thin" convention, chosen for realism.
- **Kubernetes deployment** across `observability` / `microservice` / `ai-services` — see [docs/k8s.md](docs/k8s.md). The whole benchmark harness runs against it unchanged. On k8s, cAdvisor comes from the kubelet and its `name` label is synthesised in Prometheus, which sidesteps the Docker Desktop `name`-label limitation noted above.

- **Kafka trace context now propagates producer → consumer** (B6 queue residence is
  derivable). `rag-worker` previously rooted a *new* trace, so the async path was split in
  two and the broker hop was invisible. It now extracts/injects W3C context explicitly in
  `ai/rag-worker/main.py`, and an async request is **one connected trace**:
  `api-gateway → llm-gateway → assist.requests publish → [kafka] → assist.requests process
  (rag-worker) → rag-service → knowledge + mock-llm → assist.responses process` — 6
  services, 21 spans, rooted at api-gateway.

  This is done by hand rather than with `opentelemetry-instrumentation-confluent-kafka`
  **on purpose**: that instrumentation attaches the producer context as a span *link* and
  starts a new trace (`_create_new_consume_span(..., links=...)`), whereas the Java agent
  makes its Kafka consumer a *child*. The asymmetry fragments the async path across two
  traces, and `trace_metrics.py` walks parent-child within one trace. It also declares
  `confluent-kafka <=2.4.0`, so with 2.5.x installed `opentelemetry-bootstrap` skipped it
  and `opentelemetry-instrument` refused to load it — silently. Don't "restore" it without
  re-checking B6.

## Engineering practice: DDD + TDD

The services are being migrated from the original single-file, anemic style to
**Domain-Driven Design** (hexagonal / ports-and-adapters) built **test-first**.
Conventions and rationale live in two project skills — `.claude/skills/ddd` and
`.claude/skills/tdd` (each grounded in canonical sources: Evans/Vernon,
Beck/GOOS, Spring + Testcontainers/pytest). Process models for the key flows are
tool-openable BPMN 2.0 under `docs/bpmn/`.

This is a **deliberate departure** from the "keep ERP scaffolding thin"
convention: the domain model is now the contribution's foundation, richly typed
(value objects, aggregates) and covered by fast unit tests, with a thin
transactional application layer and infrastructure adapters. The external HTTP
contract is unchanged, so benchmarks and request-class semantics are unaffected.

Each migrated service has the shape `domain/` (aggregates, value objects,
outbound ports — pure Java) · `application/` (use cases, framework-light,
unit-tested with in-memory fakes) · `infrastructure/` (web / JPA / client
adapters + a thin `@Transactional` facade). Run a module's fast tests with
`mvn -pl services/<svc> test`; `mvn -pl services/<svc> verify` also runs its
Testcontainers Postgres integration test (needs a Docker daemon).

**All services migrated.** Java: **386** unit + web-slice tests green across the
reactor (`mvn -o test`), plus **21** Testcontainers integration tests against real
PostgreSQL 16 (`mvn -o verify`, needs a Docker daemon).
Python: **103** pytest tests (`python -m pytest` in each service dir).

Everything at once, host-side: `make test` (Java unit + every Python suite) and
`make test-it` (the Testcontainers ITs — needs a Docker daemon). `make test` runs each
`ai/<service>` in its own directory because each is its own pytest rootdir, and keeps
going after a failing suite so one uninstalled dependency does not mask the rest. If
`pytest` lives under `python` rather than `python3` on your machine, use
`make test PY=python`.
Firmware: **83** host-side Unity tests (`pio test -e native` in `devices/firmware/shelf-node`,
no board needed), and the image links for both the ESP32-S3 and the WROOM-32.

> **Docker Engine 29+ and Testcontainers.** Engine 29 removed API versions below 1.44,
> while the docker-java client shipped with Testcontainers negotiates 1.32 — so every IT
> died with an opaque HTTP 400 from the daemon (a *complete but empty* `/info` body, not a
> version error, which makes it look like "Docker isn't running" when it is). The JPA
> service poms now pass `-Dapi.version=${docker.api.version}` (default `1.44`) to the
> failsafe fork. On an older daemon, override with `-Ddocker.api.version=1.41`.

| Service | Tests | Domain focus |
|---|---|---|
| order-service (reference) | 28 | Order aggregate; place-order saga + compensation; fulfilment state machine |
| inventory-service | 207 | StockItem no-oversell invariant; reservation lifecycle; TTL sweeper; ledger. **Phase 5:** org structure (plant/sloc/bin), stock types, MovementType catalogue, MaterialDocument aggregate (balance/direction/reason/reversal), StockSegment projection, all-or-nothing posting, Batch status machine, cold-chain cumulative exposure, FEFO allocation, ATP + reorder point, physical-inventory counts, segment-level reservation |
| customer-service | 16 | Customer + embedded CreditLine value object; tier/status credit rules |
| product-service | 27 | Product pricing (`quote`) + VolumeDiscount policy; **Phase 5:** MaterialUom conversion (alternative units, grams→each) |
| auth-service | 13 | UserAccount; PasswordHasher / TokenIssuer ports (BCrypt, HS256 JWT) |
| api-gateway | 10 | AccessPolicy + TokenVerifier port; reactive JWT filter (thin adapter) |
| llm-gateway | 17 | Assist domain; **FailureMode** policy (fail_open/closed); RagPort (circuit breaker) / AssistQueue / PendingResults |
| ai/mock-llm | 8 | deterministic extraction + calibrated lognormal latency (methodology invariants) |
| ai/knowledge-service | 11 | chunking; pluggable `Embedder`; VectorStore ranking |
| ai/rag-service | 12 | the single shared LangGraph retrieve→generate pipeline; ports stay injectable, so it tests with fakes (no knowledge-service, no LLM) |
| ai/local-llm | 7 | Class A' extraction policy (JSON-preferred, query fallback) |
| ai/rag-worker | 5 | event-driven message handling + degraded-envelope on failure |
| iot-ingest | 68 | Calibration / Divergence value objects; **ToleranceRule** (C0) vs AI advice (C1); **OutagePolicy** on the write path; ObservationWindow — the temporal context C0 structurally lacks; actuation dispatch (ADJUST→correct, FLAG_FOR_COUNT→recount), both reachable by either class |
| ai/device-sim | 33 | shelf truth vs ledger belief; pick-in-flight vs shrinkage; noise/drift model; oracle scoring (Wilson CI) + divergence integral |
| devices/edge/edge-agent | 35 | QoS-1 dedupe, replay vs genuine loss, triage deadband/heartbeat (the AI-call amplification knob); **device-sharded forwarding** off the MQTT thread — stable routing, per-device ordering, bounded shedding, trace-context hand-off |

The Python services keep FastAPI/Kafka/httpx as thin adapters over pure,
framework-free domain modules (e.g. `pipeline.py`, `embeddings.py`,
`extraction.py`) — the shared RAG pipeline lives in one module used by both the
sync service and the async worker, upholding the "sync and async share one
pipeline" invariant. Run the Python tests with `pip install pytest` then
`python -m pytest` inside any `ai/<service>` directory.

Remaining:

- Trace-context propagation through Kafka is instrumented by the OTel agents and all services show in Tempo; still spot-check producer→consumer span linkage in Tempo before trusting B6 queue-residence numbers.
- **Auth is now enforced at the gateway** (JWT). It adds a fixed validation cost to every request; toggle with `GATEWAY_AUTH_ENABLED=false` to measure clean baselines, or treat auth-on/off as an experimental factor.
- Cold-start: after a restart the Ollama model reloads into VRAM (first call ~7–30 s), which can exceed the llm-gateway `AI_TIMEOUT_MS` (10 s) and briefly degrade Class A′/B; warm it (one direct call) before a measurement run, or raise the timeout.
- Not yet run: the full experiment matrix (`docs/experiment-protocol.md`) into `benchmarks/results/`, and k8s manifests — both are host-specific measurement work, not repo scaffolding.

## License

Released under the [MIT License](LICENSE) — © 2026 Nguyễn Ngọc Đức Anh.
