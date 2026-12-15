# Metrics Addendum — Warehouse Platform

**Staging document.** Invariant #5: a metric row lands in `docs/metrics.md` before or with the
code that collects it. These rows are drafted here while this design is design-only; **move
each into `docs/metrics.md` as its phase ships, and delete it from here.** Same convention as
[docs/iot/metrics-addendum.md](../iot/metrics-addendum.md).

## Workload model extension

| Request class | Definition | Endpoint / trigger | Comparison semantics |
|---|---|---|---|
| **D0** (rule recommendation) | Operational or customer recommendation from a deterministic rule; no AI | `POST /api/v1/recommendations`, `REC_MODE=D0` | Absolute baseline for the advisory path |
| **D1** (AI recommendation) | Same inputs, same action space, resolved by a RAG decision over policy + live state | Same, `REC_MODE=D1` | **Directly comparable to D0** — the third instance of the A/A′, C0/C1 pairing |
| **E** (admin conversation) | Multi-turn, RBAC-scoped conversational read over live ERP + IoT state, with structured lookup alongside vector search | `POST /api/v1/admin/chat` | **Reported alone.** Never compared against B — different prompt-size regime, different retrieval modes, stateful |

D0/D1 proposes writes but does not perform them; approval is a separate Class-A-shaped write.
Keep the two apart in analysis or the D1 latency absorbs a human think-time distribution.

**Contamination control.** D0/D1 runs stay off the `SKU-9xx` partition while a Class-A or
Class-C baseline is in flight, for the reason given in `docs/iot/README.md §6`.

## New experimental factors

| Factor | Levels | Crossed into |
|---|---|---|
| `TRANSPORT` | `wifi_mqtt` · `ble_adv` · `ble_gatt` | B7, B8 |
| `RBAC_ENABLED` | `off` · `on` | B1, B6, B9 |
| `ERP_DEPTH` | `thin` · `full` | B1, B2, B4 (re-baseline) |
| `REC_MODE` | `D0` · `D1` | B10 |

## RQ1 — Architectural impact (additions)

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| ERP-depth cost | Class-A p50/p95 and hop count under `ERP_DEPTH=thin` vs `full` | k6 B1 + Tempo | Paired, ≥10 reps, Mann-Whitney + Cliff's delta |
| Transport hop/depth delta | Class-C unique services and trace depth per `TRANSPORT` level | `trace_metrics.py` | Median + max per level; the `ble_adv` root sits at Tier 1 by design ([ble-transport.md §4](ble-transport.md)) |
| Advisory-path hops | Unique `service.name` per trace, trigger → recommendation returned | `trace_metrics.py` | Median + max, D0 vs D1 |
| Coupling delta from the admin tier | AIS/ADS for llm-gateway with and without admin-bff + recommendation-service | Tempo service graph | Per-service table, 3 configurations |

## RQ2 — Scalability (additions)

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| Lock-serialised scaling efficiency | Throughput(n replicas of inventory-service) / (n × Throughput(1)) on the stock-write path | k6 B4 + `--scale` / HPA | Per replica count. Expected to flatten — that is the result, not a defect |
| Read-model projection lag | Kafka commit timestamp → row visible in `rm_*` | Consumer-side timestamp diff | p50, p95 per load level |
| Knowledge projection lag | ERP commit → chunk returned by `/search` | Projector span → search probe | p50, p95; the staleness bound on every RAG answer |
| Index growth rate | Chunks added per 1000 telemetry envelopes | knowledge-service `/health` | Must be ≈ 0 under steady state — a non-zero slope means raw telemetry is leaking into the index ([rbac-knowledge.md §3](rbac-knowledge.md)) |
| SSE fan-out cost | admin-bff CPU and RSS per 100 concurrent `/admin/stream` clients | Prometheus + cAdvisor | Per client count |

## RQ3 — Communication patterns (additions)

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| Context growth per turn | Prompt tokens at turn *n* of a Class-E conversation | `llm.input_tokens` span attribute | Mean per turn index, 1..5 |
| Turn-depth latency slope | Δ p95 latency per additional turn | k6 B9 + Tempo | Linear fit + CI |
| BLE capture rate | Envelopes received by `ble-bridge` / envelopes advertised | `seq` gap analysis at the bridge, against device-sim ground truth | Mean per session; **calibration constant for `IOT_BLE_CAPTURE`** |
| Backfill burst shape | Envelopes/s during GATT replay after an induced gap | bridge `/stats` time series | Peak, duration, area — compared against the WiFi reconnect burst |

