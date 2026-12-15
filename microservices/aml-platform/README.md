# AML Platform — a domain-rich testbed for observability research

[![ci](https://github.com/ducanhptitb19cn028/aml-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/ducanhptitb19cn028/aml-platform/actions/workflows/ci.yml)
[![Java 21](https://img.shields.io/badge/Java-21-orange)](https://openjdk.org/projects/jdk/21/)
[![Spring Boot 3.3](https://img.shields.io/badge/Spring%20Boot-3.3-brightgreen)](https://spring.io/projects/spring-boot)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

An anti-money-laundering (AML) microservice platform, an AIOps pipeline that
observes it, and an evaluation harness that injects faults into the whole thing
and measures what the pipeline detects.

Three parts, one repository:

| Part | What it is | Where |
|---|---|---|
| **The application** | Three AML bounded contexts — transaction monitoring, case management, customer/KYC — in strict hexagonal Java, with a transactional outbox, consumer-side idempotency, and Pact contracts on both the async and the sync hop. | `services/` |
| **The AIOps pipeline** | Seven Spring Boot services and two Python services that collect telemetry from the application, score it, decide, act, narrate and learn, plus a React dashboard. | `aiops/`, `ml/`, `dashboard/` |
| **The evaluation harness** | Fault injection with observed ground truth, telemetry collection, scoring with bootstrap intervals, and a figure/values generator that fails closed when data is missing. | `eval/` |

The application is not a demo of the pipeline and the pipeline is not a feature
of the application. They are the system under test and the instrument, and the
harness is what puts a number on the instrument.

---

## Reading order for a reviewer

1. **This file** — what exists, what runs, what was measured.
2. [`docs/BUSINESS_LOGIC.md`](docs/BUSINESS_LOGIC.md) — the domain: aggregates,
   ubiquitous language, every business rule, the obligation ledger.
3. [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — how the code is laid out and
   which boundaries are enforced by tests rather than by convention.
4. [`eval/README.md`](eval/README.md) — what the harness measures and the four
   properties that keep a reported number attached to a run.
5. [`eval/RUNBOOK.md`](eval/RUNBOOK.md) — cold machine to scored campaign, with
   measured timings.
6. [`fullDemo.md`](fullDemo.md) — the full deployment walkthrough end to end,
   including the traps that have actually cost hours.

The manuscript and its bibliography are not in this repository; they travel with
the drafts. Everything needed to reproduce a number in them is here.

---

## The system

```
┌───────────────────────── namespace: aml ──────────────────────────────────┐
│ customer-kyc :8082 ◄─► transaction-monitoring :8081 ◄─► case-management :8080 │
│    HPA 3-20             HPA 2-15                        HPA 2-10           │
│                                                                            │
│  sync HTTP (Pact-locked)   ·   async AlertRaised over Kafka (Pact-locked)  │
└─────────────────────────────────┬──────────────────────────────────────────┘
                                  │  metrics · logs · traces
                                  ▼
┌───────────────────────── namespace: aiops ────────────────────────────────┐
│ telemetry-collector :9001 → stream-processor :9002 → ml-engine :8000       │
│                                                            ↓               │
│ feedback-service :9006 ← remediation-engine :9004 ← decision-engine :9003  │
│                                    ↑                                       │
│                       alerting-service :9005  (SSE /api/v1/stream)         │
│                       llm-engine :8001 → ollama :11434 (Qwen2.5)           │
│                       agent-service :9007  ·  React dashboard :80          │
└─────────────────────────────────┬──────────────────────────────────────────┘
                                  ▼
┌────────────── namespace: data ───────────────┐ ┌─── namespace: monitoring ───┐
│ postgres-kyc · postgres-monitoring ·         │ │ Prometheus · Grafana ·      │
│ postgres-cases · kafka (KRaft, 1 broker)     │ │ Tempo · Loki                │
└──────────────────────────────────────────────┘ └─────────────────────────────┘
```

Thirteen images, four namespaces, one node. The cluster is Docker Desktop
Kubernetes on a single workstation — see [Scope and limits](#scope-and-limits).

### AML services

| Service | Aggregate(s) | Role |
|---|---|---|
| `transaction-monitoring` | `Transaction`, `Alert`, `AlertObligation` | Rule engine (4 rules, specification pattern). Producer of `AlertRaised`. Owner of the obligation ledger. |
| `case-management` | `Case` | Lifecycle state machine and investigator workflow. Consumer of `AlertRaised`, producer of `CaseOpened`. |
| `customer-kyc` | `Customer` | Master data: identity, verification state, risk profile. Synchronous provider to both of the above. |

Watchlist screening, payment initiation and regulatory reporting are named in the
domain model and are **not implemented**. Nothing in the evaluation depends on
them.

### AIOps pipeline

| Stage | Service | Output topic |
|---|---|---|
| Collect | `telemetry-collector` | `aiops.telemetry.*` |
| Normalise | `stream-processor` (Kafka Streams) | `aiops.features` |
| Score | `ml-engine` (Python, IsolationForest) | `aiops.incidents` |
| Decide | `decision-engine` | `aiops.decisions` |
| Act | `remediation-engine` (Kubernetes API) | `aiops.actions` |
| Learn | `feedback-service` | `aiops.outcomes` |
| Explain | `llm-engine` (Qwen2.5 via Ollama, LoRA adapter) | `aml.llm.analysis` |
| Surface | `alerting-service` (SSE), `agent-service`, React dashboard | — |

---

## Two design decisions that exist because of the research question

### Domain events are emitted once and consumed twice

`KafkaDomainEventPublisher` writes the same state change as a Kafka message and
as an OpenTelemetry span event, in one place:

```java
current.event(event.eventType());        // span event  → trace
current.tag("domain.event.id", ...);     // span attribute
kafka.send(topic, key, event);           // business event → consumer
```

The audit trail a compliance officer reads and the feature a detector consumes
come from the same line. Trace context propagates through Kafka, so the async hop
stays causally linkable.

### The obligation ledger measures work that stops happening

Raising an alert starts a regulatory duty; it does not end one. The alert must
produce an open case within a compliance window. When the outbox dispatcher
stalls, or the broker drops a partition, or the consumer commits its offset and
then crashes:

- `/transactions/evaluate` keeps returning 200 in single-digit milliseconds,
- p99 latency stays flat,
- the error rate stays zero,
- and no case is ever opened.

Every latency- and error-based indicator reads green through that. The ledger
(`alert_obligations`, written in the same transaction as the alert and its outbox
row) makes it visible: an obligation past its deadline and undischarged is a
breach, counted by a scheduled sweep rather than by anything on the request path
— because the defining symptom is that the request path is never entered again.
A design that instruments only request handlers is structurally incapable of
seeing this class of failure.

Emitted as `aml_obligations_{opened,discharged,discharged_late,deadline_missed}_total`,
the `aml_obligations_{outstanding,overdue}` gauges, and the
`aml_obligation_discharge_seconds` distribution. Two constraints hold whatever
the window is set to: sweep interval below the obligation window, and sweep
interval below the Prometheus scrape interval — otherwise the gauge measures the
sweep rather than the system. Both intervals are reported alongside any result
that uses them.

---

## Quickstart

### Tests, no infrastructure

```bash
./mvnw verify
```

Unit, property (jqwik) and ArchUnit tests run in seconds against plain Java
objects — no Spring context, no database. That speed is what strict hexagonal
layering buys.

### Contract pipeline

```bash
make contract
```

Generates the Pact files from each consumer's expectations, then verifies both
providers against them: `AlertRaised` over Kafka, and `GET /api/v1/customers/{id}`
over HTTP with two consumers declaring different field subsets.

### Local, with Docker Compose

```bash
make infra-up          # 3x Postgres, Kafka, Prometheus, Tempo, Loki
make build

cd services/transaction-monitoring && ../../mvnw spring-boot:run   # :8081
cd services/case-management        && ../../mvnw spring-boot:run   # :8080
cd services/customer-kyc           && ../../mvnw spring-boot:run   # :8082
```

Exercise the end-to-end flow:

```bash
curl -X POST http://localhost:8081/api/v1/transactions/evaluate \
  -H 'Content-Type: application/json' \
  -d '{"customerId":"cust-1","amount":"15000","currency":"GBP",
       "originCountry":"GB","destinationCountry":"IR","channel":"SWIFT"}'
```

Monitoring evaluates the rules, raises an `Alert`, opens an obligation and writes
an outbox row in one transaction. The dispatcher forwards to Kafka. Case
Management opens a `Case` and publishes `CaseOpened`, which discharges the
obligation. Grafana → Explore → Tempo follows the trace across all of it.

### On Kubernetes

```bash
make cluster-up        # local registry + observability stack
make image-aml image-aiops image-dashboard
make push-aml push-aiops push-dashboard
make k8s-full          # data + topics + monitoring + aml + aiops + dashboard
make k8s-status
```

`make help` lists every target. [`fullDemo.md`](fullDemo.md) is the narrated
version with verification at each step; [`Dockerbuild.md`](Dockerbuild.md) is the
image and registry reference; [`DEMO_K8S.md`](DEMO_K8S.md) is the shorter cluster
path.

---

## Evaluation

`eval/` injects faults, observes when each one actually became live, collects
Prometheus / Loki / Tempo / alerting-service, scores with bootstrap confidence
intervals, and writes the figure and the LaTeX values file. Four properties are
structural rather than procedural:

1. **Nothing is drawn without data.** `plot_fig5.py` reads `results/scored/` and
   exits non-zero if it is empty. No default, no fallback, no demo mode.
2. **Ground truth is observed, not assumed.** `inject.py` reads T0 back from the
   Kubernetes API — the Chaos Mesh `AllInjected` condition, or a Deployment
   status condition. A trial whose injection cannot be confirmed is `unverified`
   and the scorer drops it.
3. **Missing stays missing.** An unavailable signal is `None` end to end.
   `collect.py` records why, `score.py` excludes it and counts the exclusion,
   `plot_fig5.py` draws an explicit "no data" slot. Nothing is zero-filled.
4. **Everything is attributable.** Every artifact carries a `_provenance` block:
   commit SHA, dirty flag, cluster topology, config hash, library versions.
   `score.py` refuses to read a file without one.

### Fault classes

Two are Chaos Mesh custom resources; two are Kubernetes API operations that Chaos
Mesh does not model. They are not interchangeable and should not be described as
one mechanism.

| Class | Target | Mechanism |
|---|---|---|
| `latency-anomaly` | transaction-monitoring | Chaos Mesh `NetworkChaos` — egress delay toward the broker, not the consumer loop |
| `resource-anomaly` | case-management | Chaos Mesh `StressChaos` (CPU) |
| `functional-anomaly` | transaction-monitoring | `kubectl patch` on the rules ConfigMap |
| `causal-cascade` | customer-kyc | `kubectl scale --replicas=0` |

### The current scored run

Run `20260909T185752Z-103d54`, commit `c19b177`. **9 trials of 9 scored, 0
excluded** — three each of causal cascade, latency anomaly and resource anomaly.
Bootstrap intervals, 10,000 resamples, 95%.

| | metrics only | metrics + logs | all three |
|---|---|---|---|
| Precision | 0.56 [0.50–0.61] | 0.50 [0.50–0.50] | 0.53 [0.50–0.58] |
| Recall | 0.19 [0.14–0.24] | 0.14 [0.14–0.14] | 0.17 [0.14–0.21] |
| F1 | 0.28 [0.22–0.34] | 0.22 [0.22–0.22] | 0.25 [0.22–0.31] |
| Detection latency (s) | 237.7 [158.1–317.1] | 237.7 | 237.7 |

Root-cause localisation, top-1 over the three services under test: threshold
0.44 [0.11–0.78], trace 0.33 [0.11–0.67], platform 0.33 [0.00–0.67]. Top-3 is
1.00 for every method **by construction** — with three services under test, any
method that ranks all of them scores 1.00, so top-1 is the only discriminating
column. Ranking over all nine monitored services instead gives top-1 0.33 and
top-3 0.89, with case-management displacing the true cause in 5 trials.

Trace sampling (five rates × 2 repeats, randomised visit order): p99 rises from
25 ms at 0% to 30 ms at 100% — +5 ms, +19% — while throughput is unchanged at
~75 req/s. The relationship is not well described by a line over the five rates
(R² = 0.233). Every rate stays inside the 500 ms objective.

**Read these as they are.** The three signal modalities do not separate: their
intervals overlap, and adding logs and traces moves F1 by −3 percentage points
rather than upward. Three trials per class is below the 20 at which a bootstrap
interval starts carrying information about a population; `eval/config.yaml` sets
20 and this campaign ran 3. The `functional-anomaly` class is not in the scored
run. These are limits of the campaign, and they are reported rather than
smoothed.

### Running it

```powershell
.\eval\scripts\preflight-capacity.ps1        # can this machine host a campaign
.\eval\chaos\install-chaos-mesh.ps1 -Verify
.\eval\scripts\port-forward.ps1              # leave running
python eval\runner\run_experiment.py --dry-run
python eval\runner\run_experiment.py         # detection and localisation trials
python eval\runner\run_rq3.py                # sampling sweep
python eval\runner\score.py --run latest
python eval\runner\plot_fig5.py --run latest
```

`plot_fig5.py` prints every quantity a run did not produce and names the stage
that would fill it. Verify the scorer before trusting it:

```powershell
python eval\tests\test_scoring.py
```

That fixture scores a synthetic case whose answer is known in advance, including
that a trial the platform missed is counted as a miss rather than dropped from
the denominator.

---

## Repository layout

```
aml-platform/
├── pom.xml                       parent POM (multi-module)
├── Makefile                      every command; `make help`
│
├── services/                     AML bounded contexts
│   ├── transaction-monitoring/   rules, alerts, obligation ledger
│   ├── case-management/          case lifecycle
│   └── customer-kyc/             master data, sync provider
│       └── src/main/java/.../
│           ├── domain/           pure Java — no Spring, no JPA
│           ├── application/      use cases, ports, observability hooks
│           └── infrastructure/   REST, JPA, Kafka, scheduling adapters
│
├── aiops/                        collector · stream · decision · remediation
│                                 alerting · feedback · agent
├── ml/                           ml-engine (detection) · llm-engine (narration)
├── dashboard/                    React + SSE
│
├── infrastructure/
│   ├── docker-compose.yml        local: 3x Postgres, Kafka, Prom, Tempo, Loki
│   ├── k8s/                      namespace manifests, RBAC, Helm values
│   ├── helm/                     one chart per AML service
│   └── observability/            Prometheus, Tempo, Loki configs
│
├── eval/                         the evaluation harness — see eval/README.md
│   ├── chaos/                    Chaos Mesh install + rendered templates
│   ├── runner/                   inject · collect · score · plot
│   ├── scripts/                  capacity, port-forwards, campaign driver
│   └── results/                  raw/ scored/ figures/ — machine-written
│
├── k6/                           load profiles
├── fix/                          13 incident write-ups from bringing this up
└── .github/workflows/ci.yml      build · contract · integration · docker
```

---

## What each test layer proves

| Layer | Tool | Speed | Proves |
|---|---|---|---|
| Unit | JUnit + AssertJ | ms | Aggregate behaviour and invariants |
| Property | jqwik | ms | Invariants under random input |
| Architecture | ArchUnit | ms | Hexagonal boundaries hold; no Spring in the domain |
| Mutation | Pitest | s | Tests catch real bugs (≥85% on `domain.*`) |
| Integration | Testcontainers | s | JPA and Kafka actually work |
| Contract | Pact | s | Both cross-service interfaces are stable |
| Harness | `eval/tests/test_scoring.py` | s | The scorer reproduces a known answer |

`make verify` runs the quality gate. The Pact layer is what makes the services
safe to evolve independently: if a change in Monitoring would break the event
shape Case Management expects, the producer's CI fails before integration.

---

## Scope and limits

Stated here rather than buried, because they bound what any measurement from this
repository can support.

- **One node.** The testbed is single-node Docker Desktop Kubernetes. It cannot
  support a claim about multi-node scheduling, cross-zone latency or
  geographically distributed behaviour, and no collector changes that.
- **One broker.** Kafka is a single-broker `apache/kafka:3.9.0` StatefulSet in
  KRaft mode with replication factor 1. Any redundancy claim would describe a
  topology that is not here.
- **Concurrency, not rate.** The workload is 50 k6 virtual users. The achieved
  request rate — ~75/s in the current run — is an outcome of the run, not a
  setting.
- **Three fault classes scored, three trials each.** Below roughly 20 trials the
  bootstrap interval stops carrying information about a population. Every number
  above is reported with its n.
- **The remediation stage is scaled to zero during a campaign,** because it
  otherwise acts on the platform mid-run. Detection-to-action latency is
  therefore not measured in the current run and is stated as unmeasured rather
  than estimated.
- **Egress is a negative claim.** Absence of policy rejections is not evidence of
  absence of egress, so the check counts connections to addresses outside the
  cluster's own pod, service and node ranges directly.
- **Three of six AML contexts exist.** The other three are named in the domain
  model and nothing depends on them.

---

## Why a purpose-built platform

Observability research usually runs on toy benchmarks (DeathStarBench,
TrainTicket) or on anonymised production traces. The first has little semantic
content and is easy to overfit a detector to; the second has no ground truth and
no way to inject a controlled fault.

This is a third option: a domain-rich platform under full control, where

- aggregate state machines give deterministic ground truth for normal behaviour,
- domain events reach a trace and a consumer through one mechanism,
- faults are injected with an observed timestamp and a known target,
- cross-service causal flows give a detector real propagation paths, and
- the compliance domain supplies an obligation whose breach no latency or error
  signal can see.

---

## License

MIT — see [LICENSE](LICENSE).
