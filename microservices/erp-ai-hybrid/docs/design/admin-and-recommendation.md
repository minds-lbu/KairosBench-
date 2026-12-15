# Admin Surface and Recommendation Service

Covers three of the requested capabilities: per-product status and inventory overview for the
admin team, a chatbot, and a recommendation service. All three are consumers of the model built
in [erp-domain.md](erp-domain.md) and the labels built in [rbac-knowledge.md](rbac-knowledge.md).

## 1. admin-bff (:8089)

A backend-for-frontend, not an extension of `api-gateway`. The gateway is the root of every
trace and its cost is present in every measurement in the study; putting aggregation queries in
it would contaminate Classes A, A′, B and E simultaneously. `admin-bff` sits behind the gateway
as an ordinary service.

**CQRS read model.** Two Kafka consumers (`erp.changes`, `telemetry.projection`) maintain
denormalised tables in PostgreSQL:

```
rm_product_status   (sku, plant, on_hand, reserved, available, stock_type_breakdown,
                     reorder_point, below_rop, last_movement_at, open_discrepancies,
                     batch_expiry_next, quality_hold_qty)
rm_inventory_kpi    (plant, sloc, sku_count, total_value, stockout_count, below_rop_count,
                     open_discrepancy_count, shrinkage_units_30d, count_accuracy_pct)
rm_device_health    (device_id, site, zone, last_seen, quality, seq_gap_rate, calibration_age_d)
rm_discrepancy      (id, sku, bin, opened_at, divergence_units, status, resolved_by_class)
```

| Endpoint | Permission | Returns |
|---|---|---|
| `GET /admin/inventory/overview` | `admin:overview` | KPI roll-up, scoped to the caller's plants |
| `GET /admin/products/{sku}/status` | `stock:read` | Full status: stock by bin/batch/type, ROP, sensor view, open discrepancies |
| `GET /admin/devices` | `device:read` | Fleet health, last seen, capture/gap rates |
| `GET /admin/discrepancies` | `stock:read` | Open items with the decision that resolved each |
| `GET /admin/stream` | `admin:overview` | **SSE** — read-model deltas |
| `POST /api/v1/admin/chat` | `chat:use` | Class E |

Every query is scope-filtered in the application layer against the caller's `SecurityContext`.
Filtering in the UI is not filtering.

### Not Grafana — the most likely mistake in this design

The obvious way to build a realtime inventory dashboard is a Grafana panel over Prometheus. It
is forbidden here, and the reason is the framing invariant the entire study rests on:

> Device and stock data are **product** data. OpenTelemetry, Prometheus, Tempo and Grafana are
> the **measurement instrument**. `docs/iot/README.md §6` requires the two planes to be
> physically separated: product data travels MQTT → Kafka → PostgreSQL and is never scraped
> into Prometheus.

Scraping stock levels into Prometheus so a dashboard looks nice makes observability a product
feature of the system under study, which inverts the paper's framing and hands a reviewer the
easiest possible objection. The admin realtime view is **PostgreSQL + SSE**, and it is the
right engineering choice anyway: Prometheus is a lossy, downsampled time-series store with no
row-level authorisation, which is a poor fit for per-SKU stock that has to be both exact and
access-controlled.

## 2. Chatbot — Class E

```
POST /api/v1/admin/chat
  → api-gateway (JWT → SecurityContext)
  → admin-bff (conversation state, history compaction)
  → llm-gateway                                   ← invariant #2, no exceptions
  → rag-service (admin graph)
      ├─ structured lookup port → admin-bff read model, scoped by ctx
      └─ vector search → knowledge-service, RBAC pre-filtered
  → generate
```

