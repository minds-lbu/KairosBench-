# ERP Domain — Inheriting S/4HANA, NetSuite and D365 on PostgreSQL

What is inherited is the **model and the business logic**, not the wire protocol. No OData
client, no SuiteTalk, no tenant, no licence. The testbed keeps its own PostgreSQL as the system
of record and its own hexagonal Java services; what it borrows is thirty years of settled
answers about how inventory is actually represented — which is what makes the Class-A baseline
defensible as an ERP baseline rather than a CRUD app with a saga bolted on.

## 1. The one inheritance that matters

All three suites agree on a rule the current `inventory-service` does not follow:

> **You do not mutate stock. You post a document.**

SAP posts a material document with a movement type. NetSuite posts an Inventory Adjustment
record. D365 posts a counting or adjustment journal. In all three, the on-hand quantity is a
*projection of posted documents*, never a directly writable field.

Adopting this is worth more to the research than any other single change:

1. **It answers the reviewer's first objection.** "You let an LLM write to your ERP" becomes
   "the LLM proposes a document with a reason code, posted under a service principal, fully
   audited and reversible by a counter-document." That is what a real ERP would demand, and it
   is a structural answer rather than a promise.
2. **It gives C0 and C1 a comparable artefact.** Both emit a `MaterialDocument`. They differ
   only in movement type, reason code, and quantity — so the paired comparison becomes a
   diff between two documents instead of a diff between two side effects.
3. **It widens the action space in exactly the place the research needs it.** The current
   C0/C1 outcomes are three. Posting semantics adds a fourth that is unavailable to a
   threshold rule and is the *correct* answer to the pick-in-flight case: **do not adjust —
   open a physical-inventory (count) document and re-check after the gate window.** C0 cannot
   express "wait and verify"; C1 can, because it has the observation window. That sharpens the
   central C0/C1 contrast rather than inventing a new one.

`inventory-service` already has a `StockMovement` ledger, so it is halfway there. The change is
making the ledger authoritative and the quantity derived.

## 2. Concept map

| Canonical (this repo) | SAP S/4HANA | Oracle NetSuite | Dynamics 365 F&O |
|---|---|---|---|
| `Material` | Material master `MARA`/`MARC`/`MBEW` (MATNR) | Inventory Item | `InventTable` / Released Product |
| `Plant` | Plant (WERKS, `T001W`) | Subsidiary + Location | Site (`InventSite`) |
| `StorageLocation` | Storage location (LGORT) | Location | Warehouse (`InventLocation`) |
| `StorageBin` | Storage bin (EWM `/SCWM/LAGP`) | Bin | Location / Bin (`WHSLocation`) |
| `Batch` | Batch (CHARG, `MCHB`) | Lot number | Batch (`InventBatch`) |
| `HandlingUnit` | Handling unit (`VEKP`) | — | License plate |
| `StockType` | Unrestricted / Quality inspection / Blocked | Available / On hold | Available / Quarantine |
| `MovementType` | BWART — 101, 201, 261, 309, 561, 701/702 | Adjustment / Transfer / Receipt | Journal type |
| `MaterialDocument` | `MKPF` / `MSEG` | Inventory Adjustment | `InventJournalTable` / `InventJournalTrans` |
| `PhysicalInventoryDocument` | `IKPF` / `ISEG`, cycle counting | Inventory Count | Counting journal |
| `Atp` | Available-to-Promise check | Available quantity | Reservation + ATP |
| `ReorderPoint` | MRP type VB, `MARC-MINBE` | Reorder point / preferred stock level | Item coverage min-max |
| `UomConversion` | Alternative UoM (`MARM`) | Units type | Unit conversion |
| `ValuationClass` | `MBEW` valuation class | Costing | Item model group |

Movement types actually used, kept to the minimum that the physical rig can produce:

| Code | Meaning | Emitted by |
|---|---|---|
| 561 | Initial stock entry | `make seed` |
| 101 | Goods receipt | receiving flow |
| 201 | Goods issue to consumption | order shipment |
| 309 | Material-to-material / reclassification transfer | C1 misplacement resolution |
| 701 / 702 | Physical-inventory surplus / loss | C0 and C1 shrinkage resolution |
| 322 | Unrestricted → quality inspection | cold-chain excursion (quarantine) |
| 321 | Quality inspection → unrestricted | cold-chain release |
| 350 | Unrestricted → blocked | recall / failed inspection |
| 551 | Scrapping (issue from any condition) | expiry write-off |

