# Multimodal Agents and MCP — Classes C2/C3

**Status (2026-11-21): M1–M3 built and tested; M4 software built, firmware hardware-blocked;
M5 blocked on Phase 6/7. No measured B7 run of C2/C3 yet.** This is a separate research
track from the KairosBench campaigns: the IoT tier is out of scope there (supervisor's
decision, 2026-08-13), and nothing here touches `scripts/kb_campaign.py`.

Research aim: principled, efficient multimodal learning under resource constraints —
combining sensor signals through minimal representations, without large models. This
design states that aim as architecture and makes it measurable inside the testbed:

- **C2** — the C1 discrepancy, decided by a ~36k-parameter multimodal fusion model.
- **C3** — C2, escalating to an LLM agent only when it is unsure or its sensors disagree.

Both are scored by the same oracle as C0/C1, on the same discrepancies, through the same
actuation path. The question becomes a paired comparison: what does the LLM buy over a
tiny model, at what cost, and how much of the LLM is needed once the tiny model takes the
easy cases?

## 1. Two planes that never share tools

The repo already separates the product plane from the measurement plane (design README
§4: *two telemetry planes never merge*). Agents and MCP follow the same line:

| Plane | Agents | MCP servers | Must never |
|---|---|---|---|
| **Runtime** (product) | modality agents (device), fusion agent (edge or core), one LLM escalation agent (core) | perception-mcp, erp-read-mcp, knowledge-mcp | read Prometheus/Tempo; write ERP state |
| **Research** (instrument) | Claude Code subagents: data, trainer, bench, analyst | devicesim, experiments, models, bench, stats, observability | run in a runtime image; train during a measured run |

## 2. Runtime plane

```
Tier 0  ESP32-S3   modality agents: [weight] [imu] [tof] (+ temp)      ← firmware step, M4
                   today: device-sim emits the same streams (IOT_MODALITIES)
                     │ MQTT (protocol v1 + optional streams, device-protocol.md §6)
Tier 1  Pi         edge-agent: dedupe → triage (UNCHANGED)
                   fusion-agent (profile edge-fusion): belief-free encoders + PoE +
                   conflict test → budgeted fused belief → perception-service
                     │
Tier 2  Core       iot-ingest ─▶ telemetry.raw ─▶ perception-service read model
                   iot-ingest ─(discrepancy, request_class)─▶ llm-gateway
                       C1 → rag-service (linear graph, unchanged)
                       C2 → perception-service /v1/decide
                       C3 → perception-service; if escalate → rag-service mode=escalate
                              escalation graph: plan ⇄ act (≤ N tool calls)
                              tools via MCP or REST: perception-mcp · erp-read-mcp · knowledge-mcp
                   iot-ingest posts the action (agents propose, the ERP disposes)
```

### Components

| Component | Where | What | Tests |
|---|---|---|---|
| `ai/device-sim/modalities.py` | harness | ToF, IMU, temperature streams + bump and drift/creep confounders; own RNG | 17 |
| `ai/device-sim/scenarios.py` | harness | labelled-dataset generator: the live loop in simulated time, the oracle's labels | 17 |
| `ai/perception-service` | AI layer, :8009, profile `multimodal` | features (shared with training), numpy inference, PoE, conflict test, escalation policy, read model, `/v1/decide`, perception-mcp at `/mcp`, REST tool twin | 66 |
| `ai/tools-mcp` | AI layer, :8010, profile `multimodal` | erp-read-mcp (`/erp/mcp`), knowledge-mcp (`/knowledge/mcp`), REST twin; read-only | 6 |
| `ai/rag-service/escalation.py` | AI layer | second LangGraph graph: bounded plan ⇄ act agent; `tool_adapters.py`: direct + MCP transports | 14 new |
| `ai/mock-llm/plan.py` | AI layer | deterministic scripted planner (`MOCK_PLAN`), lognormal latency per step | 6 new |
| `ai/local-llm/planning.py` | AI layer | real planner: JSON tool call or final decision, strict parsing | 6 new |
| `services/llm-gateway` | choke point | `DecisionRoute` (C2 → perception, C3 → cascade), `PerceptionPort` + own breaker, cascade failure semantics, `cascade_decisions` counter; C2/C3 refused on async | 11 new |
| `services/iot-ingest` | ERP | `RequestClass` C2/C3; structured `context` for C2/C3 only — **C1 body byte-identical** | 10 new |
| `services/inventory-service` | ERP | `SourceClass` C2/C3 (appended) | — |
| `devices/edge/fusion-agent` | Tier 1, :8011, profile `edge-fusion` | edge placement of the sensing half; budgeted uplink | 4 |
| `research/` | research plane | training, evaluation, budget, sweeps, IMU TFLite, six MCP servers, four subagents | 25 |

