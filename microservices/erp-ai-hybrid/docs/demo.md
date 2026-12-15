# Demo script — AI-Hybrid Microservices Testbed on Kubernetes

A ~20 minute walkthrough. The thesis to land, in order:

1. It is a **microservices architecture** first; AI is an *architectural extension*.
2. The AI layer is a **first-class citizen** — its own namespace, its own failure
   semantics, reached through exactly one choke point.
3. Observability is the **measurement instrument**, not a feature of the system.
4. The headline experiment is **sync vs event-driven AI** (Benchmark 6).
5. The same choke point carries the **multimodal track**: a 36k-parameter model (C2) that
   escalates to a tool-using LLM agent over MCP (C3) only when it is unsure (§6).

Every command below is copy-pasteable. The section-1 commands are Kubernetes-only; from §2
on, everything goes through the gateway on `localhost:8080`, so it runs unchanged on
either stack.

> **Last full run: 2026-11-25, on Docker Compose** (the kind cluster was being rebuilt that
> day). Numbers marked *(compose, 2026-11-25)* come from that run; unmarked numbers are
> from the earlier Kubernetes run. Both are single demo observations, not measurements:
> the paper's numbers come from the benchmark targets and their ≥10-rep protocol.

---

## 0. Setup (do this BEFORE the audience is watching)

The image build and load take several minutes — get them done in advance.

```bash
make build          # builds the 12 service images
make down           # compose must be down: it holds ports 8080/3000/9090/3200
make k8s-load       # side-load images into the cluster nodes (no registry)
make k8s-up         # apply manifests, wait for rollouts
```

Then, in a **terminal you leave running**:

```bash
make k8s-forward    # maps the cluster onto localhost:8080 / :3000 / :9090 / :3200
```

And seed reference data:

```bash
make k8s-seed
```

Sanity check — everything Running, nothing restarting:

```bash
make k8s-status
```

Have these tabs open: Grafana <http://localhost:3000> (anonymous admin, no login) and
the "ERP AI-Hybrid" dashboard folder.

`make build` also builds the two multimodal images (perception-service, tools-mcp), and
`make k8s-load` / `make k8s-up` load and deploy them, so the cluster runs **20 pods**: the
18 below plus those two (`k8s/ai-services/20-multimodal.yaml`).

### 0b. Or: the same demo on Docker Compose

Use this when there is no cluster, and for §6.3 (the IoT closed loop), which only exists on
Compose. Put the factors in `.env`, never inline (docs/manual.md §6.3):

```bash
# .env:  LLM_URL=http://mock-llm:8003          (the controlled baseline used below)
#        IOT_MODALITIES=weight,tof,imu,temp    (C2 needs more than the load cell)
make build
docker compose --profile multimodal up -d      # = make up-multimodal; includes the IoT tier
make seed                                      # also stocks the IoT shelves SKU-900/901
```

Run `make seed` **after** device-sim is up (or re-run it): it stocks the simulator's shelves
in inventory-service and resets the simulator to match. Compose is heavy, about 27
containers including Ollama and cAdvisor. On a busy Docker VM, bring it up in groups
(infrastructure, ERP core, AI layer, IoT) with `--no-deps`, and leave
`ollama`/`local-llm`/`cadvisor` out when you are on mock-llm.

---

## 1. The shape of the system (2 min)

Lead with the namespaces — this *is* the architecture argument.

```bash
kubectl get pods -n microservice
kubectl get pods -n ai-services
kubectl get pods -n observability
```

Talking points:

- **`microservice`** — the ERP core: gateway, auth, customer, product, inventory, order,
  plus Postgres and Kafka. Ordinary Spring Boot microservices.
- **`ai-services`** — the AI layer as a *peer tier*, not a library inside a service:
  rag-service, knowledge-service, rag-worker, and the LLM backend.
- **`observability`** — the instrument. It measures the system; it is not part of it.

**The single AI choke point.** All ERP→AI traffic goes through `llm-gateway`, and nothing
else in the ERP namespace even knows the AI layer's address:

```bash
# Only llm-gateway holds RAG_URL — it is not in the shared erp-config.
kubectl -n microservice get configmap llm-gateway-config -o jsonpath='{.data.RAG_URL}{"\n"}'
kubectl -n microservice get configmap erp-config -o yaml | grep -c RAG_URL   # -> 0
```

That is enforced structurally (`k8s/30-networkpolicies.yaml` only permits pods labelled
`ai-egress=true` into `ai-services`). Say plainly that on this kind cluster the default CNI
does not *enforce* NetworkPolicy — it is enforced on any Calico/Cilium cluster; here the
config isolation is the honest claim.