## 3. PostgreSQL schema

```
material                 (id, sku, base_uom, material_type, valuation_class, active)
material_plant           (material_id, plant, mrp_type, reorder_point, safety_stock,
                          lead_time_days, abc_class, cycle_count_interval_days)
uom_conversion           (material_id, alt_uom, numerator, denominator)

plant                    (code, name, timezone)
storage_location         (plant, code, name)
storage_bin              (plant, sloc, code, aisle, rack, level, pick_distance_m)

batch                    (id, material_id, batch_no, mfg_date, expiry_date, status)

stock_segment            (material_id, plant, sloc, bin, batch_id, stock_type,
                          qty_on_hand, qty_reserved)          ← the projection
material_document        (id, doc_no, posting_date, movement_type, reason_code,
                          created_by, source_class, decision_id, reversal_of)
material_document_item   (doc_id, line, material_id, plant, sloc, bin, batch_id,
                          stock_type, qty, uom, debit_credit)
physical_inventory_doc   (id, status, plant, sloc, opened_by, opened_at, counted_at)
physical_inventory_item  (doc_id, material_id, bin, batch_id, book_qty, counted_qty, variance)
```

`stock_segment` is a **transactionally maintained projection**, not a database view. The
posting use case writes the document and updates the segment in one transaction, under the
same pessimistic row lock `inventory-service` already uses — so the no-oversell invariant and
its existing test survive unchanged. A view would be cleaner in theory and would serialise the
entire ledger on every ATP check in practice.

`source_class` on `material_document` records `A | C0 | C1 | D0 | D1 | MANUAL`. That single
column is what makes "how much of this warehouse's stock was moved by an AI decision, and how
often was it wrong?" a SQL query instead of a trace-mining exercise. `decision_id` joins back
to the resolution record, and `reversal_of` makes every AI posting one statement away from
being undone.

## 4. Business logic to inherit

**ATP.** `available = Σ(qty_on_hand − qty_reserved) over stock_type = UNRESTRICTED`. Blocked
and quality-inspection stock is on hand but not available — which is the entire point of
having stock types, and the mechanism the cold-chain path needs.

**Reorder-point MRP.** When `available + on_order < reorder_point`, raise a planned-order
proposal. Classic safety-stock formulation, matching `MARC-MINBE` semantics:

```
ROP = μ_demand × L + z · σ_demand · √L
```

This is *also* the D0 baseline recommender ([admin-and-recommendation.md §3](admin-and-recommendation.md)),
which is why Phase 8 depends on Phase 5: without `lead_time_days` and demand history there is
no rule baseline to compare RAG against.

**Batch management and FEFO.** Pick first-expiry-first-out for batch-managed materials. This is
where the cold-chain sensor stops being a demo and becomes a business rule: a batch whose probe
recorded a cumulative excursion beyond policy is moved to `stock_type = QUALITY_INSPECTION`
(movement 322), which removes it from ATP without deleting it, and it returns to unrestricted
only on an explicit release (321). That is exactly what SAP batch status does, it is a
genuinely correct use of the DS18B20/BME280 nodes, and it produces the second decision shape
(cumulative exposure over a window) that `hardware.md §1` says the research needs.

**Cycle counting.** Count frequency by ABC class. The C1 "open a count task" action posts a
`physical_inventory_doc`; the count result posts the 701/702 that adjusts. And the
recommendation service can *prioritise* the count queue by sensor divergence — cheap, obvious
once the model exists, and not something the ERP literature does because the ERP does not
normally have a load cell.

**Handling units via RFID.** The MFRC522 gate already reads a tag per item; a tag maps to a
handling unit, and a handling unit carries material + batch + quantity. This is what turns
"an RFID event happened" into "these units of this batch left this bin", which is what the
divergence calculation actually needs.

## 5. Service boundaries

No new service. The model deepens inside the existing ones, because splitting inventory into
warehouse-management and inventory-management services would change the Class-A hop count and
confound the dependency-coupling measurements with a refactor.

