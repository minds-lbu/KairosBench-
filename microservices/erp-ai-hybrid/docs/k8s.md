# Kubernetes deployment

Port of the docker-compose testbed to Kubernetes, across three namespaces:

| namespace       | contents                                                                 |
|-----------------|--------------------------------------------------------------------------|
| `observability` | otel-collector, tempo, prometheus, grafana — **the measurement instrument** |
| `microservice`  | api-gateway, auth, customer, product, inventory, order, **llm-gateway**, postgres, kafka |
| `ai-services`   | rag-service, knowledge-service, rag-worker, mock-llm, local-llm (+ optional ollama) |

## Quickstart

```bash
make build          # docker compose build — produces the erp-ai-hybrid-* images
make down           # free ports 8080/3000/9090/3200 and ~4 GiB of RAM
make k8s-load       # side-load the images into the kind nodes' containerd
make k8s-up         # apply all manifests and wait for rollouts
make k8s-forward    # map the cluster onto the SAME localhost ports compose used
make k8s-seed       # seed reference data (reuses scripts/seed.sh verbatim)
```

Then the entire existing benchmark harness runs **unchanged**:

```bash
make bench-b1       # k6 against localhost:8080
make bench-b2       # trace_metrics.py against localhost:3200
```

`make k8s-status` shows pods; `make k8s-down` deletes all three namespaces.

## Design decisions

**llm-gateway lives in `microservice`, not `ai-services`.** It is an ERP-side Spring
Boot service (`services/llm-gateway`), and keeping it on the ERP side makes the AI
boundary *enforceable*: it is the only pod holding `RAG_URL` (in its own
`llm-gateway-config`, not the shared `erp-config`) and the only pod labelled
`ai-egress=true`, which is what `k8s/30-networkpolicies.yaml` permits to reach
`ai-services`. Invariant #2 ("single AI choke point") stops being a convention that
a future commit can quietly break and becomes something the CNI enforces.

> The NetworkPolicies need a CNI that enforces them (Calico/Cilium). kind's default
> kindnet does **not** — the objects are accepted and ignored. Nothing else depends
> on them; they document and enforce intent on any real cluster.

**postgres and kafka live in `microservice`** as the ERP backbone. rag-worker reaches
Kafka cross-namespace at `kafka.microservice.svc.cluster.local:9092`.

**No registry.** Images built by `make build` live in the host Docker daemon, which the
kind nodes' containerd cannot see. `scripts/k8s-load-images.sh` imports them into each
node under the `k8s.io` containerd namespace, hence `imagePullPolicy: IfNotPresent`.

**Port-forwards reuse compose's localhost ports** (8080/3000/9090/3200) precisely so
`seed.sh`, `trace_metrics.py`, and every k6 script work against the cluster with no
changes and no forked copies to reconcile.

## Things that differ from docker-compose (and why)

### 1. mock-llm is the default LLM backend (compose defaults to the real local LLM)

The Docker VM here is **7.75 GiB total**, ~1 GiB of which the kind cluster consumes.
The rest of the testbed idles at ~4 GiB, and a resident `llama3.2:1b` adds ~1.5-2 GiB —
leaving no headroom for JVM heap growth under load. An OOM-kill mid-run yields numbers
that measure host contention rather than the architecture, which the protocol forbids.
mock-llm is the controlled baseline B1/B4/B6 use anyway.

Real-LLM (appendix) runs, with Docker at >= 16 GiB:

```bash
kubectl apply -f k8s/optional/ollama.yaml
kubectl -n ai-services set env deploy/rag-service LLM_URL=http://local-llm:8004
```

### 2. Probe and scrape traffic is filtered out of telemetry

k8s liveness/readiness probes hit `/actuator/health` and `/health` every few seconds and
the OTel agents trace them like real requests. Left alone they **bury real traces** —
`trace_metrics.py` samples N traces and gets N probes — and they land in
`http_server_request_duration_seconds`, where the dashboard's error-rate panel divides by
all requests per service, so a steady drip of probe 200s silently deflates the measured
error rate. Prometheus scraping `/actuator/prometheus` is traced for the same reason:
the instrument observing itself.

`filter/drop_probes` in the collector drops both, from traces and metrics. Compose ran no
HTTP probes, so **this restores parity rather than hiding anything real**.

The filter matches on span **name**, not just `http.route`: the FastAPI services emit
INTERNAL child spans (`GET /health http send`) whose only attributes are
`asgi.event.type`/`http.status_code`. Filtering on the route attribute alone drops the
parent and strands those children as orphan traces — worse than not filtering.

`MANAGEMENT_HEALTH_DB_ENABLED=false` (in `erp-config`) takes the datasource indicator out
of `/actuator/health` for the same reason (its `SELECT` emitted an orphan JDBC span every
5s) and, more importantly, decouples readiness from Postgres: otherwise a single DB blip
marks every JPA service NotReady at once and yanks them all out of their Services
mid-benchmark — a cascading failure that is an artifact of the probe, not the architecture.

### 3. initContainers replace `depends_on: {condition: service_healthy}`

Kubernetes has no equivalent, and two real failures followed from that:

- **JPA services vs Postgres** — they raced the DB, died on Hibernate's first connect, and
  restarted. A crash+restart inside a run's warm-up window is exactly the noise the
  protocol cannot tolerate. → `wait-for-postgres` initContainer.
