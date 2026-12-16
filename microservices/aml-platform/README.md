# AML Platform

[![Java 21](https://img.shields.io/badge/Java-21-orange)](https://openjdk.org/projects/jdk/21/)
[![Spring Boot 3.3](https://img.shields.io/badge/Spring%20Boot-3.3-brightgreen)](https://spring.io/projects/spring-boot)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

One of the three applications of the [KairosBench](../../README.md) suite. It
represents the **regulatory** time-sensitivity context and AI workload class
**A4** (AI in the control loop).

**Contents:** [1. Brief description](#1-brief-description) ·
[2. System architecture](#2-system-architecture) ·
[3. Services](#3-services) ·
[4. Deployment](#4-deployment) ·
[5. Using it with KairosBench](#5-using-it-with-kairosbench) ·
[6. Further documentation](#6-further-documentation)

---

## 1. Brief description

The AML Platform is an anti-money-laundering (AML) system. It screens payment
transactions against AML rules, raises alerts and turns them into
investigation cases. It has two parts:

- **The AML application.** Three bounded contexts written in Java 21 with
  Spring Boot 3.3: transaction monitoring, case management and customer
  know-your-customer (KYC) data. They follow a strict hexagonal architecture,
  give each service its own PostgreSQL database, and publish domain events to
  Apache Kafka through a transactional outbox with consumer-side idempotency.
  Pact contracts lock both the asynchronous and the synchronous interface.
- **The AIOps control loop (A4).** Six Spring Boot services and three Python
  services read the application's own telemetry. They detect anomalies, decide
  on an action, carry it out through the Kubernetes API, learn from the outcome
  and explain incidents in natural language. A local language model (Qwen2.5,
  served by Ollama) does the explaining. A React dashboard shows the loop's
  state. AI therefore consumes the telemetry of the system it manages.

**What makes the context regulatory.** Raising an alert creates a legal duty:
the alert must lead to an open case within a compliance window. The
transaction-monitoring service records each duty in an **obligation ledger**,
in the same database transaction as the alert and its outbox row. A scheduled
sweep counts every obligation that passes its deadline undischarged. The ledger
is exposed as Prometheus metrics:
`aml_obligations_{opened,discharged,discharged_late,deadline_missed}_total`,
the `aml_obligations_{outstanding,overdue}` gauges, and the
`aml_obligation_discharge_seconds` distribution. If the outbox dispatcher stalls
or the broker loses a partition, the request endpoint keeps returning `200` in
milliseconds, so latency and error indicators stay green. Only the deadline
indicators show that no case is ever opened.

**Constraint.** Telemetry must not leave the cluster: the model and every
observability backend run inside it.

**Observability.** Every service is instrumented with OpenTelemetry. Traces go
to Tempo, metrics to Prometheus and logs to Loki, and Grafana reads all three.
A domain event is written once, as a Kafka message and as a span event, and
trace context propagates through Kafka, so the asynchronous hop stays in the
same trace.

## 2. System architecture

```
┌──────────────────────────────── namespace: aml ─────────────────────────────────┐
│                                                                                 │
│  client ──► transaction-monitoring :8081 ──(outbox → Kafka: AlertRaised)──┐     │
│               │ rules, alerts, obligation ledger                          ▼     │
│               │                                     case-management :8080      │
│               │ ◄──────────(Kafka: CaseOpened)────── opens a case per alert     │
│               ▼                                                                 │
│  customer-kyc :8082  customer master data (synchronous HTTP provider)           │
│                                                                                 │
│  HPA: transaction-monitoring 2–15 · case-management 2–10 · customer-kyc 3–20   │
└──────────────────────────────────────┬──────────────────────────────────────────┘
                                       │ OTLP traces · metrics · logs
                                       ▼
┌──────────── namespace: monitoring ─────────────┐   ┌─────── namespace: data ───────┐
│ Prometheus (kube-prometheus-stack) · Grafana · │   │ postgres-monitoring           │
│ Tempo · Loki                                   │   │ postgres-cases · postgres-kyc │
└──────────────────────┬─────────────────────────┘   │ kafka (KRaft, 1 broker)       │
                       │ PromQL · LogQL · TraceQL    └───────────────────────────────┘
                       ▼
┌──────────────────────────────── namespace: aiops ───────────────────────────────┐
│ telemetry-collector :9001 → stream-processor :9002 → ml-engine :8000            │
│        (aiops.telemetry.*)        (aiops.features)       (aiops.incidents)      │
│                                                              ▼                  │
│ feedback-service :9006 ◄── remediation-engine :9004 ◄── decision-engine :9003   │
│   (aiops.outcomes)          (Kubernetes API)              (aiops.decisions)     │
│                                                                                 │
│ llm-engine :8001 ──► ollama :11434 (Qwen2.5 3B)     alerting-service :9005 (SSE)│
│ agent-service :9007 (operator assistant)            aiops-dashboard :80 (React) │
│ mlflow :5000 · elasticsearch :9200                                              │
└─────────────────────────────────────────────────────────────────────────────────┘
```

**Request path.** A client posts a transaction to `transaction-monitoring`.
In one database transaction, the service evaluates four rules (specification
pattern), raises an `Alert`, opens an obligation and writes an outbox row. The
outbox dispatcher publishes `AlertRaised` to Kafka. `case-management` consumes
it, opens a `Case` and publishes `CaseOpened`, which discharges the obligation.
`customer-kyc` serves customer master data over HTTP under a Pact-verified
contract. Transaction evaluation itself does not call it at run time.

**Control loop.** `telemetry-collector` reads the `aml` namespace's metrics,
logs and traces from Prometheus, Loki and Tempo and publishes them to Kafka. The
loop then normalises them into features, scores them for anomalies, decides,
acts through the Kubernetes API and records the outcome. A language model
explains each incident. Each of these seven stages (collect, normalise, score,
decide, act, learn and explain) is a separate service, and the stages are
connected through Kafka topics. `alerting-service`, `agent-service` and the
dashboard present the loop's output to operators.

The cluster is a single node (Docker Desktop Kubernetes): thirteen container
images across four namespaces.

## 3. Services

### AML application (`services/`)

| Service | Port | Technology | Description |
|---|---|---|---|
| `transaction-monitoring` | 8081 | Java 21, Spring Boot 3.3 | Evaluates each transaction against four AML rules and raises alerts. Publishes `AlertRaised` through a transactional outbox and owns the obligation ledger and its deadline sweep. Entry point: `POST /api/v1/transactions/evaluate`. |
| `case-management` | 8080 | Java 21, Spring Boot 3.3 | Consumes `AlertRaised` and opens an investigation case. Runs the case state machine (assign, escalate, close) and publishes `CaseOpened`. |
| `customer-kyc` | 8082 | Java 21, Spring Boot 3.3 | Customer master data: identity, verification state and risk profile. Synchronous HTTP provider (`GET /api/v1/customers/{id}`) under a Pact contract with two consumers. |

### AIOps control loop (`aiops/`, `ml/`, `dashboard/`)

| Service | Port | Technology | Description |
|---|---|---|---|
| `telemetry-collector` | 9001 | Java, Spring Boot | Pulls metrics, logs and traces of the AML services from Prometheus, Loki and Tempo and publishes them to `aiops.telemetry.*`. |
| `stream-processor` | 9002 | Java, Kafka Streams | Normalises raw telemetry into feature vectors on `aiops.features`. |
| `ml-engine` | 8000 | Python | Scores feature vectors with an Isolation Forest model and publishes anomalies to `aiops.incidents`. |
| `decision-engine` | 9003 | Java, Spring Boot | Chooses a response to each incident and publishes it to `aiops.decisions`. |
| `remediation-engine` | 9004 | Java, Spring Boot | Carries out decisions through the Kubernetes API (for example, scaling or restarting a deployment) and publishes to `aiops.actions`. |
| `feedback-service` | 9006 | Java, Spring Boot | Records the outcome of each action on `aiops.outcomes` and logs it to MLflow. |
| `alerting-service` | 9005 | Java, Spring Boot | Streams alerts to clients over server-sent events (`/api/v1/stream`). |
| `llm-engine` | 8001 | Python | Writes natural-language incident analyses with Qwen2.5 through Ollama (with a LoRA adapter) and publishes them to `aml.llm.analysis`. |
| `agent-service` | 9007 | Python | Operator assistant: answers questions by calling platform APIs as tools through Ollama. |
| `aiops-dashboard` | 80 | React, nginx | Web dashboard for incidents, decisions and alerts. |

### Supporting infrastructure

| Component | Image | Description |
|---|---|---|
| `postgres-monitoring`, `postgres-cases`, `postgres-kyc` | `postgres:15-alpine` | One database per AML service. |
| `kafka` | `apache/kafka:3.9.0` | Single broker in KRaft mode: domain events and every AIOps topic. |
| `ollama` | `ollama/ollama` | Serves the Qwen2.5 3B model inside the cluster. |
| `mlflow` | `ghcr.io/mlflow/mlflow:v2.17.0` | Experiment tracking for the feedback stage. |
| `elasticsearch` | `elasticsearch:7.17.25` | Document store deployed with the AIOps tier. |
| Prometheus, Grafana, Tempo, Loki | Helm charts | Metrics, dashboards, traces and logs (namespace `monitoring`). |

## 4. Deployment

All commands run from this folder (`microservices/aml-platform`).

### 4.1 Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Docker Desktop | 24+ | Enable Kubernetes: Settings → Kubernetes → Enable Kubernetes → Apply & Restart |
| kubectl | 1.28+ | Bundled with Docker Desktop; context `docker-desktop` |
| Helm | 3.14+ | Installs the observability stack |
| JDK | 21 | The Maven wrapper (`./mvnw`) is included |
| GNU make | any | Every step below is a `make` target; `make help` lists them all |

**Memory.** The full platform uses about 15 GiB under load. On Windows, raise
the WSL 2 limit in `%USERPROFILE%\.wslconfig` (`memory=24GB`), then run
`wsl --shutdown`. At 16 GB the cluster came up and then failed under the
50-user load generator. See [`fullDemo.md`](fullDemo.md) §2 for the details.

### 4.2 Kubernetes, step by step

The order matters. Two of the failures it prevents are silent:
- **Topics before the AIOps tier.** `stream-processor` stops for good if its
  source topic is missing at start-up, but its pod still reports `Running`.
- **Monitoring before the AML and AIOps manifests.** Those manifests contain
  `ServiceMonitor` objects, which need the Prometheus Operator's custom
  resource definitions. Without them, the services deploy but are never
  scraped.

**Step 1: start the local image registry.**

```bash
make cluster-up        # Windows: runs infrastructure/scripts/bootstrap.ps1
# Linux/macOS:  bash infrastructure/scripts/bootstrap.sh
```

This switches `kubectl` to the `docker-desktop` context and starts a registry
at `localhost:5001`. It also installs a default observability stack, which
step 5 replaces with the configured one.

**Step 2: build the images.** The first build takes about 3 minutes per image.

```bash
make image-aml         # transaction-monitoring, case-management, customer-kyc
make image-aiops       # the nine AIOps images (collector … agent-service)
make image-dashboard   # React dashboard
```

**Step 3: push them to the local registry.**

```bash
make push-aml push-aiops push-dashboard
curl -s http://localhost:5001/v2/_catalog      # lists the pushed repositories
```

**Step 4: deploy the data layer** (three PostgreSQL StatefulSets and Kafka,
namespace `data`).

```bash
make k8s-data          # waits for every StatefulSet to roll out
make k8s-topics        # creates the eleven Kafka topics the loop uses
```

**Step 5: deploy the observability stack** (namespace `monitoring`). This
installs kube-prometheus-stack, Loki and Tempo with the values files in
`infrastructure/k8s/`. Those files enable Loki and Tempo scraping and Tempo's
service graph.

```bash
make k8s-monitoring
```

**Step 6: deploy the AML application** (namespace `aml`).

```bash
make k8s-aml
kubectl -n aml rollout status deploy/customer-kyc
kubectl -n aml rollout status deploy/transaction-monitoring
kubectl -n aml rollout status deploy/case-management
```

**Step 7: deploy the AIOps control loop** (namespace `aiops`), pull the model
and add the optional assistant.

```bash
make k8s-aiops
make k8s-ollama-pull   # pulls qwen2.5:3b into the ollama pod
make k8s-agent         # optional: agent-service
make k8s-dashboard
```

**Step 8: verify.**

```bash
make k8s-status        # pods, services and autoscalers in all four namespaces
```

**Step 9: open the services.**

```bash
make pf-aml            # case-management :8080, transaction-monitoring :8081, customer-kyc :8082
make pf-aiops          # AIOps services :9001–9006, ml-engine :8000, llm-engine :8001, ollama :11434
make pf-dashboard      # dashboard → http://localhost:3001
make pf-obs            # Grafana :3000, Prometheus :9090, Loki :3100, Tempo :3200
```

**Step 10: send a transaction** and follow it through the system.

```bash
curl -X POST http://localhost:8081/api/v1/transactions/evaluate \
  -H 'Content-Type: application/json' \
  -d '{"customerId":"cust-1","amount":"15000","currency":"GBP",
       "originCountry":"GB","destinationCountry":"IR","channel":"SWIFT"}'
```

The transaction raises an alert, the alert opens a case, and the case
discharges the obligation. To see every hop, open Grafana → Explore → Tempo.

**One command instead.** `make k8s-full` runs steps 2–6 and the AIOps and
dashboard deployments in the required order. It does not run `cluster-up`,
`k8s-ollama-pull` or `k8s-agent`.

**Teardown.**

```bash
make k8s-delete        # deletes the aml, aiops and data namespaces
make cluster-down      # removes the observability stack and the registry
```

The step-by-step guide with a check after every step is
[`fullDemo.md`](fullDemo.md). An alternative path that deploys the AML services
with the Helm charts in `infrastructure/helm/` is
[`DEMO_K8S.md`](DEMO_K8S.md).

### 4.3 Docker Compose (AML application only)

```bash
make infra-up          # PostgreSQL ×3, Kafka, Prometheus, Grafana, Tempo, Loki,
                       # and the three AML services, built from source
make build             # compile the Maven modules
make aiops-infra-up    # optional: Elasticsearch, Kibana, MLflow, ml-engine, dashboard
make infra-down        # stop and remove the containers and volumes
```

The services listen on the same ports as on Kubernetes: 8080, 8081 and 8082.
To run a single service from source instead, use
`cd services/<service> && ../../mvnw spring-boot:run`.

### 4.4 Tests

```bash
./mvnw verify          # unit, property (jqwik) and ArchUnit tests, no infrastructure
make contract          # Pact: AlertRaised over Kafka, GET /customers/{id} over HTTP
make verify            # full quality gate, including Pitest mutation testing
```

## 5. Using it with KairosBench

The KairosBench regulatory campaigns run against the Docker Compose
deployment. The campaign script brings the stack up with two overlays:
- the application's experiment overlay, which shortens the obligation window
  from 300 s to 30 s;
- the harness's fault overlay,
  [`faults/docker/aml-platform.override.yml`](../../faults/docker/).

```bash
python scripts/kb_campaign.py --check      # preconditions only
python scripts/kb_campaign.py              # regulatory detection matrix, about 2.6 h
python scripts/kb_campaign.py --analyse    # cells from the runs on disk
python scripts/kb_campaign.py --down       # stop the stack
```

The harness descriptor is [`apps/aml-platform.yaml`](../../apps/aml-platform.yaml).
The fault mapping is
[`faults/mappings/aml-platform.yaml`](../../faults/mappings/aml-platform.yaml).
The experiments and their results are documented in
[`docs/experiment-regulatory-detection-matrix.md`](../../docs/experiment-regulatory-detection-matrix.md)
and
[`docs/experiment-obligation-deadline.md`](../../docs/experiment-obligation-deadline.md).

## 6. Further documentation

| Document | Covers |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Code layout and the boundaries that tests enforce |
| [`docs/BUSINESS_LOGIC.md`](docs/BUSINESS_LOGIC.md) | Domain model, business rules and the obligation ledger |
| [`fullDemo.md`](fullDemo.md) | Full Kubernetes deployment with a check after every step |
| [`DEMO_K8S.md`](DEMO_K8S.md) | AML services on Kubernetes using the Helm charts |
| [`DEMO.md`](DEMO.md) | AML services on Docker Compose |
| [`Dockerbuild.md`](Dockerbuild.md) | Container images and the local registry |
| [`fix/`](fix/) | Thirteen write-ups of deployment problems and their fixes |

**Scope.** The testbed runs on one node with one Kafka broker (replication
factor 1). It cannot support claims about multi-node scheduling or broker
redundancy. Watchlist screening, payment initiation and regulatory reporting
appear in the domain model but are not implemented.

## Licence

MIT. See [LICENSE](LICENSE).
