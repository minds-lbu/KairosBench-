# Scalable Warehouse Platform — Integrated Design

**Status: design only. No code written for any of this yet.** Read
[docs/iot/README.md](../iot/README.md) first — this extends it and does not replace it.

Four capabilities were requested. They are not four projects; they are one dependency chain,
and the order below is the order they have to be built in:

```
ERP domain depth ──▶ RBAC + security labels ──▶ knowledge projection ──▶ admin surface
      │                       │                          │                (status, overview, chatbot)
      │                       │                          └──▶ recommendation (D0/D1)
      └──▶ material documents ─┘
BLE device tier ──▶ (independent track, hardware-blocked)
```

The reason is mechanical: the BLE envelope constrains what the edge can forward; the forwarded
data feeds the knowledge projection; the projection needs security labels to be safe to
retrieve; the labels are derived from ERP records, so the ERP model has to carry the org
structure that the labels are scoped by. Build the admin chatbot before RBAC and you ship a
data leak with a chat interface on it.

| Doc | Covers |
|---|---|
| [ble-transport.md](ble-transport.md) | Tier 0 ESP32 fleet, BLE binding, protocol v1c, Pi bridge, trace-root relocation |
| [erp-domain.md](erp-domain.md) | S/4HANA / NetSuite / D365 model + business logic on PostgreSQL |
| [rbac-knowledge.md](rbac-knowledge.md) | RBAC model, security labels, knowledge projection, RBAC-aware retrieval |
| [admin-and-recommendation.md](admin-and-recommendation.md) | admin-bff, chatbot (Class E), recommendation-service (D0/D1) |
| [metrics-addendum.md](metrics-addendum.md) | Staged metric rows — invariant #5 |
| [multimodal-agents.md](multimodal-agents.md) | Multimodal track: C2 (small fusion model), C3 (cascade to an LLM agent), runtime + research MCP, edge fusion |

## 1. Target topology

```
Tier 0 — Device fleet (10–50 ESP32-C3/S3 nodes)
   sense → calibrate → CBOR envelope v1c → BLE 5 extended advertising (connectionless)
   ring buffer in NVS; GATT server for backfill + downlink
        │ BLE (primary)   ·   WiFi/MQTT (comparison arm, unchanged)
        ▼
Tier 1 — Edge (Raspberry Pi 4/5)
   ble-bridge  : scan → verify MIC → dedupe → inflate v1c → v1 JSON → publish MQTT
   mosquitto   : ACLs, TLS
   edge-agent  : dedupe → triage → HTTP  (UNCHANGED — the bridge preserves its input contract)
        │ HTTP
        ▼
Tier 2 — Core (Kubernetes)
   iot-ingest ──▶ telemetry.raw ──▶ detect ──▶ C0 rule | C1 via llm-gateway
                                                   └──▶ POST material document
   inventory / product / order / customer / auth  (PostgreSQL, deepened domain)
        │ outbox ──▶ erp.changes
        ▼
Tier 3 — Knowledge + AI
   knowledge-projector ──▶ knowledge-service (RBAC-partitioned index)
   llm-gateway (THE choke point) ──▶ rag-service ──▶ knowledge + LLM
        ▼
Tier 4 — Admin surface
   admin-bff (CQRS read model, SSE) ──▶ chatbot (Class E) ──▶ llm-gateway
   recommendation-service (D0 rule | D1 RAG) ──▶ llm-gateway
```

Every new AI consumer goes through **llm-gateway**. `admin-bff` and `recommendation-service`
get an `LLM_GATEWAY_URL` and no `RAG_URL`, exactly as `iot-ingest` does today. Invariant #2 is
the reason the RQ1 coupling numbers mean anything; adding a second choke point deletes the
finding.

## 2. New services

| Service | Port | Lang | Role |
|---|---|---|---|
| `services/admin-bff` | 8089 | Java | CQRS read model + SSE + chatbot entry (Class E) |
| `services/recommendation-service` | 8090 | Java | D0 rule / D1 RAG, ops + customer domains |
| `ai/knowledge-projector` | 8007 | Python | `erp.changes` + IoT topics → labelled knowledge upserts |
| `devices/edge/ble-bridge` | 8008 | Python | BLE scan → verify → v1c→v1 → MQTT (runs on the Pi) |
| `ai/perception-service` | 8009 | Python | C2 small multimodal model, belief read model, perception-mcp (built — [multimodal-agents.md](multimodal-agents.md)) |
| `ai/tools-mcp` | 8010 | Python | erp-read-mcp + knowledge-mcp for the C3 agent; read-only (built) |
| `devices/edge/fusion-agent` | 8011 | Python | Edge placement of C2's sensing half; budgeted fused beliefs (built) |