- **rag-worker vs Kafka** (much worse, and silent) — rag-worker booted before Kafka's DNS
  existed, rdkafka failed to resolve the broker, and by the time it rejoined the group the
  first `assist.requests` message was already at offset 0, which the consumer **skipped**
  (`auto.offset.reset` defaults to `latest`). The message was never processed and the
  caller polled `PENDING` forever. In Benchmark 6 those dropped requests would be recorded
  as async timeouts, making the async arm look worse than it is in the headline
  sync-vs-async comparison. → `wait-for-kafka` initContainer on rag-worker and llm-gateway.
  The initContainer only narrows the race (the topic is still created by the first
  publish), so since 2026-11-25 both consumers also use `auto.offset.reset=earliest`,
  which applies only while the group has no committed offset. That closes it on Compose too.

### 4. Prometheus: kubelet cAdvisor, with the compose `name` label synthesised

There is no cAdvisor DaemonSet — in k8s cAdvisor is built into the kubelet, so Prometheus
scrapes `/metrics/cadvisor` through the API-server proxy (hence the ServiceAccount +
ClusterRole). Those series carry `(namespace, pod, container)` rather than compose's
`name`, so `metric_relabel_configs` synthesises `name=erp-ai-hybrid-<pod>`. That keeps the
existing dashboard's `container_*{name=~"erp-ai-hybrid.*"}` panels working unchanged
across both stacks.

Two job names are load-bearing and must not be "cleaned up": `otel-collector` (OTLP metrics
arrive already carrying a `job` label, so Prometheus renames it to `exported_job`, which
every latency/error panel selects on) and `services-actuator` (the JVM panels select on
`job="services-actuator"`). Actuator scraping uses **pod-role** service discovery, not a
Service DNS name, so scaling a service to N replicas gives N distinct targets instead of a
round-robined ClusterIP that would silently corrupt the series.

### 5. Redeploying onto rebuilt images needs an explicit restart

Every locally-built image is tagged `:latest` with `imagePullPolicy: IfNotPresent`. Rebuild
one and the Deployment spec is byte-identical, so `kubectl apply` sees no change, creates
no ReplicaSet, and the `rollout status` waits that follow then report success against the
pods that were already running. `make build && make k8s-load && make k8s-up` looked like a
redeploy, deployed nothing, and said it worked — the cluster ran three-week-old images for
as long as nobody checked. `k8s-deploy.sh` now issues an explicit
`rollout restart deploy -l tier=erp` / `-l tier=ai` before those waits.

Selecting on `tier` rather than on the namespace is deliberate: postgres carries no `tier`
label and kafka is a StatefulSet, so neither is bounced to pick up a service rebuild. The
same reasoning covers ConfigMap edits, which `envFrom` reads only at container start and
which therefore restart nothing on their own either.

### 6. `ERP_DEPTH` must be pinned here too

`.env` insists that the ledger-depth factor be set in exactly one place per deployment, and
these manifests did not set it at all — so compose ran `full` while the cluster silently
ran the `thin` default. The two targets were not running the same system: the Phase-5
position and segment endpoints answered 501 on k8s only, which reads as a missing feature
rather than as a configuration difference. `ERP_DEPTH`, `ERP_PLANT`,
`ERP_STORAGE_LOCATION` and `ERP_DEFAULT_BIN` now live in `erp-config`. It remains an
**experimental factor**: re-baseline B1/B2/B4 before treating a full-depth run as
comparable to a thin-depth one.

## Verified on this cluster

- All 17 pods Ready, 0 restarts.
- Request classes A (`POST /api/orders`, 67 ms, no AI on the path), A'
  (`/api/orders/nl-lookup`), and B (`/api/v1/assist`) all succeed end-to-end.
- Traces stitch across ERP → AI. `trace_metrics.py` (B2), unchanged, reports
  **services/trace mean 5.2, depth mean 8.56 (max 10)** — the full A' hop path.
- Async arm (B6): submit → Kafka → rag-worker → rag-service → `assist.responses` → poll
  completes in ~4 s, including as the *first* request after a forced Kafka restart race.
- Prometheus: 7/7 actuator targets, 3/3 cAdvisor nodes, `exported_job` labels intact.
- At `ERP_DEPTH=full`: a goods movement posts, reverses (leaving both documents on the
  record), and a recount books its variance as a difference document — position and
  segments following each step. Batches create, take probe readings, and assess. All
  driven through the operations console, so through the gateway.

## Kafka trace propagation (fixed — applies to compose too)

The async arm is now **one connected trace**, rooted at api-gateway:

```
api-gateway  POST assist                        +   0ms
  llm-gateway  POST /v1/assist/async            +   7ms
    llm-gateway  assist.requests publish        +   9ms
      rag-worker   assist.requests process      +  16ms   <- crosses the broker
        rag-service  POST /query                +  35ms
          knowledge-service POST /search        +  53ms
          mock-llm     POST /v1/completions     +  61ms
        llm-gateway  assist.responses process   +2246ms
```

6 services, 21 spans. Queue residence is therefore derivable from the gap between
`assist.requests publish` and `assist.requests process`.

`ai/rag-worker/main.py` extracts and injects W3C context **by hand**, and
`opentelemetry-instrumentation-confluent-kafka` is deliberately **not** installed. Two
reasons, both non-obvious:

1. Its consumer wrapper attaches the producer's context as a span **link** and starts a
   NEW trace (`_create_new_consume_span(..., links=...)`), while the Java agent makes its
   Kafka consumer a **child**. That asymmetry splits the async path across two traces, and
   `trace_metrics.py` (B2) walks parent-child within a single trace — so hop counts, depth,
   and the broker wait all vanish from the async arm.
2. It declares `confluent-kafka >=1.8.2, <=2.4.0`. The worker pinned `2.5.*`, so
   `opentelemetry-bootstrap` skipped the package at build time **and**
   `opentelemetry-instrument`'s dependency check would have refused to load it at runtime —
   silently, with no error in the logs. That is why the gap went unnoticed.

Before restoring the auto-instrumentation, re-verify that an async request still yields a
single trace.