### Mechanisms (each pinned by a test)

1. **Sensing is belief-free; belief enters at the decision.** Encoder channels are relative
   to the window start and never see the ledger; the ERP's belief enters only through five
   context scalars at the head. That is what lets an encoder run on the node or the Pi.
   (The first version computed channels against the ledger — which would have made edge
   placement impossible. It was changed before anything depended on it.)
2. **Messages are Gaussian beliefs; fusion is a sum.** Product of experts over present
   modalities plus an N(0, I) prior: precisions add. Associative and order-independent, so
   it fuses as a tree or across partitions. Duplicates would count twice — the read model
   and the fusion agent drop them by `seq`.
3. **Escalate on conflict, not only on doubt.** Two confident, contradictory experts fuse
   into a confident compromise. A pairwise Mahalanobis test on the per-modality posteriors
   escalates it; the threshold is calibrated empirically (99th percentile on agreeing
   validation data, stored in the model card) instead of assuming χ².
4. **A cascade with one knob.** τ is set; ε(τ) is measured. LLM cost grows with ε × decision
   rate, not with fleet size.
5. **Agents propose, the ERP disposes.** No runtime MCP server has a write tool. The agent's
   final answer is the proposal; iot-ingest posts it through the existing actuation path.
6. **Versioned latents.** Every edge belief carries the encoder version; a mismatch is
   rejected (`edge_belief_rejected: encoder_version_mismatch`), because latents from
   different training runs live in different spaces.
7. **Placement changes where, not what.** Unbudgeted, a decision from an edge-fused belief
   equals the core's decision from the same frames.

### Failure semantics (unchanged policy, applied per tier)

| Case | fail_open | fail_closed |
|---|---|---|
| C2, perception down | degraded → iot-ingest falls back to C0 | 503 → nothing written |
| C3, perception down | as C2 (nothing escalates) | as C2 |
| C3 escalated, LLM down | **C2's answer**, `escalation: failed` | 503 |

Verified end to end against the real Spring gateway with rag-service absent.

## 3. MCP

MCP is agent-to-tool, not agent-to-agent: agents exchange beliefs over MQTT/Kafka/HTTP on
the data plane; only the LLM escalation agent uses MCP, and only at escalation rate.

| Server | Host | Tools | Effect |
|---|---|---|---|
| perception-mcp | perception-service `/mcp` | `explain`, `history`, `request_modality` | `request_modality` wakes a sensor ≤10 s, rate-limited; no ERP effect |
| erp-read-mcp | tools-mcp `/erp/mcp` | `get_stock`, `get_ledger` | none; size-bounded |
| knowledge-mcp | tools-mcp `/knowledge/mcp` | `search_policy` | none |

**Protocol cost is measurable.** Every tool host serves each tool twice from one
implementation — MCP (stateless Streamable HTTP, JSON responses) and REST
(`/v1/tools/<name>`). `TOOL_TRANSPORT=direct|mcp` therefore varies the protocol alone:
same host, same hop count, same server work.

**rag-service speaks MCP without the SDK.** Its dependencies are pinned exactly because it
is measured; the MCP SDK requires opentelemetry-api ≥ 1.28 and would move the pipeline's
instrumentation. Its client sends JSON-RPC `tools/call` directly; stateless servers need
no per-request handshake. The new services (perception-service, tools-mcp) use the SDK
(`mcp>=2.3,<3`, where FastMCP is now `MCPServer`) with OTel 0.49b0/1.28.0 — new, so no
baseline moves.

**RBAC.** tools-mcp forwards the principal as `X-ERP-Principal`. Enforcement is Phase 6;
until then it is attribution only, and the C-class principal is iot-ingest's machine
principal. Add the C3 tool path to the Phase-6 zero-leak suite.