**Conversation state lives in `admin-bff`, not `rag-service`.** `rag-service` must stay
stateless so the sync service and `rag-worker` keep driving the same pipeline (invariant #4).
Turn N sends a compacted history; `admin-bff` owns the compaction policy.

**Class E is not comparable to Class B.** B is one fixed-size prompt with one retrieval mode. E
is multi-turn with growing context and two retrieval modes. Comparing them reproduces exactly
the apples-to-oranges error the A/A′/B split exists to prevent. E is reported alone, and its
interesting variable is one that no other class has: **context growth per turn and its latency
and token cost**. That is a real result about conversational AI inside a microservices ERP, and
it needs no comparison to be worth reporting.

Class E also breaks an assumption the study has so far enjoyed — a fixed prompt size. Latency
becomes a function of turn depth, which means E needs its own load profile in k6 (a
conversation, not a request) and its own warm-up treatment.

## 3. recommendation-service (:8090)

One service, two domains, one port — as chosen. The rules share almost nothing, but the
surrounding machinery is entirely common: the `Recommendation` aggregate, rationale and
confidence, the D0/D1 harness, RBAC scoping, and the approval workflow. That shared surface is
what justifies one service rather than two.

```
domain/
  model/  Recommendation · RecommendationSet · Rationale · Confidence · Horizon
  port/   Recommender · DemandHistory · StockPosition · PolicyAdvisor(→ llm-gateway)
application/
  RecommendOperations · RecommendForCustomer · ApproveRecommendation
infrastructure/
  rule/   ReorderPointRecommender · SlottingRecommender · CycleCountRecommender
          CoPurchaseRecommender
  ai/     RagRecommender          ← one adapter, both domains, different prompt + corpus
  client/ LlmGatewayAdvisor · InventoryStockAdapter · OrderHistoryAdapter
  web/    RecommendationController
```

### D0 — rule baselines

| Recommender | Rule | Inputs |
|---|---|---|
| Reorder point | `ROP = μ_demand × L + z·σ_demand·√L`; propose when `available + on_order < ROP` | `material_plant`, demand history |
| Slotting | Velocity-ranked bin assignment; high-ABC to low `pick_distance_m` | pick frequency, `storage_bin` |
| Cycle count | ABC interval, **boosted by sensor divergence** | `abc_class`, `rm_discrepancy` |
| Co-purchase (customer) | Item-item co-occurrence over order lines; no training | `order_line` |

The cycle-count booster is worth naming: prioritising counts by load-cell divergence is
something a conventional ERP cannot do because it has no load cell. It is a small, concrete
demonstration that the cyber-physical extension buys a capability rather than just latency.

### D1 — RAG

Same inputs plus retrieved policy plus live sensor context, through `llm-gateway`. The
difference shows up where policy is contextual rather than arithmetic. Canonical case: a
batch-managed cold-chain SKU below its reorder point, near expiry, with a recorded excursion.
D0 sees `available < ROP` and recommends a purchase order. D1 retrieves the cold-chain policy
and the excursion record and recommends markdown or disposal and *no* reorder — because
restocking a SKU whose existing batch is about to be written off is the wrong action, and no
reorder-point formula can reach that without encoding the entire policy corpus into the rule.

This is the same shape as the C0/C1 pick-in-flight case: the rule is not wrong, it is
context-free, and the contribution is measuring what context is worth.

### Scoring

C0/C1 has instantaneous physical ground truth from `device-sim`. D0/D1 does not, so scoring is
explicit rather than assumed:

| Domain | Method | Metric |
|---|---|---|
| Operations | Replay a demand horizon in `device-sim` against each recommendation | Stockout-days, holding cost, count-effort per discrepancy found |
| Customer | Held-out order lines | Precision@k, NDCG@k, catalogue coverage |

Operations is the contribution; customer is the generalisation check, and it should be reported
as such rather than given equal weight. Extending `device-sim` with a forward-horizon replay is
new harness work and belongs in Phase 8's scope, not treated as free.

### Human in the loop

Recommendations are **proposals**. Approval requires `recommendation:approve` and posts the
material document ([erp-domain.md §1](erp-domain.md)) with `source_class = D1` and
`decision_id` set. Nothing in this service mutates stock directly.

That is the safety story for LLM-driven ERP writes, and it is structural: an AI proposal that
cannot post without an approval, and cannot post anything except a reversible document with a
reason code, is a bounded failure mode rather than a promise about model behaviour.

## 4. Who may call what

| Caller | llm-gateway | rag-service |
|---|---|---|
| order-service (A′) | ✓ | ✗ |
| api-gateway (B) | ✓ | ✗ |
| iot-ingest (C1) | ✓ | ✗ |
| **admin-bff (E)** | ✓ | ✗ |
| **recommendation-service (D1)** | ✓ | ✗ |
| **knowledge-projector** | ✗ | ✗ — it writes the index, it never queries a model |
| rag-worker | — | ✓ (inside the AI layer) |

Worth enforcing mechanically rather than by convention: a test that fails the build if any
service outside the AI layer declares a `RAG_URL`. Invariant #2 is the reason the RQ1 coupling
numbers are interpretable, and it is exactly the kind of thing that erodes one convenient
shortcut at a time.

## 5. k6 additions

| Script | Class | Shape |
|---|---|---|
| `b9_admin_chat.js` | E | Conversation VUs — 5-turn sessions, context growth measured per turn |
| `b10_recommendation.js` | D0 / D1 | Paired, `REC_MODE` swept, ≥10 reps |
| `b11_admin_overview.js` | — | Read-model + SSE load; verifies the admin surface is not a hidden bottleneck under B4 |

B9 is the one that needs care: a conversation is a stateful VU with think time, not a request
loop, so the existing k6 patterns do not transfer directly and the warm-up rule needs restating
for it.
