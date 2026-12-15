# Experiment 4 — the transactional detection matrix

Two thirds of a row group, and the missing third is the part this application
exists to provide.

| | |
|---|---|
| Campaign | `transactional-detection-matrix` |
| Application | `erp-ai-hybrid` @ `4f1c2a6` **plus an uncommitted tree** |
| Fills | Table V, Transactional rows — **latency and error columns only** |
| Log entry | `campaign-log.md` run 006 |
| Artefacts | `results/transactional-detection-matrix/20260812-214012/` |
| Machine time | 15 runs, ~1.9 h |
| Status | complete for what it can measure |

Shared protocol and provenance rules: [`campaign.md`](campaign.md).

## Read this before running it

The transactional profile **inherits** the latency and error families from the
interactive one unchanged, and both are instrumented here. That inheritance is
what makes this row group comparable with
[experiment 3](experiment-interactive-detection-matrix.md).

The families that make the context *transactional* are not instrumented. All
three are `status: to-be-instrumented` in `slis/transactional.yaml`:

| Indicator | Needs |
|---|---|
| `compensation-rate` | `erp_saga_compensated_total` |
| `saga-completion-rate` | `erp_saga_committed_total` |
| `reservation-leak` | `erp_inventory_reserved_units`, and a corrected expression |

None of those names occurs anywhere in the ERP repository. The harness skips
them, records which it skipped in the run's provenance, and leaves the
context-specific column **unmeasured**. Unmeasured is not undetected, and it
must not be transcribed into the paper as one — the cells are marked `n/i`.

So the prediction this application is built to test — that a compensating saga
returns success at the API boundary, leaving the error column empty exactly
where a correctness indicator would fire — **is not tested by this campaign**.
It is still worth running, because an empty error column is only evidence if
the same faults populate it in a context where nothing compensates, and the
interactive group provides that comparison.

## What it measures

The transactional profile's own PromQL, evaluated against Prometheus, with two
substitutions declared in `faults/mappings/erp-ai-hybrid.yaml` and recorded
with the run:

1. **`service_name` → `exported_job`.** This deployment's collector does not
   convert resource attributes into labels, so service identity is carried by
   `exported_job`. Renaming the label does not change what the query measures.
2. **A route filter, `http_route="orders"`.** Without it the entry point's own
   actuator endpoints — health checks and the Prometheus scrape itself, several
   a minute — enter the same percentile and error ratio as the orders under
   test. The regulatory mapping scopes its indicator the same way.

**Micrometer's own histogram is not used.** This application publishes
`http_server_requests_seconds_count` without percentile buckets, so no windowed
percentile can be computed from the actuator endpoint at all. The OpenTelemetry
export does carry buckets. Worth recording as a property of the deployment: an
application can be thoroughly instrumented and still not support a percentile
from the endpoint an operator would reach for first.

## Mechanisms

Container-level equivalents, as in the regulatory campaign. **One target
throughout**: `inventory-service`, the last hop of the order saga and the one
whose failure a compensating transaction is supposed to handle.

| Fault | Mechanism |
|---|---|
| F1 | Toxiproxy `latency`, 100 ms + 50 ms jitter |
| F2 | Toxiproxy `reset_peer` at the 1.0 level |
| F3 | CPU load inside the container's cgroup |
| F4 | detached from the container network |
| F5 | `docker pause` — sockets stay open, nothing refused |

Both callers of inventory-service — the gateway and order-service — are routed
through the proxy, so F1 and F2 are properties of the dependency rather than of
one caller's view of it.

## Harness equipment in the deployment

In `faults/docker/erp-ai-hybrid.override.yml`, in force in every phase of every
run:

- **Toxiproxy** carrying the calls to inventory-service.
- **`GATEWAY_AUTH_ENABLED=false`**, so the offered load is one request rather
  than a login plus a request. Auth is a fixed cost or an experimental factor,
  never silently both.
- **`OTEL_METRIC_EXPORT_INTERVAL=5000`** on the gateway; the agent's default of
  60 s under one-minute rate windows cannot resolve a time-to-detect below
  about two minutes.

This application pins its own per-container CPU and memory limits, so unlike
the regulatory overlay the harness does not add them.

## The working tree

`git status` shows modified service code — the saga and circuit-breaker
instrumentation, in progress. The harness refuses to start in that state,
because the commit it would record no longer describes what runs. Two honest
ways forward:

1. **Commit first.** Preferred.
2. **`--allow-dirty "<reason>"`.** The diff is written next to the results and
   its SHA-256 recorded, so the run is reproducible from commit plus diff.

Either way `--build` matters: the images in the local daemon predate the tree,
so without a rebuild the run measures neither the commit nor the tree.

## How to run it

```bash
cd erp-ai-hybrid
python scripts/kb_campaign.py --check
python scripts/kb_campaign.py --build --allow-dirty "saga counters, in progress"
python scripts/kb_campaign.py --analyse
python scripts/kb_campaign.py --down        # stop the stack afterwards
```

## What it found

`n = 3` per cell, every injection verified, no run excluded.

| Fault | Latency | Error | Client failures | p99 during injection |
|---|---|---|---|---|
| F1 delay | no | no | 0 % | 0.25 s |
| F2 reset | **1 of 3, 10 s** | **yes, 5 s** | 100 % | 0.08 s |
| F3 CPU | **2 of 3, 153 s** | no | 0 % | 0.32 s |
| F4 partition | **yes, 13 s** | **yes, 23 s** | 100 % | 3.12 s |
| F5 stall | **yes, 10 s** | no | 100 % | 7.24 s |

Baseline p99 is 85–130 ms at about 0.4 orders/s.

**F1 is the sharpest calibration case in the suite.** Adding 100 ms to the last
saga hop raises the entry point's p99 from 85 ms to 248 ms — **14.4 baseline
standard deviations**, close to a tripling — and breaches nothing, because the
objective inherited from the interactive profile is 500 ms. Not one client
request fails. The same fault at the same magnitude was detected in TraceFlix,
whose baseline was 46 ms. One objective, one fault, one magnitude, opposite
verdicts, decided by headroom under a threshold neither application chose.

**F5 reproduces the regulatory pattern in a different context.** Pausing the
dependency fails every client request, the latency family detects it — and the
error family records nothing at all, because nobody returned an error.

**F4 is where this row group and the interactive one disagree, and the reason
matters.** Severing the same class of dependency was invisible to both families
in the interactive context and is caught by both here within 23 s. The
difference is not the context: this application's HTTP client fails fast or
completes slowly, while TraceFlix's gateway hangs indefinitely, so there the
requests were never recorded at all.

**Two cells breached in some repetitions and not others.** That is what a
threshold sitting inside the noise band looks like from outside, and it is
reported as a fraction rather than rounded into a verdict.

## Two instrument defects this campaign produced

**Reconnecting a container to a network does not restore its Compose DNS
aliases.** After the first F4 the service was reachable by address and
unresolvable by name, the saga failed for every subsequent run, and the
indicators went absent rather than bad. The mechanism now captures the aliases
before disconnecting, restores them, verifies, and records a clear-error if
they are missing. Run 004 used the same mechanism and is unaffected — its
indicators came from the service endpoint directly, and nothing in AML resolves
`case-management` by name at runtime.

**A killed campaign left an orphaned child injecting faults.** The wrapper
script was stopped; the `kb run` process it started survived and kept injecting
into the same stack while a second campaign was launched against it. Both
result directories were discarded and the campaign repeated from a clean stack.
Following it, `settle()` now fires **one real request and requires it to
succeed** before a run may start: a health endpoint reports on the service that
serves it, not on the path under test.
