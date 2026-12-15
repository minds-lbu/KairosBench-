# Formal Metric Definitions (RQ1–RQ4)

This table is the spine of the methodology section. Every metric has a formal definition, a collection mechanism, and an aggregation rule, so no reviewer can call the measurement hand-wavy.

## Workload model (applies to all RQs)

| Request class | Definition | Endpoint | Comparison semantics |
|---|---|---|---|
| **A** (baseline) | ERP flow with no AI involvement | `POST /api/orders` | Absolute baseline |
| **A′** (AI replacement) | Same information goal as an existing flow, reached via the AI path | `POST /api/orders/nl-lookup` | Directly comparable to `GET /orders/{id}` — measures the *architectural tax* of AI substitution |
| **B** (AI augmentation) | Net-new capability with no non-AI equivalent | `POST /api/v1/assist` | Reported as *marginal cost*, never compared against Class A |

## RQ1 — Architectural impact

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| Service hops | Count of unique `resource.service.name` values per trace | Tempo traces via `scripts/trace_metrics.py` | Median + max per request class |
| Trace depth | Longest parent→child span chain per trace | Same | Median per request class |
| Critical path length | Root span duration (ms) | Same | Median, p95 |
| Runtime coupling (AIS/ADS) | Absolute Importance: # services calling S; Absolute Dependence: # services S calls — derived from the runtime call graph | Tempo service graph / trace edges | Per-service table, before vs after AI layer |
| Static coupling | Declared dependencies (compose env URLs, client beans) | Repository analysis | Adjacency matrix; report divergence from runtime graph |

### Collection change — LangGraph node spans (rag-service)

rag-service orchestrates RAG as a LangGraph `StateGraph` and emits one **INTERNAL** span
per node (`rag.retrieve`, `rag.generate`), tagged `request_class`, `rag.mode`, `rag.top_k`,
`rag.retrieved_count`, `llm.output_tokens`. Consequences for the metrics above — check
these before comparing against any run collected earlier:

| Metric | Effect | Why |
|---|---|---|
| Service hops | **unchanged** | The nodes call knowledge-service and the LLM over HTTP exactly as before; LangChain orchestrates the architecture, it does not absorb it. Verified: 5 services per AI trace, max 6, same as pre-LangGraph. |
| RPC count (RQ3) | **unchanged** | The node spans are INTERNAL, not CLIENT. Verified: 4 CLIENT spans per Class-B trace, as before. |
| Trace depth | **+1** | The node spans add one parent→child level (observed max 10 → 11). |
| Span count | **+2 per AI request** | One span per graph node. |

So depth and raw span counts are **not comparable with runs collected before the LangGraph
migration**; hops, RPC counts and latency are. Re-baseline B2 depth/span figures rather
than mixing them across the boundary.

The graph is deliberately **linear** (`retrieve → generate`). A self-correcting or
re-retrieving graph would make hop count and latency input-dependent, which would break the
comparability of B1/B4/B6 — do not add conditional re-retrieval without re-baselining.

## RQ2 — Scalability

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| Throughput | Successful requests/s at load level L ∈ {100, 500, 1000} VUs | k6 `b4_scalability.js` | Mean of steady-state window per L |
| Horizontal scaling efficiency | Throughput(n replicas) / (n × Throughput(1 replica)) | k6 + `docker compose up --scale` | Per replica count |
| Resource efficiency | CPU-seconds and peak RSS per 1000 successful requests | Prometheus (`process_cpu_seconds_total`, container metrics) | Per service, per load level |
| Saturation point | Lowest L at which p99 exceeds 5× its 100-VU value or error rate > 1% | k6 + Prometheus | Per architecture variant |

## RQ3 — Communication patterns

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| RPC count | Client-kind spans per trace | trace_metrics.py (span kind filter) | Median per request class |
| Sync:async ratio | HTTP client spans : Kafka producer spans per trace | Tempo span attributes | Ratio per architecture (A vs B in Benchmark 6) |
| Serialization overhead | Σ(client span − matching server span) durations per trace | Tempo | Median per hop, decomposed in the latency waterfall |
| Queue residence time | Kafka consumer span start − producer span end (same message) | Tempo (context propagation through Kafka headers) | Median, p95 under each load level |

## RQ4 — Emergent bottlenecks

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| Bottleneck location | Service with the largest share of critical-path time at saturation | Trace waterfall decomposition | Modal service per load level |
| Service saturation | Utilization = busy_time / wall_time per service (CPU + request concurrency) | Prometheus | Time series aligned to load stages |
| Queue growth | Kafka consumer lag (`kafka_consumergroup_lag`) and llm-gateway pending map size | Prometheus / actuator | Max + slope during burst |
| Failure propagation (B5) | # services whose error rate exceeds 1% within 60 s of AI-layer kill | Prometheus error-rate panels + chaos timestamps | Count per failure mode (fail_open vs fail_closed) |
| Recovery time | Time from service restart to error rate < 1% and p95 within 1.5× pre-fault | Prometheus | Median across ≥ 5 repetitions |

## Latency definitions for LLM responses

- **Time-to-first-byte (TTFB)** and **time-to-complete (TTC)** are reported separately for any streaming path; sync/non-streaming paths report TTC only.
- Async (Benchmark 6) reports three numbers: *submit latency* (POST → 202), *completion latency* (POST → result available), and *poll overhead* (extra requests generated per completion).

## Statistical treatment

≥ 10 repetitions per configuration; first 60 s of every run discarded as warm-up; run order randomized. Report medians with 95% bootstrap CIs. Significance: Mann-Whitney U (two-sided). Effect size: Cliff's delta with the standard |d| thresholds (0.147 / 0.33 / 0.474). Implemented in `scripts/stats_compare.py`.