## RQ4 — Emergent bottlenecks (additions)

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| Advisory-path failure semantics | D1 outcome distribution when the AI layer is killed, per `AI_FAILURE_MODE` | B5 protocol applied to B10 | Per mode; `fail_open` on an advisory path degrades to D0, which is a materially different consequence from `fail_open` on the C1 write path |
| Recommendation quality (ops) | Stockout-days and holding cost over a replayed demand horizon | `device-sim` forward-horizon replay | Paired D0 vs D1, ≥10 seeds |
| Recommendation quality (customer) | Precision@k, NDCG@k, catalogue coverage | Held-out order lines | Paired D0 vs D1 |
| Count-effort efficiency | Discrepancies found per cycle-count task issued | `physical_inventory_doc` outcomes | D0 (ABC only) vs D1 (ABC + sensor divergence) |
| ACL enforcement overhead | Δ `rag.retrieve` duration, `RBAC_ENABLED=on` vs `off` | Tempo, node span | Median + p95 |
| Permitted-corpus ratio | Chunks visible to role R / total chunks | knowledge-service instrumentation | Per role — explains any retrieval-quality difference between roles |
| Retrieval sufficiency under RBAC | Fraction of queries returning fewer than `top_k` permitted chunks | knowledge-service | Per role. A high value for one role means that role gets systematically worse answers |

## Correctness gates — not metrics

These block a phase's exit criterion. They are pass/fail and no performance result compensates
for a failure.

| Gate | Definition | Where |
|---|---|---|
| **Cross-role leakage rate = 0** | For every document class × role without the permission, content is unobtainable via `/search`, Class B, Class E over ≥3 turns, the async Kafka path, a cache-hit repeat, and an aggregation question | Adversarial suite in CI. Phase 6 exit |
| **Envelope indistinguishability** | `ble-bridge` output is byte-identical protocol-v1 JSON to `device-sim` output for the same readings | Golden-file test. Phase 9 exit |
| **v1c codec round-trip** | Firmware C++ encoder → bridge Python decoder → equality, over generated inputs | Property test, shared fixtures. Phase 9 exit |
| **Single AI choke point** | No service outside the AI layer declares a `RAG_URL` or a direct model URL | Build-time repository test. Continuous |
| **Two telemetry planes** | No product quantity (stock, readings, KPIs) appears in a Prometheus metric; no OTel span attribute is consumed as product data | Repository + scrape-target audit. Continuous |

## Statistical treatment

Unchanged: ≥10 repetitions, first 60 s discarded, randomized order, medians with 95 % bootstrap
CIs, Mann-Whitney U, Cliff's delta (`scripts/stats_compare.py`).

Two exceptions this design introduces:

- **Class E warm-up is per-conversation, not per-run.** Turn 1 of every session is a cold
  context. Discard turn 1 rather than the first 60 s, or the context-growth slope is measured
  against a contaminated origin.
- **BLE capture rate must be calibrated before, and re-checked after, every BLE-arm session.**
  It drifts with the RF environment, which is precisely the validity threat
  `docs/iot/README.md §6` already flags. Record it in the run manifest alongside
  `MOCK_LLM_P50_MS` and `fw_version`.

---

## Multimodal track — Classes C2/C3 (staged)

Design: [multimodal-agents.md](multimodal-agents.md). Promote each row into `docs/metrics.md`
when its arm is first measured; until then these are definitions, not results.

### Workload model extension

| Request class | Definition | Trigger | Comparison semantics |
|---|---|---|---|
| **C2** (small multimodal model) | The C1 discrepancy, resolved by perception-service: belief-free modality encoders, product-of-experts fusion, a belief-aware head. No LLM | `IOT_REQUEST_CLASS=C2`; llm-gateway routes by `request_class` | **Paired with C0 and C1** — same discrepancies, same oracle, same actuation |
| **C3** (cascade) | C2, escalating to C1's RAG path — as a bounded tool-using agent — when unsure (p < τ) or when two modalities conflict | `IOT_REQUEST_CLASS=C3` | Paired with C0–C2. Its cost is a curve over τ, never a single number |

### New experimental factors