| Service | Gains |
|---|---|
| `product-service` | `Material` aggregate, UoM conversion, valuation class, material-type rules |
| `inventory-service` | Org structure, `Batch`, `StockSegment`, `MaterialDocument` posting, ATP, physical inventory, reorder point |
| `order-service` | Resolves plant/sloc/bin/batch on reserve; ships via movement 201 |
| `iot-ingest` | `StockActuator` port now posts a document instead of adjusting a quantity |

The `StockActuator` port change is small and is the load-bearing one:

```java
// before
void adjust(Sku sku, BigDecimal delta, String reason);

// after
MaterialDocumentId post(GoodsMovement movement);   // movement type + reason code + line items
PhysicalInventoryDocId openCount(Sku sku, Plant plant, StorageBin bin, String reason);
```

> **Correction — this doc was wrong, and the code was right.**
>
> An earlier draft of this section proposed `openCount` as a **C1-only** outcome. That would
> break the invariant stated in `iot-ingest/domain/model/Action.java`: the three resolutions
> are *deliberately identical* across C0 and C1, "so any accuracy difference is attributable
> to the decision procedure alone". Give C1 an action C0 cannot take and you can no longer
> tell whether it won because RAG reasons better or because it had a better move available.
>
> **Both classes reach both operations.** `ADJUST` maps to `correct`, `FLAG_FOR_COUNT` maps to
> `openCount`. The real C0/C1 contrast is unchanged and lives where it always did: *when* each
> chooses to count rather than adjust. C0 decides on magnitude alone; C1 has the observation
> window, which is the only thing that separates a pick in flight from shrinkage.
>
> What the swap does fix is that `FLAG_FOR_COUNT` used to silently adjust the book anyway —
> `Action.writesStock()` was true for it, and the upsert adapter treated it exactly like
> `ADJUST`. Under `IOT_ACTUATION_MODE=document` it finally means what it says. That changes
> oracle scores, so it is gated and needs a B7 re-baseline.

## 6. Migration and the re-baseline gate

Follow the `ddd` + `tdd` skills: domain first, test-first, `order-service` as the reference
shape. Suggested sequence, each step green before the next:

1. ✅ `UomConversion` / `MaterialUom` value objects in product-service (pure, no persistence)
2. ✅ Org structure value objects (`Plant`, `StorageLocation`, `StorageBin`, `StockType`,
   `BatchNumber`, `StockSegmentKey`) in inventory-service
3. ✅ `MaterialDocument` aggregate + `MovementType` + posting invariants (pure)
4. ✅ `StockSegment` projection + `PostGoodsMovement` use case, with in-memory fakes
5. ✅ JPA adapters + Testcontainers integration test
6. ✅ `Batch` aggregate, FEFO, cold-chain transitions driving 322/321/551
7. ✅ `ATP` (reserved quantity per segment) + reorder point
8. ✅ `iot-ingest` `StockActuator` swap, gated by `IOT_ACTUATION_MODE`
9. ✅ Bin/batch resolution on the reservation path, gated by `ERP_DEPTH`

**Built** (all nine steps, 204 new tests, `mvn -o test` green across the reactor — 386 total):

