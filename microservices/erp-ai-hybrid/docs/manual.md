# User manual

How to install, run, operate and measure the ERP AI-hybrid testbed.

This is the operator's document. It assumes you want to *use* the system — bring it up,
drive it, run an experiment, and recover when something breaks. It does not restate the
architecture or the metric definitions; it points at the documents that own those.

---

## 1. What this system is

A research testbed for the paper **"Design and Empirical Evaluation of an AI-Hybrid
Microservices Architecture: LLM-RAG Services as First-Class Citizens in ERP Systems."**

Three framings govern every decision in the repository. Getting them backwards will make
the results say something other than what you meant:

- **Microservices architecture is the subject.** The ERP saga, the service boundaries and
  the communication patterns are what is under study.
- **AI-hybrid is an architectural extension**, not the topic. The question is what happens
  to a microservices system when LLM-RAG services become first-class participants.
- **Observability is the measuring instrument.** OpenTelemetry → Tempo / Prometheus /
  Grafana exists to measure the system. It is never presented as a feature of it.

### What it is not

Not a product, not a reference ERP implementation, and not a benchmark of LLM answer
quality. The ERP services are deliberately shallow outside the parts being measured.

The LLM backend is itself a factor. `mock-llm` is a *controlled baseline* with a lognormal
latency model you calibrate from real measurements, so that latency is a variable you set
rather than a property of somebody's GPU; `local-llm` fronts a real self-hosted model. The
shipped default in `.env.example` is `local-llm`. Which one a given run used is something
you must record — see §6.3.

---

## 2. Which document do you want

| You want to… | Read |
|---|---|
| Install and operate the system | **this document** |
| See the repository layout and per-service detail | [`README.md`](../README.md) |
| Know exactly how a number is defined and collected | [`docs/metrics.md`](metrics.md) — the methodology spine |
| Run a paper-grade experiment | [`docs/experiment-protocol.md`](experiment-protocol.md) |
| Understand the service topology | [`docs/architecture.md`](architecture.md) |
| Understand the Phase 5 ERP domain model | [`docs/design/erp-domain.md`](design/erp-domain.md) |
| Understand the IoT / Class C tier | [`docs/iot/README.md`](iot/README.md) |
| Deploy on Kubernetes | [`docs/k8s.md`](k8s.md) |
| Present the system to an audience | [`docs/demo.md`](demo.md) |
| Use or develop the console | [`ui/README.md`](../ui/README.md) |
| Exercise the HTTP surface | [`postman/README.md`](../postman/README.md) |

---

## 3. Prerequisites

**Required.** Docker Engine with Compose v2. The stack is 25 containers; give Docker at
least 8 GB of RAM and 4 CPUs, and expect the first build to take a while because it
downloads Maven dependencies and the OpenTelemetry agents.

**Optional, on the host, depending on what you intend to do:**