| Factor | Levels | Crossed into |
|---|---|---|
| `IOT_MODALITIES` | `weight` · `weight,tof` · `weight,imu` · `weight,tof,imu,temp` | B7 (C2/C3) — the dead-sensor axis |
| `ESCALATION_TAU` | e.g. 0.5 · 0.8 · 0.9 · 0.95 · 0.99 | B7 (C3) |
| `TOOL_TRANSPORT` | `direct` · `mcp` | B7 (C3) — the protocol-cost contrast |
| `FUSION_PLACEMENT` | `core` · `edge` | B7 (C2/C3), B8 |
| `MSG_BUDGET_BYTES` | 12 · 16 · 20 · 36 · `raw` | B7 under `FUSION_PLACEMENT=edge` |
| LLM backend | `mock-llm` · `local-llm` | C3 only. **mock-llm C3 accuracy equals C2 by construction** (the scripted planner follows C2) — mock runs measure cost; accuracy needs local-llm |

### Metric rows

| Metric | Definition | Collection | Aggregation |
|---|---|---|---|
| **Decision accuracy (C0–C3)** | Share of scored decisions matching the oracle label | device-sim `/oracle/report` → `per_request_class`, one report per repetition | Per-rep accuracy; Mann-Whitney U + Cliff's δ across ≥10 reps per arm; pooled Wilson CI per arm (`erp-stats.compare_b7_reports`) |
| **Offline macro-F1** | Macro-F1 over ADJUST / FLAG_FOR_COUNT / IGNORE on held-out simulator seeds (test 201–202; never used for model selection) | `research/ml/evaluate.py` via `ml.cli evaluate` | Mean ± SD over ≥10 training seeds; always beside the C0 rule on the same samples and the majority baseline |
| **Escalation rate ε(τ)** | C3 decisions escalated / all C3 decisions | `erp_llm_gateway_cascade_decisions_total{escalated}` (Prometheus, increase over the measured window) | Per rep; a curve over τ, ≥10 reps per point |
| **Escalation cost** | LLM calls, tool calls and output tokens per escalated decision | `rag.agent.plan` / `rag.agent.tool` spans (count per C3 trace); `llm.output_tokens` span attribute | Median per rep; MWU + δ between τ levels |
| **MCP protocol overhead** | Tool-call latency under `TOOL_TRANSPORT=mcp` minus `direct` — same host, same tool implementation, protocol alone | `rag.agent.tool` span durations (attribute `rag.tool_transport`) | Per-call distributions; MWU + δ; report p50/p95 |
| **Decision latency (C0–C3)** | iot-ingest resolve span duration by `request_class` | Tempo via `scripts/trace_metrics.py` | p50/p95 per rep; MWU + δ across arms |
| **Bytes per decision** | Wire size of the fused belief on the edge uplink (packed binary equivalent) | Offline: `message_budget_curve` (`perception/codec.py`); live: fusion-agent `/stats` `wire_bytes / beliefs` | Macro-F1 vs bytes curve; per-rep mean bytes |
| **Dead-sensor degradation** | Accuracy / macro-F1 with tof, imu, or both masked | Offline: `dead_sensors` in the evaluation report; live: B7 under each `IOT_MODALITIES` level | Difference from the all-sensor arm; MWU + δ live |
| **Read-model lag** | Frames by which perception-service's read model trails the decision request | `perception.read_model_lag_frames` span attribute | Median and p95 per rep; a non-zero p95 means C2 decided on stale multimodal context |
| **Model footprint** | Parameters, int8 bytes, MACs, estimated ms per device | `research/ml/budget.py` (planning envelopes — not measurements) | Per model version. Replace estimates with on-device numbers once the ESP32-S3 rig exists, and say which a figure is |

### Invariant checks (CI)

| Check | Pass criterion | Where |
|---|---|---|
| **C1 body byte-identical** | The C1 decision request has exactly `query`, `mode`, `request_class` | `LlmGatewayAdvisorTest` |
| **Placement equivalence** | Unbudgeted, a decision from an edge-fused belief equals the core's decision from the same frames | `devices/edge/fusion-agent/tests` |
| **No runtime write tool** | No MCP server in `ai/` exposes a tool that writes ERP state | `ai/tools-mcp/tests` |
| **Two planes stay apart** | Nothing under `ai/` imports or mounts the observability MCP server | `research/tests/test_servers.py` |
| **No training framework at runtime** | No `ai/*` or `devices/*` requirements file names torch or tensorflow | `research/tests/test_servers.py` |
| **Paired episode stream** | Enabling extra modalities never perturbs the fleet RNG | `ai/device-sim/tests/test_modalities.py` |