| Type | Where | Holds |
|---|---|---|
| `MaterialUom` / `UomConversion` / `Quantity` | product-service | Alternative-unit table; grams→each is the load cell's `IOT_UNIT_MASS_G` as a domain rule |
| `Plant` / `StorageLocation` / `StorageBin` | inventory-service | Org structure; one instrumented shelf = one bin |
| `StockType` / `BatchNumber` / `StockSegmentKey` | inventory-service | Stock-type and batch split the same shelf into separate segments |
| `MovementType` / `MovementDirection` | inventory-service | The 8-code catalogue, direction, reason requirement, constrained stock-type transitions |
| `MaterialDocument` + `MaterialDocumentBuilder` | inventory-service | Immutable posting; balance, direction, reason and stock-type invariants; `netEffect()`; `reverse()` |
| `SegmentDelta` | inventory-service | The only signed quantity in the model |
| `StockSegment` | inventory-service | The projection; on-hand never negative; `checkCanApply` for two-phase posting |
| `PostGoodsMovement` + ports | inventory-service | The use case; **all-or-nothing without relying on `@Transactional`** |
| `Batch` / `BatchStatus` | inventory-service | Lot-level quality judgement; expiry and status are independent reasons stock is unusable |
| `Celsius` / `DegreeMinutes` / `ColdChainPolicy` / `ExposureAssessment` | inventory-service | The exposure budget: limit, tolerance, rolling window |
| `ColdChainMonitor` (domain service) | inventory-service | Trapezoid integration of temperature above the limit — **the second decision shape** |
| `FefoAllocator` (domain service) | inventory-service | First-expiry-first-out, skipping unusable batches, deterministic tie-break |
| `AssessColdChain` + `ColdChainOutcome` | inventory-service | Exposure/expiry verdict → posted 322 / 321 / 551 |
| `StockPosition` / `ReorderPolicy` | inventory-service | ATP across bins/batches/conditions; ROP = μL + zσ√L |
| `PhysicalInventoryDocument` + `CountStock` | inventory-service | Recount with a frozen book figure → posted 701 / 702 |
| `ReserveFromSegments` / `SegmentHold` | inventory-service | FEFO at segment granularity; all-or-nothing holds |
| `FullDepthStock` + `ErpDepth` | inventory-service | The `full` half of the stock use cases, behind the gate |
| 6 JPA entities + 6 adapters | inventory-service | `stock_segments`, `material_documents(+lines)`, `batches`, `physical_inventory_documents`, `segment_allocations`, `document_numbers` |
| `LedgerController` / `BatchController` | inventory-service | `/stock/movements`, `/stock/counts`, `/stock/{sku}/position`, `/batches/**` |
| `StockActuator` (2 ops) + adapter modes | iot-ingest | `ADJUST`→correct, `FLAG_FOR_COUNT`→count, `upsert` vs `document` |

**Two gates, both defaulting to the old behaviour.** `ERP_DEPTH=thin` and
`IOT_ACTUATION_MODE=upsert` reproduce the pre-Phase-5 system exactly, so every baseline and
every Class-C result already collected stays valid. Flipping either is an experimental
condition that needs its own measurement pass, not an upgrade.

**Verified against real PostgreSQL 16.** `mvn -o verify` is green across the reactor: 386 unit
and web-slice tests, plus 21 Testcontainers integration tests — 15 of them in inventory-service,
covering segment round-trips at `numeric(19,3)`, the composite-key unique constraint (including
the empty-string batch that stops Postgres treating two unbatched positions as distinct), line
ordering, reversal rehydration re-running every posting invariant, and the count lifecycle.

**Still unverified: the full Spring context.** No test loads the whole application context, so a
missing bean or a bad property placeholder in the new `InventoryConfig` wiring would not have
surfaced. `make up` with `ERP_DEPTH=full` remains the outstanding check.

**Catalogue correction found while building step 6.** §2 originally left nothing producing
quality-inspection stock, so movement 321 (release) was unreachable. Added **322**
(unrestricted → quality inspection, reason required) and **551** (scrapping, issues from any
condition). The cold-chain lifecycle is now closed:

```
excursion beyond budget  → 322  quarantine  (unrestricted → QI, out of ATP, not deleted)
inspection passes        → 321  release     (QI → unrestricted)
past expiry / failed     → 551  scrap
recall                   → 350  block
```

Steps 1–7 touch no external contract. Steps 8–9 do, and they are gated:

```bash
ERP_DEPTH=thin   # default. sku → single stock row. Every existing baseline stays valid.
ERP_DEPTH=full   # plant/sloc/bin/batch + posted document.
```

Do not flip the default until B1/B2/B4 have been re-run under `full` and both sets are recorded
with timestamped manifests. The cost of ERP domain realism in a microservices baseline is a
number worth reporting on purpose, and it is worthless if it is measured by accident. See
[README.md §5](README.md).

## 7. What is deliberately not inherited

Pricing procedures and condition techniques (`product-service` already has enough pricing to
make the saga real) · financial postings, GL accounts, ledger valuation · MRP runs beyond
reorder point · production orders and BOMs · EWM warehouse tasks and resource management ·
serial-number tracking at the item level (handling units are sufficient) · anything requiring
a client/company-code dimension, since the testbed is single-tenant by design.

Each of these adds domain surface without adding an architectural question, and the project
convention is that effort belongs in the AI layer, the gateway, and the measurement.