---

## 2. The three request classes (6 min)

This is the core of the experimental design. Get a token first:

```bash
TOKEN=$(curl -s -X POST http://localhost:8080/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"erp-admin","password":"erp-admin-pw"}' | python -c 'import sys,json;print(json.load(sys.stdin)["token"])')
```

### Class A — baseline ERP, no AI on the path

```bash
time curl -s -X POST http://localhost:8080/api/orders \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"customerId":1,"sku":"SKU-100","quantity":2}' | python -m json.tool
```

Returns a confirmed order in **~70 ms** (75–99 ms, median 78, *(compose, 2026-11-25)*). It is a real multi-hop saga — customer credit
check → product quote → stock reservation → persist. Stress that **no AI call touches this
path**; it is the control.

### Class A′ — AI *replacement* (same information goal, via the AI path)

```bash
time curl -s -X POST http://localhost:8080/api/orders/nl-lookup \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"query":"what is the status of order 1?"}' | python -m json.tool
```

**~2.2 s** (2.2 s *(compose, 2026-11-25)*). Same answer a plain `GET /orders/1` would give — but obtained by sending a
natural-language question through the AI layer. This is the honest comparison: A′ vs the
REST equivalent, *not* A′ vs A.

### Class B — AI *augmentation* (net-new capability)

```bash
time curl -s -X POST http://localhost:8080/api/v1/assist \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"query":"what is the returns policy for damaged goods?"}' | python -m json.tool
```

**~2.5 s** (3.3 s *(compose, 2026-11-25)*, n=1; the lognormal tail is the point), and note the `sources` array — real retrieval over the ERP policy corpus
(`returns-policy.md`, `shipping-policy.md`, …). There is no non-AI equivalent, which is
exactly why **B must never be benchmarked against A**.

> The LLM here is `mock-llm`: a deterministic extractor with a *lognormal* latency model
> (p50 800 ms, σ 0.6). That is a methodology feature, not a shortcut — it makes latency
> reproducible and tunable. The heavy tail you see is the point. A real self-hosted LLM
> (Ollama) is one config flip away; see `docs/k8s.md`.

---

## 3. Observability as the instrument (5 min)

### The trace is the evidence

Open Grafana → Explore → **Tempo** → search by service `api-gateway`, open a Class A′ trace.
Walk the waterfall: `api-gateway → order-service → llm-gateway → rag-service →
knowledge-service + mock-llm → back to order-service`.

Then quantify it — this is Benchmark 2, straight from the traces:

```bash
python scripts/trace_metrics.py --tempo http://localhost:3200 \
    --service api-gateway --limit 40 --out benchmarks/results/demo_b2.csv
```

Observed on this cluster:

```
      services: mean=5.20 median=5.00 max=6
         spans: mean=30.72 median=24.00 max=53
         depth: mean=8.56 median=8.00 max=10
critical_path_ms: mean=1633.87 median=2162.21
```

The line to say out loud: **adding AI as a first-class tier costs ~8 hops of dependency
depth, and the traces let us state that as a number rather than an opinion.**

### The dashboard

Grafana → "ERP AI-Hybrid" folder → overview dashboard. Point at:

