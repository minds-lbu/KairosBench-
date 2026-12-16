# TraceFlix

[![Java 21](https://img.shields.io/badge/Java-21-orange)](https://openjdk.org/projects/jdk/21/)
[![Spring Boot 3.5](https://img.shields.io/badge/Spring%20Boot-3.5-brightgreen)](https://spring.io/projects/spring-boot)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

One of the three applications of the [KairosBench](../../README.md) suite. It
represents the **interactive** time-sensitivity context and AI workload class
**A1** (classical inference on the critical path).

**Contents:** [1. Brief description](#1-brief-description) ·
[2. System architecture](#2-system-architecture) ·
[3. Services](#3-services) ·
[4. Deployment](#4-deployment) ·
[5. Using it with KairosBench](#5-using-it-with-kairosbench) ·
[6. Further documentation](#6-further-documentation)

---

## 1. Brief description

TraceFlix is a read-heavy media catalogue and streaming front end. It
represents the request–response workload that existing microservice benchmark
suites model, so in KairosBench it serves as the reference interactive
application.

- **Nine Spring Boot services** (Java 21, Spring Boot 3.5) in four tiers. A
  `gateway` builds a user's home page by fanning out across the call graph. The
  longest path is four services deep, and a shared `catalog` is reached from two
  separate paths. A fault there therefore propagates to every service above it.
- **Real business logic.** The data owners (`catalog`, `auth`, `user`) persist
  their data with Spring Data JPA on an embedded H2 database loaded with seed
  data. The orchestrators (`gateway`, `search`, `recommendation`) call their
  dependencies over HTTP with `RestClient`.
- **AI on the request path (A1).** `recommendation` scores and ranks catalogue
  titles for each user, on the path of every home-page request.
- **Constraint: drifting telemetry.** Deployments, automatic scaling and data
  growth shift the normal operating point. A detector calibrated once therefore
  loses accuracy even when the system has not failed.
- **Supporting tiers.** A React web front end, load generators that keep
  telemetry flowing, and an AIOps engine (Python) that reads the live telemetry
  of the nine services.

**Observability.** Every service runs the OpenTelemetry Java agent and exports
to an OpenTelemetry Collector. The collector sends traces to Tempo, metrics to
Prometheus (remote-written to VictoriaMetrics for long-term storage) and logs
to Loki. Grafana is pre-provisioned with all three as data sources.

The `movie`, `actor` and `review` services derive from the open-source
Trace-Flix teaching application (Java package `com.vinsguru`). The other six
services extend it into the four-tier call graph.

## 2. System architecture

```
                        ┌──────────────── namespace: on-demand-observability ────────────────┐
                        │                                                                    │
 client / frontend ───► │  gateway-service ─┬─► movie-service ──────┬─► actor-service        │
 load-generator    ───► │  GET /api/browse  │                       └─► review-service       │
                        │                   ├─► user-service ───────┬─► auth-service         │
                        │                   │                       └─► recommendation ──┐   │
                        │                   │                            -service (A1)   ▼   │
                        │                   └─► search-service ─────────────────► catalog    │
                        │                                                         -service   │
                        │                                                                    │
                        │  every service: OpenTelemetry Java agent ──OTLP──► otel-collector  │
                        │        ┌───────────────────┬───────────────────┐                   │
                        │        ▼                   ▼                   ▼                   │
                        │     Tempo (traces)   Prometheus (metrics)   Loki (logs)            │
                        │        └──────── Grafana ──┴───────────────────┘                   │
                        │                            │ remote write                          │
                        │  aiops (AIOps engine :8000) │──► VictoriaMetrics (ns devops-agent)  │
                        │  ollama (Qwen2.5 3B)        │                                       │
                        └────────────────────────────────────────────────────────────────────┘
```

**Request path.** `GET /api/browse?userId=1` on `gateway-service` assembles a
home page from three parts:

1. **Profile and recommendations.** `user-service` resolves the profile through
   `auth-service` and asks `recommendation-service` for titles, which in turn
   reads `catalog-service`.
2. **Trending list.** `search-service` queries `catalog-service`.
3. **Featured movie.** `movie-service` composes it from `actor-service` and
   `review-service`.

A single request touches all nine services, at a depth of four. Every service
listens on port 8080 inside the cluster.

## 3. Services

### Application services (`services/`)

| Service | Endpoint | Description |
|---|---|---|
| `gateway-service` | `GET /api/browse?userId={id}` | Single entry point. Builds a user's home page by fanning out to `user`, `search` and `movie`. |
| `movie-service` | `GET /api/movies/{movieId}` | Movie details. Composes each title page from the actor and review services. |
| `actor-service` | `GET /api/actors/{id}` | Actor details for a given actor ID. |
| `review-service` | `GET /api/reviews?movieId={id}` | Reviews for a given movie. |
| `user-service` | `GET /api/users/{id}` | User profile. Calls `auth` for the user's account and `recommendation` for personalised titles. |
| `auth-service` | `GET /api/auth/{userId}`, `GET /api/auth/validate` | Account and credential data (JPA, H2) and token validation. |
| `recommendation-service` | `GET /api/recommendations` | Scores and ranks catalogue titles for a user and returns the top five. This is the A1 inference step on the critical path. |
| `search-service` | `GET /api/search` | Title search over the catalogue. |
| `catalog-service` | `GET /api/catalog`, `/api/catalog/{id}`, `/api/catalog/search` | The title catalogue (JPA, H2). A shared dependency of `search` and `recommendation`. |
| `frontend` | port 5173 when forwarded | React/Vite single-page app behind a small Node host that routes each `/api/*` prefix to the owning service. Optional. |

All nine back-end services use Java 21 and Spring Boot 3.5, built as
`traceflix/<name>-service:1.0.0`.

### Platform components

| Component | Image | Description |
|---|---|---|
| `otel-collector` | `otel/opentelemetry-collector-contrib:0.110.0` | Receives OTLP from every service and routes traces, metrics and logs. |
| `tempo` | `grafana/tempo:2.5.0` | Trace store (TraceQL on port 3200). |
| `prometheus` | `prom/prometheus:v2.54.1` | Metrics store. Scrapes the collector and remote-writes to VictoriaMetrics. |
| `loki` | `grafana/loki:2.9.8` | Log store (LogQL on port 3100). |
| `grafana` | `grafana/grafana:11.1.4` | Dashboards (admin / admin), with data sources pre-provisioned. |
| `victoriametrics` | `victoriametrics/victoria-metrics:v1.103.0` | Long-term metrics store (namespace `devops-agent`). |
| `load-generator`, `mesh-load-generator` | `curlimages/curl:8.7.1` | Constant background traffic, so the telemetry is never empty. |
| `aiops` | `ghcr.io/ducanhptitb19cn028/traceflix-aiops:gpu` | AIOps engine and API on port 8000. Reads the services' live telemetry (`TF_LIVE=1`) and Kubernetes events, and serves a dashboard. |
| `ollama` | `ollama/ollama` | Serves `qwen2.5:3b` to the AIOps engine's language-model detector. A Job pulls the model on first start. |

## 4. Deployment

All commands run from this folder (`microservices/traceflix-platform`).

### 4.1 Prerequisites

| Tool | Notes |
|---|---|
| Docker Desktop with Kubernetes enabled | Settings → Kubernetes → Enable; wait for the status to turn green |
| kubectl | Context `docker-desktop` |
| JDK 21 | `JAVA_HOME` must point at a real JDK |
| Maven 3.9+ | Builds the nine services |
| Helm 3 | Only for Chaos Mesh, which KairosBench needs to inject faults |
| PowerShell | For the one-command path (`run.ps1`) on Windows |

Allow about 3 GiB of free memory for the `ollama` pod in addition to the mesh.

### 4.2 Kubernetes, one command (Windows)

```powershell
make run-platform                       # build → images → load into nodes → deploy → wait
make run-platform RUN_ARGS="-Chaos"     # the same, and install Chaos Mesh
make run-down                           # delete the namespaces again
```

`make run-platform` runs [`run.ps1`](run.ps1) `-SkipExperiments`, which carries
out steps 1–5 of §4.3 with checks. It retries cluster calls while Docker
Desktop settles. [`DEPLOYMENT.md`](DEPLOYMENT.md) explains each phase and
lists common failures.

### 4.3 Kubernetes, step by step (any platform)

**Step 1: build the services.**

```bash
cd services && mvn -q clean package -DskipTests && cd ..
```

**Step 2: build the images.**

```bash
for s in movie actor review catalog auth user search recommendation gateway; do
  docker build -t traceflix/$s-service:1.0.0 services/$s-service
done
docker build -f aiops/k8s/aiops-dist.Dockerfile -t traceflix/aiops-dist:1.0.0 .
```

The second image carries the AIOps dashboard, which an init container copies
into the `aiops` pod.

**Step 3: make the images visible to the cluster.** The manifests use
`imagePullPolicy: Never`. On a single-node Docker Desktop cluster nothing more
is needed. On a multi-node (kind-based) cluster, every node has its own image
store, so load each image into each node:

```bash
for node in $(docker ps --format '{{.Names}} {{.Image}}' | awk '/kindest\/node/{print $1}'); do
  for img in $(docker images --format '{{.Repository}}:{{.Tag}}' | grep '^traceflix/'); do
    docker save "$img" | docker exec -i "$node" ctr -n k8s.io images import -
  done
done
```

On Windows, run the pipe through `cmd /c`: the PowerShell pipeline corrupts
binary data.

**Step 4: deploy.**

```bash
kubectl apply -f observability/on-demand-observability.yaml   # namespace, telemetry stack, 9 services, load generators
kubectl apply -f aiops/k8s/load-generator-fixed.yaml          # current load generator
kubectl apply -f aiops/k8s/victoriametrics.yaml               # long-term metrics (namespace devops-agent)
kubectl apply -f aiops/k8s/aiops.yaml                         # AIOps engine and dashboard
kubectl apply -f aiops/k8s/ollama.yaml                        # language model server and model pull Job
```

**Step 5: wait until everything is available.** On first start, the Java pods
download the OpenTelemetry agent.

```bash
kubectl wait --for=condition=Available --timeout=600s -n on-demand-observability deploy --all
kubectl get pods -n on-demand-observability -o wide
```

**Step 6: install Chaos Mesh** (required for KairosBench fault injection).

```bash
make chaos-install     # helm install chaos-mesh with the containerd runtime
kubectl get pods -n chaos-mesh
```

**Step 7: open the services.**

```bash
kubectl port-forward -n on-demand-observability svc/gateway-service 8080:8080
kubectl port-forward -n on-demand-observability svc/grafana 3000:3000      # admin / admin
kubectl port-forward -n on-demand-observability svc/prometheus 9090:9090
kubectl port-forward -n on-demand-observability svc/tempo 3200:3200
kubectl port-forward -n on-demand-observability svc/aiops 8000:8000        # AIOps API and dashboard
```

**Step 8: send a request.**

```bash
curl "http://localhost:8080/api/browse?userId=1"
```

In Grafana → Explore → Tempo, the trace spans all nine services.

**Optional front end.**

```bash
make frontend-image frontend-up frontend-forward     # http://localhost:5173
```

**Teardown.**

```bash
kubectl delete namespace on-demand-observability devops-agent
```

`make run-down` does the same, and also removes Chaos Mesh when Helm is
available. After rebuilding an image under the same tag, run
`kubectl rollout restart -n on-demand-observability deploy/<service>`, because
`kubectl apply` alone does not restart the pods.

### 4.4 Docker Compose (single host)

```bash
cp deploy/virtfusion/.env.example deploy/virtfusion/.env    # set VM*_IP (all to this host for one host) and GRAFANA_ADMIN_PASSWORD
make images                                                 # build the nine service images
make deploy-up                                              # telemetry backends + the nine-service mesh
make deploy-down
```

Compose has no Chaos Mesh, so faults are injected with Pumba. The multi-host
variant is described in
[`deploy/virtfusion/README.md`](deploy/virtfusion/README.md).

### 4.5 Tests

```bash
make test-services     # service tests (Maven)
```

## 5. Using it with KairosBench

KairosBench runs against the deployment from §4.2 or §4.3 with Chaos Mesh
installed. The campaign script opens the port-forwards, checks that Chaos Mesh
is present and enforces the live-mode gate (`TF_LIVE=1`), so that no number
from a simulator is ever recorded as a measurement. Inside this repository, set
`KB_HOME` to the repository root so that the script can find the harness:

```bash
export KB_HOME=$(cd ../.. && pwd)          # PowerShell: $env:KB_HOME = (Resolve-Path ..\..).Path
export TF_LIVE=1                           # PowerShell: $env:TF_LIVE = "1"
python scripts/kb_campaign.py --check      # preconditions only
python scripts/kb_campaign.py              # interactive detection matrix, about 2 h
python scripts/kb_campaign.py --analyse    # cells from the runs on disk
```

The harness descriptor is
[`apps/traceflix-platform.yaml`](../../apps/traceflix-platform.yaml). The fault
mapping is
[`faults/mappings/traceflix-platform.yaml`](../../faults/mappings/traceflix-platform.yaml).
[`KAIROSBENCH.md`](KAIROSBENCH.md) describes the faults, the targets and what
the campaign found.

## 6. Further documentation

| Document | Covers |
|---|---|
| [`KAIROSBENCH.md`](KAIROSBENCH.md) | This application's campaign in KairosBench: faults, targets, findings and limitations |
| [`DEPLOYMENT.md`](DEPLOYMENT.md) | The one-command Kubernetes path in detail, with troubleshooting |
| [`DEBUGGING.md`](DEBUGGING.md) | How to locate a fault in the platform, layer by layer |
| [`deploy/virtfusion/README.md`](deploy/virtfusion/README.md) | Docker Compose deployment across one or more hosts |

## Licence

MIT. See [LICENSE](LICENSE). Third-party dependencies remain under their own
licences.
