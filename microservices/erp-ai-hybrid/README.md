# ERP AI-Hybrid

[![Java 21](https://img.shields.io/badge/Java-21-orange)](https://openjdk.org/projects/jdk/21/)
[![Spring Boot 3](https://img.shields.io/badge/Spring%20Boot-3-brightgreen)](https://spring.io/projects/spring-boot)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

One of the three applications of the [KairosBench](../../README.md) suite. It
represents the **transactional** time-sensitivity context and AI workload
classes **A2** (language-model augmentation) and **A3** (language-model
replacement of a deterministic path).

**Contents:** [1. Brief description](#1-brief-description) ·
[2. System architecture](#2-system-architecture) ·
[3. Services](#3-services) ·
[4. Deployment](#4-deployment) ·
[5. Using it with KairosBench](#5-using-it-with-kairosbench) ·
[6. Further documentation](#6-further-documentation)

---

## 1. Brief description

ERP AI-Hybrid is an enterprise resource planning (ERP) system for the
order-to-fulfilment cycle: customers, products, inventory, credit and orders.
Its AI services sit on the request path beside conventional business logic.

- **ERP core.** Java 21 Spring Boot services behind an API gateway that issues
  and validates JSON Web Tokens (JWT). Placing an order runs a **saga** across
  customer, product and inventory: the customer must be active, each line is
  priced from the catalogue, stock is held with a 15-minute reservation, and the
  customer's credit line is charged. If any step fails, the earlier holds and
  charges are **compensated**. An order then moves through
  `CONFIRMED → PICKING → PACKED → SHIPPED → DELIVERED`, or is cancelled.
- **AI layer** (Python 3.12, FastAPI). A retrieval-augmented generation (RAG)
  pipeline built with LangGraph and LangChain retrieves from a knowledge service
  over ERP policy documents and generates with a language model.
- **Three request classes** share the system:

  | Class | KairosBench AI class | Request | What it does |
  |---|---|---|---|
  | A | A0 (no AI) | `POST /api/orders` | The order saga |
  | A′ | **A3**, replacement | `POST /api/orders/nl-lookup` | Answers a natural-language order query with a language model. A deterministic lookup by identifier returns the same information. |
  | B | **A2**, augmentation | `POST /api/v1/assist` | Answers policy questions by RAG. No non-AI equivalent exists. |

- **One AI entry point.** Every AI call passes through `llm-gateway`, which
  holds the timeouts and a circuit breaker. The breaker is configurable as
  `fail_open` (the request succeeds without the model) or `fail_closed` (it
  fails). The gateway offers synchronous calls and an asynchronous path over
  Kafka.
- **Constraint: non-determinism.** The language model's output and latency
  vary from one call to the next. A calibrated mock model (`mock-llm`) provides
  a controlled baseline, and a real self-hosted model (`local-llm` → Ollama,
  `llama3.2:1b` by default) provides the realistic path.

**Observability.** The Java services run the OpenTelemetry Java agent and the
Python services use OpenTelemetry instrumentation. Both export to an
OpenTelemetry Collector, which forwards traces to Tempo and metrics to
Prometheus. Grafana dashboards read both stores, and cAdvisor (or the kubelet
on Kubernetes) supplies container metrics. The asynchronous path stays in a
single trace across the Kafka broker.

The application also contains an IoT/edge tier (MQTT broker, edge agent,
device simulator and ingest service). It is deployed and keeps running beside
the order saga, but no KairosBench campaign exercises it.

## 2. System architecture

```
                ┌──────────────────────── ERP core (namespace: microservice) ───────────────────────┐
                │                                                                                    │
 client / UI ──►│ api-gateway :8080 (JWT gate) ─┬─► auth-service :8081       ─► PostgreSQL            │
                │                               ├─► customer-service :8082   ─► PostgreSQL            │
                │                               ├─► product-service :8083    ─► PostgreSQL            │
                │                               ├─► inventory-service :8084  ─► PostgreSQL            │
                │                               ├─► order-service :8085 ── saga: customer → product   │
                │                               │        │                  → inventory → credit      │
                │                               │        │ A′: nl-lookup                              │
                │                               └─► llm-gateway :8086 ◄┘  (circuit breaker,           │
                │                                     │      │              fail_open / fail_closed)  │
                │                               sync  │      │ async                                  │
                │                                     │      ▼                                        │
                │                                     │    Kafka ──► rag-worker ──┐                    │
                └─────────────────────────────────────┼───────────────────────────┼────────────────────┘
                ┌──────────────────── AI layer (namespace: ai-services) ───────────┼────────────────────┐
                │                                     ▼                           ▼                    │
                │                               rag-service :8002 (LangGraph: retrieve → generate)     │
                │                                     ├─► knowledge-service :8001 (embeddings, search) │
                │                                     └─► mock-llm :8003  or  local-llm :8004 ─► Ollama │
                │   perception-service :8009 · tools-mcp :8010  (multimodal decision path)             │
                └──────────────────────────────────────────────────────────────────────────────────────┘

 every service ──OTLP──► otel-collector ──► Tempo (traces) + Prometheus (metrics) ──► Grafana
                                                     (namespace: observability)
```

**Request paths.**

- **Class A.** The gateway routes `POST /api/orders` to `order-service`, which
  calls the customer, product and inventory services in turn and charges
  credit. No AI is on the path.
- **Class A′.** `order-service` sends the natural-language query to
  `llm-gateway`, which calls `rag-service`. `rag-service` then retrieves from
  `knowledge-service` and generates with the model endpoint.
- **Class B.** The gateway routes the question to `llm-gateway`, either
  synchronously or through Kafka and `rag-worker` (submit, then poll).

On Kubernetes, `llm-gateway` is the only pod labelled `ai-egress=true`.
NetworkPolicies allow only that label to reach the `ai-services` namespace.
The policies take effect only with a CNI plugin that enforces them, such as
Calico or Cilium.

## 3. Services

### ERP core (`services/`, Java 21, Spring Boot 3)

| Service | Port | Description |
|---|---|---|
| `api-gateway` | 8080 | Spring Cloud Gateway: the single entry point and the root of every trace. Validates JWTs (can be disabled with `GATEWAY_AUTH_ENABLED=false`). |
| `auth-service` | 8081 | User accounts (BCrypt passwords). Issues HS256 JWTs at `POST /api/auth/login`. |
| `customer-service` | 8082 | Customers: membership tier (with an order discount), status and a credit line that can be checked, charged and released. |
| `product-service` | 8083 | Product catalogue: price, tax class, active flag and volume-discount quotes. |
| `inventory-service` | 8084 | Stock on hand and reserved. Holds, commits and releases reservations, sweeps expired holds and keeps a stock ledger. |
| `order-service` | 8085 | Runs the order saga with compensation and the order state machine, and serves the natural-language lookup (A′). |
| `llm-gateway` | 8086 | The only path to the AI layer. Circuit breaker with `fail_open`/`fail_closed`, synchronous calls and an asynchronous path over Kafka. |
| `iot-ingest` | 8087 | IoT tier entry. Resolves a sensor-versus-ERP discrepancy with a rule or through `llm-gateway`, then writes to the ERP. Not used by KairosBench campaigns. |

### AI layer (`ai/`, Python 3.12, FastAPI)

| Service | Port | Description |
|---|---|---|
| `rag-service` | 8002 | LangGraph retrieve → generate pipeline. Maps model failures to the errors that the gateway's circuit breaker acts on. |
| `knowledge-service` | 8001 | Chunks the policy corpus in `data/knowledge/`, computes embeddings (pluggable) and serves vector search. |
| `rag-worker` | — | Kafka consumer for the asynchronous path: reads `assist.requests`, calls `rag-service` and writes `assist.responses`. |
| `mock-llm` | 8003 | Mock model with a calibrated lognormal latency and fault controls: the controlled baseline. |
| `local-llm` | 8004 | Adapter with the same contract as `mock-llm`, in front of a self-hosted OpenAI-compatible model (Ollama by default). |
| `perception-service` | 8009 | Decision backend of the multimodal path, reached only through `llm-gateway`. |
| `tools-mcp` | 8010 | Model Context Protocol (MCP) tool server (`get_stock`, `get_ledger`, `search_policy`) for the multimodal path's escalation agent. |
| `device-sim` | 8005 | IoT harness: a controlled sensor telemetry source and ground-truth oracle. |

### Front end, edge and infrastructure

| Component | Port | Description |
|---|---|---|
| `ui` | 3001 | Operations console (React, TypeScript, nginx). Covers every gateway route: the order saga, the stock ledger, master data and the AI classes. |
| `edge-agent` | 8006 | Edge node: deduplicates and triages MQTT messages and forwards them to `iot-ingest`. |
| `mosquitto` | 1883 | MQTT broker for the IoT tier. |
| `postgres` | 5432 | PostgreSQL 16: the ERP database shared by the core services. |
| `kafka` | 9092 | Apache Kafka (KRaft) for the asynchronous AI path and IoT events. |
| `ollama` | 11434 | Local model runtime behind `local-llm`. On Compose, the `ollama-pull` container downloads the model. |
| `otel-collector` | 4317/4318 | Receives OTLP and filters out health-probe and scrape traffic. |
| `tempo` · `prometheus` · `grafana` | 3200 · 9090 · 3000 | Traces, metrics and dashboards (Grafana with anonymous admin access). |
| `cadvisor` | 8088 | Container metrics on Docker Compose. On Kubernetes, the kubelet supplies them. |

## 4. Deployment

All commands run from this folder (`microservices/erp-ai-hybrid`).

### 4.1 Prerequisites

| Tool | Notes |
|---|---|
| Docker Engine with Compose v2 | At least 8 GB of RAM and 4 CPUs for Docker. The first build downloads Maven dependencies and the OpenTelemetry agents. |
| A Kubernetes cluster | Docker Desktop Kubernetes or kind, for §4.2 |
| kubectl | For §4.2 |
| GNU make and bash | Every step is a `make` target. On Windows, use Git Bash or WSL. |
| JDK 21, Maven 3.9, Node 22, Python 3.12 | Optional: `make compile` checks every module on the host before the image build. `SKIP_COMPILE=1 make build` skips it. |
| k6, newman | Optional: load scripts and API tests |

Create the configuration once:

```bash
cp .env.example .env
```

The settings that change what is measured are all in `.env`:
`LLM_URL` (real or mock model), `LOCAL_LLM_MODEL`, `AI_FAILURE_MODE`
(`fail_open`/`fail_closed`), `GATEWAY_AUTH_ENABLED` and `ERP_DEPTH`. Set each
in `.env` only, and record it with every run.

### 4.2 Kubernetes, step by step

The manifests in `k8s/` deploy three namespaces: `observability`,
`microservice` (ERP core, `llm-gateway`, PostgreSQL, Kafka) and `ai-services`.
The images are built locally and loaded into the cluster nodes; no registry is
needed.

**Step 1: build the images.**

```bash
make build             # compile gate, then docker compose build (erp-ai-hybrid-* images)
make down              # free ports 8080/3000/9090/3200 held by Compose, and about 4 GiB of memory
```

**Step 2: load the images into the cluster nodes.**

```bash
make k8s-load          # scripts/k8s-load-images.sh: imports each image into every node's containerd
```

**Step 3: deploy.**

```bash
make k8s-up            # scripts/k8s-deploy.sh
```

The script applies, in order:

1. `k8s/00-namespaces.yaml`.
2. The observability stack (`k8s/observability/`), including the Grafana
   dashboards as a ConfigMap. It starts first so that it records the other
   services starting.
3. The ERP core (`k8s/microservice/`: config, PostgreSQL, Kafka, the six ERP
   services and `llm-gateway`).
4. The AI layer (`k8s/ai-services/`), with the knowledge corpus as a
   ConfigMap.
5. The NetworkPolicies (`k8s/30-networkpolicies.yaml`).

It then restarts every locally built deployment so that the pods pick up the
freshly loaded images, and waits for every rollout.

**Step 4: map the cluster onto local ports.** This reuses the Compose ports,
so every script works unchanged. Leave it running in its own terminal.

```bash
make k8s-forward       # gateway :8080, Grafana :3000, Prometheus :9090, Tempo :3200
```

**Step 5: seed the reference data** through the forwarded gateway.

```bash
make k8s-seed
```

**Step 6: verify.**

```bash
make k8s-status        # pods in observability, microservice and ai-services
```

**Step 7: send requests** (see §4.4).

**Real model on Kubernetes.** Kubernetes defaults to `mock-llm`: a resident
`llama3.2:1b` needs about 2 GB more memory than a small Docker VM can spare.
With 16 GB or more:

```bash
kubectl apply -f k8s/optional/ollama.yaml
kubectl -n ai-services set env deploy/rag-service LLM_URL=http://local-llm:8004
```

**Teardown.**

```bash
make k8s-down          # deletes the observability, microservice and ai-services namespaces
```

After rebuilding an image, run `make build && make k8s-load && make k8s-up`.
The deploy script restarts the deployments itself. [`docs/k8s.md`](docs/k8s.md)
explains every difference from Compose: probe filtering, init containers,
cAdvisor through the kubelet and the pinned `ERP_DEPTH`.

### 4.3 Docker Compose

```bash
make build             # compile gate + image build
make up                # start the stack, including Ollama with the real model
make seed              # seed reference data
make down              # stop (make down-volumes also deletes the data)
```

`make up-gpu` runs Ollama on an NVIDIA GPU. `make up-multimodal` adds the
multimodal services. The operations console is at http://localhost:3001 and
Grafana at http://localhost:3000.

### 4.4 Smoke test

The gateway enforces JWT by default, so log in first. The seed account is
created on start-up.

```bash
TOKEN=$(curl -s -X POST localhost:8080/api/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"erp-admin","password":"erp-admin-pw"}' | python -c 'import sys,json;print(json.load(sys.stdin)["token"])')
H="Authorization: Bearer $TOKEN"

# Class A: the order saga
curl -X POST localhost:8080/api/orders -H "$H" -H 'Content-Type: application/json' \
  -d '{"customerId":1,"sku":"SKU-100","quantity":1}'

# Class A′ (A3): natural-language order lookup
curl -X POST localhost:8080/api/orders/nl-lookup -H "$H" -H 'Content-Type: application/json' \
  -d '{"query":"What is the status of order 1?"}'

# Class B (A2): knowledge question, synchronous and asynchronous
curl -X POST localhost:8080/api/v1/assist -H "$H" -H 'Content-Type: application/json' \
  -d '{"query":"What is the return policy for opened electronics?"}'
curl -X POST localhost:8080/api/v1/assist/async -H "$H" -H 'Content-Type: application/json' \
  -d '{"query":"How long do stock reservations last?"}'
```

The API test collection (`make api-test`) runs every request class with its
assertions.

### 4.5 Tests

```bash
make test              # Java and Python unit tests
make test-it           # Java integration tests
```

## 5. Using it with KairosBench

The KairosBench transactional and AI-fault campaigns run against the Docker
Compose deployment. The campaign script brings the stack up with the harness's
fault overlay. Inside this repository, set `KB_HOME` to the repository root so
that the script can find the harness:

```bash
export KB_HOME=$(cd ../.. && pwd)          # PowerShell: $env:KB_HOME = (Resolve-Path ..\..).Path
python scripts/kb_campaign.py --check      # preconditions only
python scripts/kb_campaign.py              # transactional detection matrix, about 2.6 h
python scripts/kb_campaign.py --analyse    # cells from the runs on disk
python scripts/kb_campaign.py --down       # stop the stack
```

The harness descriptor is
[`apps/erp-ai-hybrid.yaml`](../../apps/erp-ai-hybrid.yaml). The fault mapping
is
[`faults/mappings/erp-ai-hybrid.yaml`](../../faults/mappings/erp-ai-hybrid.yaml).
[`KAIROSBENCH.md`](KAIROSBENCH.md) describes the experiments, what they
measure and which indicators are not yet instrumented.

## 6. Further documentation

| Document | Covers |
|---|---|
| [`KAIROSBENCH.md`](KAIROSBENCH.md) | This application's campaigns in KairosBench and their limits |
| [`docs/k8s.md`](docs/k8s.md) | Kubernetes deployment in detail, and how it differs from Compose |
| [`docs/manual.md`](docs/manual.md) | Operator's manual: first run with checkpoints, using the console, troubleshooting |
| [`docs/architecture.md`](docs/architecture.md) | Architecture and design decisions |
| [`docs/design/erp-domain.md`](docs/design/erp-domain.md) | The ERP domain model |
| [`docs/iot/README.md`](docs/iot/README.md) | The IoT/edge tier |
| [`ui/README.md`](ui/README.md) | The operations console |
| [`postman/README.md`](postman/README.md) | The API test collection |

## Licence

MIT. See [LICENSE](LICENSE).
