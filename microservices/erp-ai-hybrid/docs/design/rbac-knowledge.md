# RBAC + Knowledge Projection

Two requirements that look separate and are not: "update all data from product, sensor, etc. to
the knowledge of this system" and "make it RBAC-level". Projecting live ERP and sensor state
into a retrievable index is straightforward. Doing it without building a machine that answers
questions people are not allowed to ask is the actual design problem, and it has to be solved
*before* the index exists, not after.

## 1. RBAC model

Today: `auth-service` stores a comma-separated `roles` string, `api-gateway` validates the JWT
and forwards `X-Auth-Roles`. Nothing downstream enforces anything, and the AI layer has no
concept of a caller at all.

Target — roles, permissions, and **scope**, because in a warehouse "can read stock" is
meaningless without "which plant":

```
role              (code, name)                      ADMIN · INVENTORY_MANAGER · WAREHOUSE_OPERATOR
                                                    COLD_CHAIN_OFFICER · FINANCE · CUSTOMER
permission        (code)                            stock:read · stock:adjust · stock:approve
                                                    device:read · device:command
                                                    knowledge:read:internal · knowledge:read:restricted
                                                    recommendation:read · recommendation:approve
                                                    admin:overview · chat:use
role_permission   (role, permission)
user_role         (user_id, role, plant, sloc)      ← scope lives on the assignment, not the role
```

Service principals are first-class, not an afterthought: `SVC_IOT`, `SVC_EDGE`, `SVC_PROJECTOR`.
`iot-ingest` runs as `SVC_IOT`, scoped to the site and zone of the device that triggered it.
Hazard 5 below explains why that is not a formality.

JWT claims gain `perms` (compacted) and `scope`. Keep them small — auth is already an
experimental factor (README known-gaps), the token is on the critical path of every request in
every class, and a fat JWT quietly taxes every number in the study. If the claim set grows past
a few hundred bytes, move to a reference token with a gateway-side cache and measure that
instead.

## 2. Security labels

Every knowledge chunk carries a label **derived from the source record**, never hand-assigned:

```json
{ "classification": "INTERNAL",
  "roles": ["INVENTORY_MANAGER", "WAREHOUSE_OPERATOR"],
  "scope": { "plant": "1000", "sloc": "0001" },
  "source_uri": "erp://stock/SKU-900@1000/0001",
  "source_version": 42 }
```

`PUBLIC ⊂ INTERNAL ⊂ RESTRICTED ⊂ CONFIDENTIAL`. A caller sees a chunk iff
`classification ≤ ceiling(caller)` **and** `roles ∩ caller.roles ≠ ∅` **and**
`scope ⊆ caller.scope`.

Derivation from the source is the whole point. A human labelling chunks will drift from the
records they describe within a week, and the drift is invisible until someone reads something
they should not have.

## 3. Knowledge projection

```
inventory / product / order ──outbox──▶ erp.changes ─┐
iot-ingest ──▶ telemetry.discrepancy ─────────────────┤──▶ knowledge-projector ──▶ knowledge-service
                actuation.results ────────────────────┘         (upsert, labelled)
```

**Do not embed raw telemetry.** At `IOT_RATE` msgs/s the index grows without bound in
near-identical chunks, retrieval quality collapses under redundancy, and every RAG answer gets
worse the longer the system runs. Project **state and events of consequence** instead — index
size becomes O(SKUs + bins + open incidents), independent of reading rate.

| Projected document | Key | Refresh | Classification |
|---|---|---|---|
| Material fact sheet | `material/{sku}@{plant}` | on change, debounced 30 s | INTERNAL |
| Stock position | `stock/{sku}@{plant}/{sloc}` | on posted document | INTERNAL, plant-scoped |
| Open discrepancy | `discrepancy/{id}` | on open / close | RESTRICTED |
| Cold-chain excursion | `excursion/{batch}` | on excursion / release | RESTRICTED |
| Decision record | `decision/{id}` | on resolution | RESTRICTED |
| Device health | `device/{id}` | debounced 60 s | INTERNAL, zone-scoped |
| Policy corpus (existing) | `policy/{file}` | on file change | PUBLIC |

The projector renders each as a short templated document — prose, not JSON, because the
retriever is a bag-of-words model and prose is what it ranks well. Templates live in the
projector and are versioned; `projection_version` goes on the chunk so a template change can be
detected as a corpus change rather than a mysterious accuracy shift between runs.

### Upsert, not append

`VectorStore.ingest` appends chunks with ids `{title}#{i}` (`ai/knowledge-service/store.py:26`).
Re-ingesting the same document duplicates it, so a stock position that changes 50 times a day
becomes 50 contradictory chunks and the retriever picks whichever wins on cosine. The store
needs:

```python
def upsert(self, source_uri: str, version: int, title: str, text: str, label: Label) -> int:
    """Evict all chunks for source_uri, then chunk+embed+insert. Idempotent per version."""

def evict(self, source_uri: str) -> int:
    """Tombstone — for deletions and for label changes."""
```

**Label changes must evict, not update.** If a record's classification tightens, leaving the
old chunks in place with old labels leaks for the entire projection lag window. The corpus is
O(SKUs), so delete-and-reinsert is cheap and unambiguous; a partial in-place relabel is neither.