Ports continue the existing allocation (8080–8087 Java core, 8088 cAdvisor, 8001–8006 AI/edge).

`ble-bridge` is a separate process from `edge-agent` on purpose: BlueZ is a platform
dependency that must not leak into the pure, tested `dedupe`/`triage` modules, and keeping
edge-agent's contract (MQTT in, HTTP out) untouched is what lets the BLE arm and the WiFi arm
share every downstream measurement.

## 3. Request-class taxonomy after this work

The taxonomy is the spine of the methodology. Two new classes; the existing five are untouched.

| Class | Initiator | Effect | AI | Paired against |
|---|---|---|---|---|
| A | user | writes | no | absolute baseline |
| A′ | user | reads | yes | `GET /orders/{id}` |
| B | user | reads | yes | reported as marginal cost only |
| C0 / C1 | machine | writes | no / yes | each other |
| **C2 / C3** | machine | writes | small model / small model + LLM agent | C0, C1 and each other — [multimodal-agents.md](multimodal-agents.md) |
| **D0 / D1** | scheduled or user | **proposes** writes | no / yes | each other |
| **E** | admin user | reads, **multi-turn** | yes | nothing — reported alone |

D0/D1 is the C0/C1 pairing applied to *advice*: same inputs, same action space, one path with
AI. It is the third instance of the same experimental design, which is the point — a result
that holds for a read (A/A′), a write (C0/C1) and a proposal (D0/D1) is an architectural
finding rather than a property of one endpoint.

**Class E is deliberately not comparable to Class B.** B is a single fixed-size prompt; E is
multi-turn with growing context and a second retrieval mode (structured lookup). Comparing
them would reproduce exactly the apples-to-oranges error the A/A′/B split exists to prevent.
E is reported on its own, with context growth per turn as a first-class variable.

New experimental factors, to be crossed into `docs/experiment-protocol.md`:

| Factor | Levels | Why |
|---|---|---|
| `TRANSPORT` | `wifi_mqtt` · `ble_adv` · `ble_gatt` | Transport changes the observable dependency graph — see ble-transport.md §4 |
| `RBAC_ENABLED` | `off` · `on` | ACL pre-filtering has a retrieval cost and changes the permitted corpus |
| `ERP_DEPTH` | `thin` · `full` | Protects continuity with existing baselines — §5 |
| `REC_MODE` | `D0` · `D1` | The recommendation pairing |

## 4. Invariant impact

| Invariant | Impact | Action |
|---|---|---|
| #1 request-class semantics | **Safe.** D and E are additive; no AI added to a Class A path | Keep E out of every B comparison |
| #2 single AI choke point | **At risk.** Three new AI consumers | admin-bff, recommendation-service, knowledge-projector get `LLM_GATEWAY_URL` only. Enforce with an ArchUnit-style test |
| #3 mock-llm determinism | Untouched | — |
| #4 sync/async share one pipeline | **At risk.** The RBAC security context must traverse the Kafka path identically to the HTTP path | One shared test asserting identical `sec_ctx` handling on both paths |
| #5 metrics.md first | New rows required | [metrics-addendum.md](metrics-addendum.md), promoted per phase |
| #6 statistics | Unchanged | — |
| Two telemetry planes never merge | **At high risk.** The obvious way to build a realtime admin dashboard is Grafana over Prometheus | Forbidden. Device and stock data are *product* data: Postgres read model + SSE. See admin-and-recommendation.md §1 |
| Class-C SKU partition | Recommendations will want to span all SKUs | D0/D1 runs stay off `SKU-9xx` while a Class-A baseline is in flight |

## 5. The re-baseline problem — read before writing any ERP code

Deepening the ERP domain (plant → storage location → bin → batch, material documents, ATP)
makes the Class-A saga do materially more work. **Every existing B1/B2/B4 Class-A number
becomes incomparable.** This already happened once — README records the thin-scaffolding →
full-saga change moving Class-A p95 from ~100 ms to ~175 ms.

Do not absorb the change silently a second time. Gate it:

```bash
ERP_DEPTH=thin   # current behaviour: sku → single stock row. Preserves all existing baselines.
ERP_DEPTH=full   # plant/sloc/bin/batch resolution + posted material document.
```