- p95 latency **per request class** (A vs A′ vs B on the same axes)
- error rate per service
- circuit-breaker state for the `rag` breaker
- CPU/memory per container (from the kubelet's cAdvisor)

Worth one sentence: probe and scrape traffic is filtered out of the telemetry at the
collector, so these panels show the system under study and not the instrument observing
itself.

---

## 4. The headline experiment: sync vs event-driven AI (4 min)

Same RAG pipeline, same request class. **Only the communication pattern changes.**

### Sync (Architecture A) — the caller waits

Already shown above: `POST /api/v1/assist` blocks for ~2.5 s.

### Async (Architecture B) — submit and poll, over Kafka

```bash
RID=$(curl -s -X POST http://localhost:8080/api/v1/assist/async \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"query":"what is the returns policy?"}' | python -c 'import sys,json;print(json.load(sys.stdin)["requestId"])')
echo "accepted immediately: $RID"

# poll until it lands
until curl -s "http://localhost:8080/api/v1/assist/async/$RID" \
  -H "Authorization: Bearer $TOKEN" | grep -qv PENDING; do sleep 1; done
curl -s "http://localhost:8080/api/v1/assist/async/$RID" -H "Authorization: Bearer $TOKEN" | python -m json.tool
```

The submit returns in **milliseconds**; the work completes in the background in ~2–4 s
(2.7–2.8 s of polling *(compose, 2026-11-25)*, including the **first** request on a fresh
broker; see the note at the end of this section).
`llm-gateway` publishes to `assist.requests`, `rag-worker` consumes it, drives *the same*
rag-service pipeline, and publishes to `assist.responses`.

**The money shot — the trace crosses the broker.** Find the trace in Tempo (search service
`rag-worker`) and show that it is *one* trace, rooted at api-gateway:

```
api-gateway  POST assist                    +   0ms
  llm-gateway  assist.requests publish      +   9ms
    rag-worker   assist.requests process    +  16ms   <- crosses Kafka
      rag-service → knowledge + mock-llm    +  35ms
      llm-gateway  assist.responses process +2246ms
```

6 services, 21 spans, one connected graph. This is what makes **queue-residence time**
measurable — the gap between `assist.requests publish` and `assist.requests process`. Note
that this required propagating W3C trace context by hand across Kafka (see `docs/k8s.md`);
the off-the-shelf Python instrumentation would have split it into two traces and the broker
hop would have been invisible.

> **The first async request on a fresh stack used to be lost.** rag-worker subscribes before
> the gateway's first publish creates `assist.requests`. With `auto.offset.reset=latest` the
> group then joined *after* offset 0, and that request stayed `PENDING` forever (the same race
> applies to llm-gateway on `assist.responses`). Both consumers now start from `earliest`,
> which only applies while a group has no committed offset, so restarts still resume from
> their commit. Verified 2026-11-25 by recreating Kafka and sending the first request: it
> completed in 2.8 s, and group `rag-worker` sat at offset 3/3 with lag 0.

The real runs:

```bash
make bench-b6-sync
make bench-b6-async
python scripts/stats_compare.py benchmarks/results/b6_sync.csv \
       benchmarks/results/b6_async.csv --column latency_ms
```

---

## 5. Failure semantics: the AI layer as a first-class citizen (3 min)

The question a reviewer will ask: *when the AI dies, does the ERP die?* That is a design
choice, and it is configurable — which is the whole argument for the choke point.

Kill the AI layer, under load, and watch the ERP:

```bash
kubectl -n ai-services scale deploy/rag-service --replicas=0
```

Now, with `AI_FAILURE_MODE=fail_open` (the default):

```bash
# Class B degrades — but does NOT fail.
curl -s -X POST http://localhost:8080/api/v1/assist \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"query":"returns policy?"}' -w '\nHTTP %{http_code}\n'
```

Expect (this is the interesting bit — don't skip past it):

```json
{"reason":"ResourceAccessException","sources":[],"answer":"","degraded":true}
HTTP 200
```

**200, not 503.** With the AI layer entirely gone, the request still succeeds and is
explicitly flagged `degraded:true`. That is fail-open: the AI is treated as an enhancement
whose absence is survivable, and the caller is told so rather than being handed an error.

```bash
# And Class A — the ERP core — is completely untouched.
curl -s -X POST http://localhost:8080/api/orders \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"customerId":1,"sku":"SKU-200","quantity":1}' -w '\nHTTP %{http_code}\n'
```

→ a confirmed order, `HTTP 200`. The AI tier is down and the business keeps trading. That
is the payoff of the choke point: the blast radius of an AI failure is a config decision,
not an emergent accident.

Observed *(compose, 2026-11-25)*, with rag-service stopped:

| | `fail_open` | `fail_closed` |
|---|---|---|
| Class B | 200, `degraded:true` | 503 |
| Class A | 200, 81 ms | 200, 90 ms |
| Class C3 (escalating) | 200, **C2's answer kept**, `escalation:"failed"` | 503 |

C3 is the interesting row. Under fail_open, losing the LLM tier costs C3 its escalation, not
its decision: the small model's answer stands, and the response says so.

Show the Resilience4j breaker opening on the Grafana panel. Then flip the semantics and
show the contrast — **the contrast is the finding, not either mode alone**:

```bash
kubectl -n microservice set env deploy/llm-gateway AI_FAILURE_MODE=fail_closed
kubectl -n microservice rollout status deploy/llm-gateway
```

Restore:

```bash
kubectl -n ai-services scale deploy/rag-service --replicas=1
kubectl -n microservice set env deploy/llm-gateway AI_FAILURE_MODE=fail_open
```

---

## 6. The multimodal track: C2 and C3 (5 min)

Design: [docs/design/multimodal-agents.md](design/multimodal-agents.md). The thesis to land:
**a small model handles the clear cases, and the expensive LLM agent is called only on the
hard ones**, through the same choke point and with the same failure semantics.

| class | what decides | where |
|---|---|---|
| C0 | a deterministic rule | iot-ingest |
| C1 | the RAG pipeline (LLM) | rag-service |
| **C2** | a 36k-parameter fusion model over weight, ToF, IMU and temperature (numpy, no GPU) | perception-service |
| **C3** | C2, escalating to a bounded LangGraph agent with MCP tools when C2's confidence p < τ (0.8) or its sensors disagree | perception-service → rag-service → tools over MCP |

C2/C3 are machine requests (iot-ingest sends them), but they enter llm-gateway like any other
assist call, so you can send them by hand through the gateway. `context` is what iot-ingest
attaches: the ERP's belief, the observed units, and the recent history.

### 6.1 C2: the clear case, decided locally

```bash
curl -s -X POST http://localhost:8080/api/v1/assist \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"query":"IGNORE, ADJUST or FLAG_FOR_COUNT?","mode":"answer","request_class":"C2",
       "context":{"sku":"SKU-100","believed_units":20,"observed_units":18,"delta_units":-2,
                  "recent_observations":[20,20,20,20,20,20,20,20,20,20,20,20,18,18,18,18],
                  "persisted_ms":3000}}' | python -m json.tool
```

*(compose, 2026-11-25)*: `"action": "ADJUST"`, `confidence` 0.89, `escalate: false`, about
**20–30 ms** end to end. `share` says which sensor carried the decision. Here it reads
`frames_source: "request_history"` and `weight 100%`, because SKU-100 has no live sensors.
For a SKU-9xx shelf with device-sim running, the read model supplies every modality instead.

### 6.2 C3: the hard case, escalated over MCP

Same request with `request_class` `C3`, and a slow drift instead of a clean step:

```bash
curl -s -X POST http://localhost:8080/api/v1/assist \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"query":"IGNORE, ADJUST or FLAG_FOR_COUNT?","mode":"answer","request_class":"C3",
       "context":{"sku":"SKU-100","believed_units":20,"observed_units":18.6,"delta_units":-1.4,
                  "recent_observations":[20,20,19.9,19.8,19.7,19.6,19.5,19.4,19.3,19.2,19.1,19.0,18.9,18.8,18.7,18.6],
                  "persisted_ms":600000}}' | python -m json.tool
```

C2 is unsure (p = 0.62 < τ), so llm-gateway escalates. *(compose, 2026-11-25)*: **about
5–6 s**, `agent.tool_calls: 2`, `llm_calls: 3`, `transport: "mcp"`. The `steps` array shows
what the agent asked for: `explain` (perception-mcp) and `search_policy` (knowledge-mcp).
With mock-llm the plan is scripted and the final answer follows C2's proposal, so this run
demonstrates the **path and its cost**, not escalation accuracy. Accuracy needs local-llm.

Send the same body as `C2` and it is answered locally in about 20 ms with `escalate: true,
reason: low_confidence`: C2 flags its doubt but never calls the LLM. C2/C3 on the async
path are refused (`400 "C2 is sync-only (machine write class)"`), because a stock write must
not wait in a queue.

**The trace.** In Tempo, run the TraceQL query `{name="rag.agent.plan"}`. It is one trace
across 7 services, rooted at api-gateway *(compose, 2026-11-25)*:

```
api-gateway         POST assist                          +    0 ms  4932 ms
  llm-gateway         POST /v1/assist                    +    4 ms
    perception-service  POST /v1/decide                  +    9 ms     3 ms   <- C2
    rag-service         POST /query  (mode=escalate)     +   15 ms  4910 ms
      rag.agent.plan    -> mock-llm                      +   21 ms  1581 ms
      rag.agent.tool    -> perception-service  explain   + 1606 ms     9 ms   <- MCP
      rag.agent.plan    -> mock-llm                      + 1616 ms  1696 ms
      rag.agent.tool    -> tools-mcp  search_policy      + 3312 ms     8 ms   <- MCP
                             -> knowledge-service /search
      rag.agent.plan    -> mock-llm                      + 3321 ms  1602 ms
```

The line to say: **the small model costs 3 ms and each tool about 10 ms; the cost of
escalating is the LLM, called three times.** The cascade is designed around that ratio.

**The counter.** In Prometheus:

```
sum by (escalated, reason, llm_failed) (erp_llm_gateway_cascade_decisions_total)
```

This gives the escalation rate ε directly. `TOOL_TRANSPORT=direct` serves the same tools
over plain REST from the same processes, so MCP's overhead is a measurable A/B factor rather
than an opinion.

### 6.3 The closed loop on the IoT tier (Compose only)

device-sim drives simulated shelves (SKU-900, SKU-901) and knows the ground truth; iot-ingest
detects discrepancies and resolves them as C0/C1/C2/C3 decisions; the oracle scores them.

```bash
make seed                                   # stocks SKU-900/901 and resets the simulator
IOT_REQUEST_CLASS=C2 docker compose up -d iot-ingest
curl -s -X POST http://localhost:8005/oracle/reset
sleep 150
make iot-report                             # decisions, accuracy, Wilson CI, confusion
```

One 150 s window per arm *(compose, 2026-11-25, default device-sim settings; n is tiny)*:

| arm | decisions | correct | accuracy | 95% Wilson CI |
|---|---|---|---|---|
| C0 rule | 19 | 8 | 0.42 | 0.23–0.64 |
| C2, fusion in the core | 8 | 4 | 0.50 | 0.22–0.78 |
| C2, fusion on the edge (`make up-edge-fusion`) | 20 | 11 | 0.55 | 0.34–0.74 |

Say plainly what this shows and what it does not. It shows the loop working end to end on
all the sensors (the edge arm received 326 fused beliefs). It does **not** rank the arms:
the intervals overlap almost completely. It also shows a gap worth investigating. Offline,
on held-out simulator seeds, C2 scored 0.99, but the live default device-sim settings differ
from the training scenario (for example a 4 s scan delay, against 10–120 s in training).
Claims need `make bench-b7-c2` / `make bench-b7-c3` at ≥10 reps.

## 7. Scale (optional, 2 min)

The AI tier scales independently of the ERP tier — the payoff of making it a peer namespace
rather than a library:

```bash
kubectl -n ai-services scale deploy/rag-service --replicas=3
kubectl -n ai-services get pods -l app=rag-service
```

Prometheus discovers each pod individually (pod-role service discovery, not a round-robined
ClusterIP), so the per-replica series stay correct as you scale.

```bash
kubectl -n ai-services scale deploy/rag-service --replicas=1   # put it back
```

---

## Teardown

```bash
make k8s-down       # deletes all three namespaces
```

---

## If something goes wrong mid-demo

| symptom | cause | fix |
|---|---|---|
| `curl: connection refused` on :8080 | port-forward died (it dies if a pod restarts) | re-run `make k8s-forward` |
| Pods `ErrImagePull` | images not on the nodes | `make k8s-load` |
| `make k8s-forward` says port in use | the compose stack is still up | `make down` |
| Async request stuck `PENDING` | rag-worker started before Kafka | `kubectl -n ai-services rollout restart deploy/rag-worker` |
| Class B answers look off-topic | expected — embeddings are hashing-BoW by design | don't "fix" it live; it is a deliberate dependency-free choice |
| `make iot-report` shows 0 decisions | the IoT shelves have no stock row, so iot-ingest skips detection without logging it | `make seed`: it now stocks SKU-900/901 and resets the simulator |
| edge-agent `/stats` shows only `duplicates` climbing | a device-sim image from before 2026-11-25 restarted `seq` at 0 on `/oracle/reset` | rebuild device-sim; seq now keeps climbing across resets. A *restarted* device-sim still starts at 0, so restart edge-agent and perception-service with it |
| `Bind for 0.0.0.0:9092 failed: port is already allocated` (compose) | another project's Kafka holds 9092 | stop it, or add an override file with `ports: !reset []` for `kafka`; nothing on the host needs that port |
| HTTP 500 on `/api/v1/...` right after recreating llm-gateway (compose) | api-gateway still holds connections to the old container | `docker restart erp-ai-hybrid-api-gateway-1` |
| C2/C3 come back `degraded` | perception-service is not running (it is behind the `multimodal` profile) | `make up-multimodal`, or check the `20-multimodal.yaml` pods |

## Numbers to have in your pocket

| thing | value |
|---|---|
| Class A (no AI) | ~70 ms |
| Class A′ (AI replacement) | ~2.2 s |
| Class B (AI augmentation) | ~2.5 s |
| Services per trace (B2) | mean 5.2, max 6 |
| Trace depth (B2) | mean 8.56, max 10 |
| Async trace | 6 services, 21 spans, one trace across Kafka |
| Pods | 18 across 3 namespaces (20 with the multimodal pair) |
| mock-llm latency model | lognormal, p50 800 ms, σ 0.6 |
| C2 decision | ~20–30 ms end to end, 3 ms inside perception-service *(compose)* |
| C3 escalation (mock-llm) | ~5–6 s: 3 LLM calls, 2 MCP tool calls at ~10 ms each *(compose)* |
| C3 trace | 7 services, 50 spans, one trace *(compose)* |
| C2 model | 35,783 params, version 97d3a922fce7, τ = 0.8 |