## 4. The five hazards

These are the reasons RBAC-aware RAG is not "add a WHERE clause".

**1 — Filter at retrieval, never at generation.** Retrieving everything and asking the model to
redact is not access control. By the time the model can redact, the restricted text is in the
prompt, in the provider's logs, in any response cache, and in the trace if anyone is capturing
prompt attributes. Enforcement is a **pre-filter inside vector search**, and nowhere else.

**2 — Post-filtering silently breaks top-k.** Retrieve top-4, drop 3 for ACL, and the caller
gets one chunk. No error is raised; the answer is just worse, and only for low-privilege users,
which is exactly the population least able to notice. Ranking must happen *within* the
permitted set:

```python
# ai/knowledge-service/store.py — before
ranked = sorted(self._docs, key=..., reverse=True)[:top_k]

# after
visible = [d for d in self._docs if d.label.visible_to(ctx)]
ranked  = sorted(visible, key=..., reverse=True)[:top_k]
```

`ctx` arrives on the `/search` request, derived server-side from the verified JWT at
`llm-gateway` — **never** read from a client-supplied body field. A retrieval filter that the
caller can set is a retrieval filter that the caller can unset.

**3 — Cache and correlation poisoning.** `llm-gateway` correlates the async path through
`assist.requests` / `assist.responses` and an in-process pending map. If any cache key or
correlation key omits the security context, a `WAREHOUSE_OPERATOR` receives an
`INVENTORY_MANAGER`'s answer — and it is a *cache hit*, so it is fast, deterministic, and
completely invisible in the logs.

Rule: every cache key and every queue message carries
`sec_ctx_hash = H(roles ∪ scope ∪ classification_ceiling)`. Invariant #4 says sync and async
share one pipeline, so this must be identical on both paths — which makes it exactly one shared
test, and that test is worth more than the feature.

**4 — Aggregation and inference leak.** Per-chunk ACL does not stop "rank SKUs by unexplained
shrinkage" from revealing a pattern that no individual permitted chunk contains. Rule: a
**derived document inherits the high-water mark** of its inputs' classifications, computed by
the projector at projection time. An aggregate over RESTRICTED discrepancies is RESTRICTED even
if each SKU's stock position is INTERNAL.

**5 — The device is not a user.** `iot-ingest` calls `llm-gateway` on behalf of a *device*, and
a device performs no interactive login (device-protocol §4). If that call inherits an
administrative context, then the C1 path is a privilege-escalation channel: anyone who can
spoof a BLE advert ([ble-transport.md §6](ble-transport.md)) reaches restricted corpora through
it. The Class-C context is `SVC_IOT` scoped to the device's site and zone, ceiling `RESTRICTED`,
and it must be *narrower* than any human role, not wider.

## 5. Retrieval for factual questions

"How much SKU-900 is in bin A-1?" is a lookup, not a semantic search, and the hashing
bag-of-words embedder will not reliably rank an exact SKU. The admin chatbot therefore needs a
**structured lookup port** alongside vector search: a parameterised read against the admin read
model, scoped by the same `ctx`, whose result is placed in the prompt as context.

This makes hop count input-dependent, which `README.md` explicitly forbids for the existing
graph — a conditional graph would invalidate every B1/B4/B6 number. The resolution is not to
compromise:

> **Do not touch the `retrieve → generate` graph that A′ and B depend on.** The admin chatbot
> gets its own graph, its own request class (E), and its own baseline.

Same `pipeline.py` module, second graph, injected ports as before. Class E's latency and hop
distributions are reported alone, never against B.

## 6. Metrics

Rows staged in [metrics-addendum.md](metrics-addendum.md). One of them is not a metric:

**Cross-role leakage rate must be zero, and it is a correctness gate, not a performance
number.** Implement it as an adversarial test suite, not a benchmark: for every projected
document class × every role, assert that a caller without the permission cannot obtain the
content through (a) direct `/search`, (b) Class B assist, (c) Class E chat over ≥3 turns,
(d) the async Kafka path, (e) a repeated query that should hit cache, and (f) an aggregation
question. It runs in CI and blocks Phase 6's exit criterion. A single leak invalidates the
capability, and no latency result compensates for it.

## 7. Order of work

1. Role / permission / scope model in `auth-service`, JWT claims, `SecurityContext` value object
2. `ctx` threaded through `api-gateway → llm-gateway → rag-service → knowledge-service` on
   **both** the sync and Kafka paths
3. `Label` + `visible_to(ctx)` + pre-filtered `search` in knowledge-service (pure, unit-tested)
4. `upsert` / `evict` with `source_uri` idempotency
5. `knowledge-projector`: outbox consumer, templates, label derivation, high-water-mark rule
6. Adversarial leakage suite — green before anything in Phase 7 is exposed
7. `RBAC_ENABLED` crossed into B1; projection lag and permitted-corpus ratio recorded

Steps 1–4 are pure domain work with fast tests and no infrastructure. Step 6 is the exit
criterion. Building the admin surface before step 6 ships a leak with a chat interface on it.