## 4. Research plane

Six MCP servers (`research/servers/`, registered in `.mcp.json`, stdio) and four subagents
(`research/agents/`; `make research-agents` installs them into the gitignored `.claude/`):

| Subagent | Servers | Fences |
|---|---|---|
| data-agent | erp-devicesim | oracle labels only; disjoint seeds (train 1–8, val 101–102, test 201–202) |
| trainer-agent | erp-experiments, erp-models | ≥10 seeds per claim; `publish_model` dry-runs unless `confirm=true`; training refuses while the bench lock is held |
| bench-agent | erp-bench | `run_b7` needs `confirm=true`; dirty tree refused without a stated reason (diff SHA-256 recorded); exclusive bench lock; research k8s Jobs suspended for the run |
| analyst-agent | erp-stats, erp-observability | ≥10 reps, MWU + Cliff's δ, Wilson CIs; every metric needs a metrics row; observability is research-plane only |

Agents orchestrate, processes compute: training runs and sweeps are separate processes or
k8s Jobs (`ml/sweep.py`, `k8s/optional/research.yaml`); the agent count never grows with
the sweep.

## 5. Request classes and factors

See [metrics-addendum.md § Multimodal track](metrics-addendum.md#multimodal-track--classes-c2c3-staged)
for the class definitions, the six factors, the metric rows and the CI checks.

## 6. Invariant impact

| Invariant | Impact | How it holds |
|---|---|---|
| #1 request classes | additive (C2, C3) | no agent on Class A; existing classes route exactly as before (`existing_classes_never_touch_the_perception_tier`) |
| #2 single choke point | at risk | C2/C3 reached only via llm-gateway; NetworkPolicy admits only the `ai-egress` pod; MCP servers are called only from inside the AI layer. Edge placement keeps the decision at the core — the edge only ships beliefs |
| #3 mock-llm determinism | at risk | scripted `plan` mode from `MOCK_PLAN`, lognormal latency per step; existing modes untouched (tests) |
| #4 sync/async share one pipeline | at risk | escalation is a second graph in rag-service; the worker forwards its fields; C2/C3 are refused on the async path rather than silently run as C1 |
| #5 metrics first | new rows | staged in metrics-addendum.md |
| #6 statistics | unchanged | stats-mcp warns below 10 reps |
| Two planes never merge | high risk | observability-mcp lives in `research/`; a test fails if anything under `ai/` references it |
| Baseline continuity | at risk | new services behind compose profiles; device-sim and iot-ingest defaults byte-identical; extra modalities use their own RNG |
| inventory schema | note | `SourceClass` gained C2/C3. Hibernate builds the enum CHECK constraint on a fresh schema and `ddl-auto=update` never alters it: recreate the DB volume before a C2/C3 run under `IOT_ACTUATION_MODE=document` |

## 7. Scaling

| Component | Grows with | Scales by | Limit |
|---|---|---|---|
| modality agents | sensors | on-device | ESP32-S3 RAM/flash (budget.py: 36k params, ~36 KB int8, ~0.5 M MACs) |
| fusion | shelves | Kafka partitions keyed by device; tree-shaped PoE | dedupe mandatory |
| perception-service | decision rate | **1 replica today**: the read model is in memory and partitioned by the consumer group. Scale with SKU-affine routing or an external read model | stated in `k8s/ai-services/20-multimodal.yaml` |
| escalation agent | ε × decision rate | stateless rag-service replicas | llm-gateway's in-memory async pending map (design README §7) — C2/C3 are sync-only, so it does not block them, but it still blocks scaling the gateway |
| tools-mcp | tool calls | stateless; any replica | inventory reads only |

## 7a. How to run

```bash
# Research plane (gitignored .venv; torch/TF never enter a runtime image)
python -m venv --system-site-packages .venv && .venv/Scripts/pip install -r research/requirements.txt
make research-test                      # 25 tests incl. torch↔numpy parity and TFLite export
make research-train                     # ≈3 min CPU → research/runs/c2-default
cd research && python -m ml.cli evaluate --model runs/c2-default/model.npz --seeds 201,202
python -m ml.cli publish --run runs/c2-default      # what perception-service serves

# Runtime
make build && make up && make up-multimodal
IOT_MODALITIES=weight,tof,imu,temp IOT_BUMP_RATE=0.004 IOT_DRIFT_EVENT_RATE=0.0008 docker compose up -d device-sim
make bench-b7-c0 bench-b7-c1 bench-b7-c2 bench-b7-c3          # ≥10 reps each, randomised
ESCALATION_TAU=0.95 docker compose --profile multimodal up -d perception-service   # τ sweep
TOOL_TRANSPORT=direct docker compose up -d rag-service                             # protocol A/B
make up-edge-fusion MSG_BUDGET_BYTES=20                                            # edge arm
```

Docker was not available while this was built: the images and compose wiring are
untested; every service was exercised as a local process instead (§8).

## 8. What has been verified

- **Unit/contract tests:** device-sim 67, perception-service 66, tools-mcp 6, rag-service 26,
  rag-worker 7, mock-llm 14, local-llm 13, fusion-agent 4, research 25 (incl. TFLite int8
  export), llm-gateway 35, iot-ingest 84, inventory-service 207.
- **Cross-process (no Docker):** perception-service, tools-mcp, knowledge-service, mock-llm
  and two rag-service instances as uvicorn processes. C2 decided from the read model; C3
  escalated over real MCP Streamable HTTP and over REST; a Class B query still took the
  linear graph.
- **Real Spring gateway** (packaged jar) against live perception-service: C2 routed, C3's
  LLM-down fallback under fail_open, C1 unchanged, async C2 refused, counters emitted.

## 9. First offline results — indicative, not paper numbers

One training seed; simulator data; held-out test seeds 201–202 (10,054 decisions, never
used for model selection). In-distribution: the same generator family produced training
and test data. Sim-to-real on the rig is pending.

| | C2 | C0 rule (same samples) |
|---|---|---|
| accuracy | 0.991 | 0.637 |
| macro-F1 | 0.987 | 0.656 |
| picks in flight (474) | 0.998 | 0.059 |
| drift/creep excursions (7108) | 0.997 | 0.590 |
| shrinkage (2226) | 0.969 | 0.873 |

- **Dead sensors:** without ToF macro-F1 0.975; without IMU 0.988 (no loss); weight only
  0.972. In this simulator the weight time series carries most of the evidence, ToF adds a
  little, the IMU nothing measurable. That is a finding about the simulator's confounders
  as much as about the sensors — report it, don't tune it away.
- **Escalation:** τ = 0.8 escalates 2.1 % of decisions; C2 is right on 85 % of what it
  escalates, so the LLM must beat that on those cases to pay for itself.
- **Bytes per decision:** 4-bit beliefs (20 B) match float32 (128 B); 2-bit (12 B) loses
  0.0015 macro-F1.
- **Simulator corrections made on the way.** An earlier generator closed every shrinkage
  episode at a fixed 20 s, so "open longer than 20 s" identified drift perfectly, and items
  had 0.4 g mass spread, so a whole-number divergence identified shrinkage. Both were
  randomised (correction delay 10–120 s, excursion 60–600 s, unit-mass SD 0.4–3 g)
  before the numbers above.

## 10. Open items

1. **≥10 training seeds** before any offline number is reported (`trainer-agent`).
2. **Measured B7 runs** of C2/C3 (≥10 reps per arm, randomised) — needs Docker and the
   multimodal profile; commit first or record a dirty-tree reason.
3. **C3 accuracy needs local-llm.** With mock-llm, C3 equals C2 by construction.
4. **M4 firmware:** run the encoders (or the IMU TFLite model, `ml.cli imu-tflite`) on the
   ESP32-S3 via TFLite Micro; measure arena size and latency to replace the planning
   envelopes; sim-to-real on the rig.
5. **M5 (Class E/D1 using perception tools)** is blocked: admin-bff and
   recommendation-service do not exist yet, and RBAC (Phase 6) must exit first. Gate it as
   `AGENT_TOOLS=off|on` when it lands.
6. **llm-gateway async pending map** (design README §7) still pins the gateway to one replica.
7. **perception-service read model** must move out of process before it scales past one replica.
