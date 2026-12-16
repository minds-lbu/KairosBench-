# API tests

A Postman collection over the testbed's HTTP surface: **45 requests, 80 assertions**.

```bash
make up && make seed          # the stack must be running
make api-test                 # headless, via newman
```

Or import `erp-ai-hybrid.postman_collection.json` and `local.postman_environment.json`
into Postman and run the collection.

**Run the whole collection, not a single folder.** Requests chain through variables —
folder 01 captures the JWT that every later folder uses, and folder 02 creates the
customer and SKU the rest depend on. A folder run on its own is unauthenticated and
will 401.

`--delay-request 250` is not cosmetic. The Postman sandbox has no blocking sleep, so
the async poll in folder 05 would otherwise spin through all its attempts in
milliseconds and fail against a pipeline that needs ~3 s.

## Last verified run

Against the kind cluster (`microservice` + `ai-services` namespaces), gateway and
inventory port-forwarded:

| Folder | Result |
|---|---|
| 01 Auth | 6/6 |
| 02 Class A — baseline ERP | **21/21** |
| 03 Class A′ — AI replacement | 3/3 |
| 04 Class B — AI augmentation | 4/4 |
| 05 Architecture B — async | 4/4 |
| 09 Not-found and shape checks | 4/4 |
| 00 Health | 3/4 — no `iot-ingest` deployed |
| 06 Class C — IoT | 0/2 — no `iot-ingest` deployed |
| 07 Phase 5 ledger | 3/18 — deployed image predates Phase 5 |
| 08 Cold chain | 2/12 — same stale image |

Since that run, `/api/batches/**` has been added to the gateway, and folder 08 moved
onto it. The test that used to assert a 404 now asserts the route works — it exists so
the route cannot be quietly dropped again.

Every failure above is the *deployment*, not the collection: the running
inventory-service returns 404 for `/stock/segments`, and there is no `iot-ingest` pod.
Rebuild and redeploy (`make build && make k8s-load && make k8s-up`) and folders 06–08
should go green.

Folder 02 passing 21/21 against a live system is the meaningful result — it means the
saga, the hold/commit/cancel lifecycle and the no-oversell invariant all behave as
documented, not merely as unit-tested.

## Why it is organised by request class

The folders are **A / A′ / B / async-B / C**, not one folder per service. That split is
the methodology spine of the study (`docs/metrics.md`), so arranging the collection to
match makes it executable documentation of the taxonomy: a folder that will not run is a
request class that is broken, and the failure names the class rather than a controller.

The assertions are aimed at **domain invariants**, not at HTTP plumbing. A test that only
checks for `200` passes against a service that returns the wrong order. So, for example:

| Test | What it actually protects |
|---|---|
| A′ resolves the order named in the question | mock-llm extracts the first integer from the **query**, not from retrieved context. If this drifts, Class A′ silently answers about the wrong entity and every A-vs-A′ number is meaningless. |
| stock is held, not consumed | `available` must fall while `quantity` does not. Confusing the two is exactly how a system oversells. |
| oversell is refused (409) | The no-oversell invariant under its pessimistic row lock. |
| variance is against the **frozen** book figure | A count measures against what was believed when it was raised, not against whatever stock did afterwards. |
| an unbalanced transfer is refused (422) | A transfer that does not balance creates or destroys stock silently. |
| a reversal cannot itself be reversed | Corrections stay one level deep and auditable. |
| exposure exceeded the budget | Cold chain is *cumulative over a window*, not an instantaneous threshold — the second decision shape the study needs. |

## State, and why it does not use the seeded SKUs

The collection creates its own customer and its own `SKU-T01`. It deliberately avoids:

- **`SKU-100/200/300`** — seeded stock that Class-A benchmark baselines are measured
  against;
- **`SKU-9xx`** — the disjoint partition Class C owns so its writes cannot contaminate
  Class A (`docs/iot/README.md` §6).

It still writes to the database. **Do not run it against a stack mid-benchmark.**

## One thing it pins that is not a pass

**`/api/stock/{sku}/position` returns 501 under `ERP_DEPTH=thin`.** There is no segment
model to aggregate, and 501 is the honest answer — a `200` full of zeroes would read as
"no stock" rather than "not enabled". Set `erp_depth=full` in the environment when the
stack runs with `ERP_DEPTH=full` and the test flips to asserting the real position.

## Expected failures that are not bugs

| Symptom | Cause |
|---|---|
| Class B returns `503` | `AI_FAILURE_MODE=fail_closed` with the AI layer down. The contrast between the two modes is a measured outcome, so the test accepts it. |
| A′ comes back `degraded` | Same, on the replacement path. The test then checks the caller is *told* it was degraded rather than being quietly given a wrong answer. |
| Async poll times out | Kafka or rag-worker is not up. The poll gives up after 20 attempts rather than hanging. |
| Cold-chain folder 404s on `{{inventory}}` | Running against k8s without port-forwarding 8084. |

## Adding to it

Keep new requests inside the folder for the request class they exercise. If a request
does not belong to a class, it probably belongs in `09 · Not-found and shape checks`.
Assert an invariant, not a status code — a status-code-only test is a test that a
controller exists, which the compiler already told you.