`thin` stays the default until a full re-baseline of B1/B2/B4 has been run and recorded with a
timestamped manifest. `ERP_DEPTH` then becomes a reportable factor rather than an
uncontrolled change — which is more valuable anyway, because "what does ERP domain realism
cost in a microservices baseline?" is a publishable number that nobody in this literature has.

A **second** gate exists on the Class-C write path for the same reason:

```bash
IOT_ACTUATION_MODE=upsert     # POST /stock overwrite — what every C-class result so far measured
IOT_ACTUATION_MODE=document   # posted, reversible material document; needs ERP_DEPTH=full
```

`document` also repairs a latent modelling error: under `upsert`, `FLAG_FOR_COUNT` silently
adjusted the book exactly like `ADJUST`, because `Action.writesStock()` was true for both.
Under `document` it raises a recount and leaves the figure alone. That is more correct **and it
moves the oracle scores**, so B7 needs re-running per mode rather than the change being
absorbed. Both gates default to the old behaviour; neither has been measured yet.

## 6. Delivery phases

Continues the numbering in [docs/iot/README.md §5](../iot/README.md). Each phase has an exit
criterion; do not start the next until it is met.

| Phase | Scope | Exit criterion |
|---|---|---|
| **5. ERP domain depth** *(built — all 9 steps; exit criteria not yet met)* | Material master, org structure, batch, movement types, posted material documents, ATP, reorder point. PostgreSQL, hexagonal, test-first | `ERP_DEPTH=full` green across the reactor; B1/B2/B4 re-baselined and recorded; C0/C1 post documents instead of mutating quantity |
| **6. RBAC + knowledge projection** | Role/permission/scope model, JWT claims, security labels, `knowledge-projector`, RBAC pre-filter in knowledge-service | Adversarial cross-role suite green (**zero** leaks); projection lag measured; `RBAC_ENABLED` crossed into B1 |
| **7. Admin surface** | `admin-bff`, read model, SSE, Class E chatbot | Per-product status and inventory overview served from the read model, never from Prometheus; E answers scoped correctly per role; E baseline recorded |
| **8. Recommendation** | `recommendation-service`, D0 rules, D1 RAG, offline scoring harness | D0 vs D1 paired comparison, ≥10 reps, ops scored against device-sim forward horizon and customer against held-out order lines |
| **9. BLE device tier** | ESP32-C3/S3 firmware, protocol v1c, `ble-bridge`, MIC provisioning, capture-rate calibration | Bridge output is byte-identical protocol-v1 JSON; `TRANSPORT` crossed into B7/B8; device-sim reproduces the BLE loss/burst profile |

Phase 9 is hardware-blocked and touches nothing in Phases 5–8, so it can run in parallel by
whoever has the boards. Phases 5→6→7 are strictly sequential. Phase 8 needs Phase 5 (reorder
point, lead time) and Phase 6 (scoped retrieval) but not Phase 7.

## 7. Kubernetes

The stack already deploys to k8s ([docs/k8s.md](../k8s.md)) and the benchmark harness runs
against it unchanged. Three scaling facts that this design has to respect, and that are
themselves RQ2/RQ4 findings rather than deployment chores:

**`inventory-service` does not scale horizontally on stock writes.** The no-oversell invariant
is enforced with a pessimistic row lock. Adding replicas moves contention from the JVM to
PostgreSQL and throughput flattens. This is the most likely real bottleneck in the whole
system and it is worth measuring deliberately: horizontal scaling efficiency for a
lock-serialised aggregate is a genuine result, not a misconfiguration to fix.

**`llm-gateway` cannot be scaled while it holds pending results in memory.** The async path
correlates `assist.requests` → `assist.responses` through an in-process map. Two replicas and
the poll hits the wrong one. Fix before scaling: correlate through Kafka only (consume
`assist.responses` in every replica, key by request id) or externalise to Redis. Until then
pin `replicas: 1` and say so in the run manifest — a silent 50 % poll-failure rate would look
like an async-architecture finding.

**HPA targets.** `llm-gateway` and `rag-service` on request concurrency, not CPU — they are
latency-bound on a downstream model, so CPU stays low while queues grow. `inventory-service`
on CPU. `admin-bff` on SSE connection count.

## 8. Out of scope (added to docs/iot/README §7)

Multi-tenancy beyond site/plant scoping · federated learning on the edge · OTA firmware
update · real S/4HANA/NetSuite/D365 connectivity (the *model* is inherited, the wire protocol
is not — see erp-domain.md §1) · vector-DB replacement for the hashing-BoW embedder unless a
measurement demands it · conversational memory beyond the current session.