| Tool | Needed for |
|---|---|
| JDK 21 + Maven 3.9 | Running the Java unit and integration tests outside Docker |
| Node 22+ | Console development (`npm run dev`); the image builds without it |
| Python 3.12 | `scripts/trace_metrics.py`, `scripts/stats_compare.py`, service tests |
| [k6](https://k6.io) | Every `make bench-*` target |
| newman (`npm i -g newman`) | `make api-test` |
| PlatformIO | Firmware tests under `devices/firmware/` |
| kubectl + kind | The Kubernetes deployment path |

---

## 4. First run

```bash
cp .env.example .env
make build          # first build needs network; downloads Maven deps + OTel agents
make up
make seed
```

Then work through these checkpoints in order. If one fails, go to §10 rather than
continuing — each later checkpoint assumes the earlier ones passed.

**1. Everything is running.**

```bash
docker compose ps --format '{{.Service}}\t{{.State}}' | sort
```

You want 25 services in `running`. A service in `exited` or restarting is a real problem;
a service that says `running` is *not* by itself proof it is serving (see §10.2).

**2. The gateway answers.**

```bash
curl -s localhost:8080/actuator/health
# {"status":"UP"}
```

**3. You can authenticate.** The gateway enforces JWT by default. The seed account comes
from `AUTH_SEED_USER` / `AUTH_SEED_PASSWORD` in `.env`.

```bash
TOKEN=$(curl -s -X POST localhost:8080/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"erp-admin","password":"erp-admin-pw"}' | python -c 'import sys,json;print(json.load(sys.stdin)["token"])')
echo "${TOKEN:0:20}…"
```

**4. Seed data landed.**

```bash
curl -s localhost:8080/api/stock -H "Authorization: Bearer $TOKEN"
```

You want a non-empty array of stock lines. An empty array means `make seed` did not reach
this stack — see §10.1.

**5. The console loads.** Open <http://localhost:3001> and sign in with the same
credentials. You should land on Overview with *Gateway: Up* and non-zero counts.

**6. Traces are being recorded.** Open Grafana at <http://localhost:3000>, or query Tempo
directly. If traces are missing, the measuring instrument is broken even though the system
works — do not collect results until this passes.

### Optional: a real LLM instead of the mock

The default `LLM_URL` points at `local-llm`, which fronts the in-network Ollama service.
Pull a model before first use:

```bash
make ollama-pull MODEL=llama3.2:1b
make ollama-list
```

To use the controlled mock baseline instead, set `LLM_URL=http://mock-llm:8003` **in
`.env`** and recreate rag-service. Do not pass it inline — see §6.3.

---

## 5. Using the console

<http://localhost:3001>. React + TypeScript, served by its own nginx which proxies `/api`
to the gateway. The console is a client with no privileges of its own: it holds a JWT in
`sessionStorage` and can see exactly what any other API caller can see.

| Pane | What it is for | Notes |
|---|---|---|
| **Overview** | Reachability, stock and order counts, the request-class table | The class table is the methodology spine rendered in the UI — treat it as the definition of what may be compared with what |
| **Stock** | On-hand vs reserved vs available | On-hand is what is physically there; available is what may still be promised. A hold moves the second without moving the first |
| **Orders** | The Class A saga | Advance and cancel are disabled on terminal orders (`DELIVERED`, `CANCELLED`). Cancelling releases the stock hold and refunds the credit line |
| **Material ledger** | Position, segments, and posting a goods movement | **Requires `ERP_DEPTH=full`.** Under `thin` it honestly reports that the segment model is disabled rather than showing zeroes |
| **Cold chain** | Batches, assess, release | Exposure is *cumulative over a rolling window*, not an instantaneous threshold. Assessing the same batch repeatedly keeps spending its budget |
| **Assist** | Class B and Class A′, one toggle apart | Both go through llm-gateway, the single AI choke point |

The console reports designed outcomes as designed outcomes: a degraded answer under
`fail_open` is tagged *Degraded* rather than passed off as a normal answer, and a `503`
under `fail_closed` is reported as the gateway refusing to invent an answer.

---

## 6. Before you measure: four things that invalidate a run

This section exists because each of these has already gone wrong at least once.

### 6.1 Only compare what is paired

| Class | What it is | Entry point |
|---|---|---|
| **A** | Baseline ERP flow, no AI on the path | `POST /api/orders` |
| **A′** | The same information goal as an order read, reached through the AI path | `POST /api/orders/nl-lookup` |
| **B** | Net-new capability with no non-AI equivalent | `POST /api/v1/assist` |
| **C0** | Telemetry divergence resolved by a deterministic rule | iot-ingest → ERP write |
| **C1** | The same divergence resolved by a RAG decision | iot-ingest → llm-gateway |

**A′ pairs with A. C1 pairs with C0.** B has no pair by construction — it is measured on
its own terms. Comparing B against A produces a number that looks like an AI tax and is
actually the cost of a capability that did not previously exist.

### 6.2 The two telemetry planes never merge

Product telemetry (sensor readings from the IoT tier, flowing into the ERP as stock
decisions) and instrument telemetry (OpenTelemetry spans and metrics measuring the system)
are separate planes. They are never joined, aggregated together, or presented as one
dataset. Class C runs on a disjoint `SKU-9xx` partition so that instrumented shelves
cannot perturb the Class A workload.

### 6.3 Set factors in `.env`, never inline

Compose reconciles a service's whole `depends_on` chain. A later unqualified
`docker compose up -d <anything>` will silently re-materialise services from whatever
`.env` says — so a stack you launched with `ERP_DEPTH=full docker compose up -d` can come
back at `thin`, and a stack you launched against `mock-llm` can come back pointing at a
real model. Both are experimental factors. **A factor that changes without being recorded
is a lost run.**

Set them in `.env`, then recreate the affected services.

### 6.4 Follow the statistical protocol

≥10 repetitions, 60 s warm-up discarded, randomised run order, Mann-Whitney U with
Cliff's delta. Never report a point comparison. The full procedure — including the
configuration matrix and the validity threats to address — is in
[`docs/experiment-protocol.md`](experiment-protocol.md); the metric definitions are in
[`docs/metrics.md`](metrics.md). **Any new measurement gets a row in `metrics.md` before
it gets code.**

---

## 7. Everyday operation

| Task | Command |
|---|---|
| Start | `make up` (or `make up-gpu` for Ollama on an NVIDIA GPU) |
| Stop, keep data | `make down` |
| Stop and wipe volumes | `make down-volumes` |
| Reseed | `make seed` |
| Follow logs | `make logs` |
| Logs for one service | `docker compose logs -f --tail=100 <service>` |
| Rebuild one service | `docker compose build <service> && docker compose up -d <service>` |

**Changing an experimental factor:**

```bash
$EDITOR .env                                  # change the factor
docker compose up -d <affected services>      # recreate them
docker compose exec <service> env | grep <FACTOR>   # confirm it actually took
```

The confirmation step is not optional. A container that was not recreated still carries
the old value, and nothing warns you.

**Resetting between repetitions.** For the IoT tier, `make iot-reset` clears oracle
scoring without restarting containers. For a clean database, `make down-volumes && make up
&& make seed`.

---

## 8. Running an experiment

The per-run procedure, repetition counts and configuration matrix live in
[`docs/experiment-protocol.md`](experiment-protocol.md). Operationally:

| Target | Benchmark | RQ | Pairing |
|---|---|---|---|
| `make bench-b1` | End-to-end latency by request class | RQ1 / RQ3 | A vs A′; B separately |
| `make bench-b2` | Dependency complexity from traces | RQ1 | Run after b1 has produced traffic |
| `make bench-b4-baseline` / `bench-b4-ai` | Scalability, 100/500/1000 VUs | RQ2 | Run both |
| `make bench-b5` | Resilience — kill the AI layer under load | RQ4 | **Repeat under `fail_open` and `fail_closed`; the contrast is the finding** |
| `make bench-b6-sync` / `bench-b6-async` | Sync vs event-driven AI | RQ3 / RQ4 | The headline experiment — run both |
| `make bench-b7-c0` / `bench-b7-c1` | Actuation path, rule vs AI decision | RQ1 / RQ4 | **Run both**; repeat per failure mode |
| `make bench-b8` | Ambient telemetry load over the B1 workload | RQ2 / RQ4 | Closes the "your mesh was idle" validity threat |

B5 and B7 are **paired designs**. A single run of either tells you almost nothing; the
comparison between the two levels is the result.

Results land in `benchmarks/results/`. Compare two result sets with:

```bash
python3 scripts/stats_compare.py baseline.csv treatment.csv --column latency_ms
```

**Before any run intended for the paper:** confirm traces are arriving, confirm per-container
resource limits are in force (they are pinned in `docker-compose.yml` so host contention
cannot explain the numbers), and record the value of every factor in §11.2 alongside the
results.

**Do not run `make api-test` during a benchmark.** It writes to the database.

---

## 9. Verifying the build

| Layer | Command | Notes |
|---|---|---|
| Java unit tests | `mvn -pl services/<name> test` | Fast; no containers |
| Java integration tests | `mvn -pl services/<name> verify` | Testcontainers; needs Docker running |
| All Java modules | `mvn test` | From the repository root |
| HTTP surface | `ERP_DEPTH=full make api-test` | 49 requests, 80 assertions, grouped by request class. Needs the stack up and seeded |
| Python services | `python -m pytest ai/<service>/tests` | Per service under `ai/` |
| Edge agent | `python -m pytest devices/edge/edge-agent/tests` | |
| Firmware | `pio test -e native` in `devices/firmware/shelf-node` | Host-native Unity suites |
| Console types | `cd ui && npm run typecheck` | `strict` + `noUncheckedIndexedAccess` |

The API suite is organised by request class so that a failure names the class rather than
a controller. It is also the fastest way to tell whether a running stack is healthy end to
end — it exercises auth, the saga, both AI classes, the async path, the material ledger,
cold chain and the IoT ingest path in one pass.

---

## 10. Troubleshooting

Symptom first, because that is what you have.

### 10.1 Everything returns stale data, or a seed appears to do nothing

**Symptom.** Endpoints answer, but with data from a system you do not recognise; newly
added routes return 404; `make seed` reports success but the console shows nothing.

**Cause.** Something else is holding the port. The usual culprit is a `kubectl
port-forward` left running from the Kubernetes path, which maps the *cluster* onto the
same localhost ports compose uses — so every `curl`, and the seed script, silently hits
the old deployment.

**Fix.** Find out who owns the port before blaming the code:

```bash
# Windows (PowerShell)
Get-NetTCPConnection -LocalPort 8080 -State Listen |
  ForEach-Object { Get-Process -Id $_.OwningProcess | Select-Object Id, ProcessName }
Get-Process kubectl -ErrorAction SilentlyContinue | Stop-Process -Force

# Linux / macOS
sudo lsof -i :8080
```

You want the owner to be Docker. Note that `pkill` from Git Bash on Windows will not kill
native Windows processes.

### 10.2 A container says "running" but the port refuses connections

**Symptom.** `docker compose ps` shows `running`; `curl` gets connection refused; logs end
mid-sentence or show `OutOfMemoryError`.

**Cause.** The JVM ran out of heap and the error killed a thread the service needed —
classically Tomcat's acceptor thread — while the process itself stayed alive. The
container keeps reporting healthy because the process has not exited.

**Fix.** Java services run with `-XX:MaxRAMPercentage=60.0 -XX:+ExitOnOutOfMemoryError`
(see the `x-java-env` anchor in `docker-compose.yml`) precisely so this now terminates
loudly instead of half-dying. If you hit it again, check the actual heap ceiling rather
than the container limit:

```bash
docker compose exec <service> sh -c 'java -XX:+PrintFlagsFinal -version | grep MaxHeapSize'
docker stats --no-stream
```

The JVM default is 25 % of the container limit, which on a 768 M limit is a 192 M heap —
far too little for Spring Boot plus the OpenTelemetry agent plus Kafka clients.

### 10.3 The console shows 502 after you restart a service

**Symptom.** The console worked, you recreated a backend service, now every call is 502.

**Cause.** nginx resolves a literal upstream hostname once, at config load, and caches the
address for the life of the worker. A recreated container gets a new IP and the proxy keeps
dialling the old one.

**Fix.** Already fixed in `ui/nginx.conf`, which resolves per request through Docker's
embedded DNS. Confirm the console is not simply a stale image:

```bash
docker compose logs ui --tail 20      # shows the upstream IP it dialled
docker inspect erp-ai-hybrid-api-gateway-1 --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}'
```

If those disagree, rebuild the ui image.

### 10.4 A service changed configuration and nobody touched it

**Symptom.** The ledger pane says the segment model is disabled on a stack you started at
full depth; or the AI answers change character mid-session.

**Cause.** §6.3. An unqualified `docker compose up -d <anything>` reconciled the whole
`depends_on` chain and rebuilt services from `.env`.

**Fix.** Put the factor in `.env`, recreate, and verify with `docker compose exec <service>
env | grep <FACTOR>`.

### 10.5 Testcontainers: "Could not find a valid Docker environment"

**Symptom.** Integration tests fail at startup even though Docker is clearly running.

**Cause.** Usually not what it says. A modern Docker Engine enforces a minimum API version;
an older docker-java client negotiates a version below that floor and gets a rejection with
an empty body, which surfaces as "no Docker environment". Confirm by pinning the version by
hand — a low value fails and a supported one works:

```bash
DOCKER_API_VERSION=1.44 docker info    # works
DOCKER_API_VERSION=1.32 docker info    # fails -> you have found the floor
```

**Fix.** Align the Testcontainers / docker-java versions in the module poms. If the forked
test JVM is killed instead, raise `forkedProcessExitTimeoutInSeconds` in the Surefire
configuration.

### 10.6 Kafka "connection refused" in rag-worker or iot-ingest at startup

**Symptom.** A burst of `Connect to kafka:9092 failed` and `UNKNOWN_TOPIC_OR_PARTITION` in
the first seconds after `make up`.

**Cause.** Startup race — the consumers come up before the broker is accepting connections
and before topics exist.

**Fix.** None needed; it self-heals. It is only a problem if it is still happening a minute
later, or if the async path never completes (§10.7).

### 10.7 The async assist path never completes

**Symptom.** `POST /api/v1/assist/async` returns a request id, but polling stays `PENDING`.

**Causes, in order of likelihood.** (1) You are polling faster than the answer can arrive —
a real LLM takes far longer than the mock, and a fixed poll budget that suited `mock-llm`
will time out against Ollama. (2) rag-worker is not consuming — check its logs. (3) The AI
layer is genuinely down.

**Fix.** Check which backend you are on (`docker compose exec rag-service env | grep
LLM_URL`) and widen the budget, or switch to the mock for latency-sensitive tests. Note
that a *completed* async response carries no `status` field at all — the result is the
assist payload itself, so completion is the absence of `PENDING`, not a status transition.

### 10.8 Assist answers are tagged Degraded

**Symptom.** The console shows *Degraded — …* instead of an answer.

**Cause.** This is a designed outcome, not a bug: under `AI_FAILURE_MODE=fail_open` the
gateway returns a degraded answer rather than failing when the AI layer is unreachable. It
becomes a bug only if you did not expect the AI layer to be down.

**Fix.** Check the AI layer is up and that whichever service `LLM_URL` names is actually
running. Under `fail_closed` the same condition produces a `503` instead — also by design.

### 10.9 The ledger or cold-chain pane reports nothing

**"The segment model is disabled"** — you are running `ERP_DEPTH=thin`. This is the honest
answer, not an error; zeroes would say "no stock" when the truth is "not enabled". Set
`ERP_DEPTH=full` in `.env` and recreate inventory-service.

**"Absent in the deployed build"** — the running image predates Phase 5. Rebuild.

### 10.10 Cold-chain assessments behave differently on a second run

**Symptom.** A batch that assessed cleanly the first time is over budget on a later run.

**Cause.** Correct behaviour. Exposure is cumulative over a rolling window; readings
recorded against the same batch keep spending its budget. Any test that assumes a fresh
budget must create a fresh batch.

### 10.11 An order will not advance

**Symptom.** Advance or cancel returns 4xx, or the buttons are disabled.

**Cause.** The order is terminal (`DELIVERED` / `CANCELLED`), or the transition is illegal
from the current state. The aggregate refuses illegal transitions by design; the console
reports the refusal rather than crashing.

### 10.12 A reversal is refused with 409

**Symptom.** Reversing a material document returns Conflict.

**Cause.** Usually correct. A reversal that would drive a segment negative — because a
count or an issue has since consumed the stock the document brought in — is refused. So is
reversing a document that has already been reversed.

---

## 11. Reference

### 11.1 Ports

**Application services**

| Port | Service | |
|---|---|---|
| 3001 | Operations console | the only one a human normally opens |
| 8080 | api-gateway | ingress; JWT gate; root of every trace |
| 8081 | auth-service | |
| 8082 | customer-service | |
| 8083 | product-service | |
| 8084 | inventory-service | stock, material ledger, batches |
| 8085 | order-service | the Class A saga |
| 8086 | llm-gateway | **the single AI choke point** |
| 8087 | iot-ingest | Class C actuation path |
| 8001 | knowledge-service | chunking + embeddings |
| 8002 | rag-service | retrieve + generate |
| 8003 | mock-llm | controlled latency baseline |
| 8004 | local-llm | adapter to a real self-hosted model |
| 8005 | device-sim | IoT harness + ground-truth oracle |
| 8006 | edge-agent | the Raspberry Pi tier |

**Infrastructure and instrument**

| Port | Service |
|---|---|
| 3000 | Grafana |
| 9090 | Prometheus |
| 3200 | Tempo |
| 8088 | cAdvisor |
| 4317 / 4318 | OTel collector (gRPC / HTTP) |
| 8889 | Collector Prometheus scrape endpoint |
| 5432 | Postgres |
| 9092 | Kafka |
| 1883 | Mosquitto (MQTT) |
| 11434 | Ollama |

### 11.2 Experimental factors

Every one of these belongs in `.env` and in your run manifest. Full commentary is in
`.env.example`.

| Factor | Values | What it changes |
|---|---|---|
| `ERP_DEPTH` | `thin` \| `full` | Whether stock is one row per SKU or resolved to plant → location → bin → batch → condition, with every change carried by a reversible material document |
| `LLM_URL` | `mock-llm` \| `local-llm` | Controlled latency model vs a real self-hosted model |
| `AI_FAILURE_MODE` | `fail_open` \| `fail_closed` \| `shed` | What happens when the AI layer is unreachable — the B5 contrast |
| `IOT_REQUEST_CLASS` | `C0` \| `C1` | Rule vs RAG decision on the actuation path — the B7 contrast |
| `IOT_ACTUATION_MODE` | `upsert` \| `document` | Whether a Class-C decision overwrites stock or posts an auditable document. `document` needs `ERP_DEPTH=full` and a B7 re-baseline |
| `COLD_CHAIN_REQUEST_CLASS` | `C0` \| `C1` | The cold-chain pairing |
| `IOT_RATE` | envelopes/s | Ambient telemetry load — the B8 factor. `0` silences the IoT tier and reproduces the pre-IoT baseline |
| `GATEWAY_AUTH_ENABLED` | `true` \| `false` | Whether JWT validation is on the critical path |
| `MOCK_LLM_P50_MS`, `MOCK_LLM_SIGMA` | — | The mock's lognormal latency model. Calibrate from real measurements |
| `RAG_TOP_K` | integer | Retrieval breadth |

### 11.3 Repository map

```
services/      Spring Boot 3.3 / Java 21 — ERP core, gateway, llm-gateway, iot-ingest
ai/            Python 3.12 / FastAPI — rag, knowledge, mock-llm, local-llm, rag-worker, device-sim
devices/       Firmware (ESP32, PlatformIO) and the Raspberry Pi edge-agent
ui/            Operations console (React + TypeScript, nginx-served)
postman/       API suite, organised by request class
benchmarks/    k6 scripts, chaos scripts, IoT benchmarks, results/
observability/ Collector, Tempo, Prometheus, Grafana provisioning
scripts/       seed, trace-derived metrics, statistics, k8s helpers
data/knowledge/ Seed RAG corpus
docs/          This manual, metrics, architecture, protocol, design notes, BPMN
```

### 11.4 Getting help from the system itself

When something is wrong, these four commands answer most questions faster than reading
logs:

```bash
docker compose ps                                    # what is actually running
docker compose logs --tail 50 <service>              # why it is not
docker compose exec <service> env | grep -i <FACTOR> # what it thinks its configuration is
ERP_DEPTH=full make api-test                         # whether the whole surface still works
```
