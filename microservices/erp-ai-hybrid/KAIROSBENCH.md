# KairosBench: the transactional context

This application is one of four in the [KairosBench](../../README.md) suite. It
contributes the **transactional** context — a millisecond-scale order saga —
and the AI classes **A2** (augmentation) and **A3** (replacement of a
deterministic path). This file covers what a campaign here produces today, what
it cannot produce yet and why, and how to run one. The shared protocol lives in
the harness, in [`docs/campaign.md`](../../docs/campaign.md).

Three experiments run against this application, each documented in full:

- [experiment 4 — the transactional detection matrix](../../docs/experiment-transactional-detection-matrix.md):
  the common taxonomy on the order saga. Fills two of three columns.
- [experiment 6 — the AI-fault matrix](../../docs/experiment-ai-fault-matrix.md):
  F6 and F7 crossed with the circuit breaker in front of the model tier.
- [experiment 5 — request-class characterisation](../../docs/experiment-request-class-characterisation.md):
  the architectural tax, 197x at the median.

> **The IoT/edge tier is out of scope (2026-08-13, supervisor's decision.)**
> `iot-ingest`, `edge-agent`, `mosquitto` and `device-sim` stay in the
> deployment and keep running — they are part of the application, and the
> measured saga should see a realistic neighbour — but no campaign exercises
> them, the streaming indicators are not instrumented, and the paper reports no
> streaming row group and no edge-versus-cloud placement result. Nothing below
> asks you to work on them.

    $env:KB_HOME = (Resolve-Path ..\..).Path   # PowerShell; bash: export KB_HOME=$(cd ../.. && pwd)
    python scripts/kb_campaign.py --check     # preconditions
    python scripts/kb_campaign.py             # the transactional matrix, ~2.6 h
    python scripts/kb_campaign.py --analyse   # cells from the runs on disk
    python scripts/kb_campaign.py --down      # stop the stack

## Read this before running anything

**A campaign here fills two thirds of a row group, and the missing third is the
part this application exists to provide.**

The transactional profile inherits the latency and error families from the
interactive one unchanged, and both are instrumented here — the harness reads
them through the OpenTelemetry semantic conventions and the profile's queries
run as written. Those two columns are measurable now.

The families that make the context *transactional* are not. All three are
`status: to-be-instrumented` in [`slis/transactional.yaml`](../../slis/transactional.yaml):

| Indicator | Needs |
|---|---|
| `compensation-rate` | `erp_saga_compensated_total` |
| `saga-completion-rate` | `erp_saga_committed_total` |
| `reservation-leak` | `erp_inventory_reserved_units` (and a corrected expression) |

None of those metric names occurs anywhere in this repository. The harness
skips the indicators, records which it skipped in the run's provenance, and
leaves the context-specific column **unmeasured**. Unmeasured is not
undetected, and it must not be transcribed into the paper as one.

The streaming context — the IoT tier's staleness and ingestion completeness —
is out of scope and has no campaign. It is not on this list and should not be
worked on.

So the prediction this application is built to test is the one it cannot test
yet: that a compensating saga returns success at the API boundary, so the error
column stays empty exactly where a correctness indicator would have fired.
Running the campaign today measures the first half of that sentence and leaves
the second unmeasured. It is still worth running, because an empty error column
is only evidence if the same faults populate it in a context where nothing
compensates, and the interactive row group provides that comparison.

## The working tree

`git status` currently shows modified service code — the saga and reservation
instrumentation, in progress. The harness refuses to start a campaign in that
state, because the commit it would record no longer describes what runs. Two
honest ways forward:

1. **Commit first.** Preferred. The commit then describes the run.
2. **`--allow-dirty "<reason>"`.** The diff is written next to the results and
   its SHA-256 recorded, so the run is reproducible from commit plus diff. The
   provenance says plainly that the declared commit does not describe what ran.

Whichever you choose, `--build` matters: the images in the local daemon predate
the working tree, so without a rebuild the run measures neither the commit nor
the tree.

## What a campaign here measures

`transactional-detection-matrix` applies the common fault taxonomy through
container-level mechanisms — Docker Compose here, where the taxonomy declares
Chaos Mesh for the Kubernetes deployment. Five configurations, three
repetitions, randomised order, on the same schedule as the other two campaigns.

| Fault | Target | Mechanism |
|---|---|---|
| F1 latency injection | inventory-service | Toxiproxy `latency`, 100 ms + 50 ms jitter |
| F2 error injection | inventory-service | Toxiproxy `reset_peer` at the 1.0 level |
| F3 resource exhaustion | inventory-service | CPU load inside the container's cgroup |
| F4 network partition | inventory-service | detached from the container network |
| F5 dependency stall | inventory-service | `docker pause` — sockets stay open, nothing is refused |

**One target throughout**: `inventory-service`, the last hop of the order saga
and the one whose failure a compensating transaction is supposed to handle.
Keeping it fixed means a difference between rows is attributable to the fault
rather than to where it landed. Both callers of inventory-service — the gateway
and order-service — are routed through the proxy, so F1 and F2 are properties
of the dependency rather than of one caller's view of it.

## What the harness changes about the deployment

All of it is in force in **every phase of every run, baseline included**, so it
is part of the measured baseline rather than part of any fault. It lives in
[`faults/docker/erp-ai-hybrid.override.yml`](../../faults/docker/erp-ai-hybrid.override.yml), not in this repository:

- **Toxiproxy** carrying the calls to inventory-service, so F1 and F2 can be
  injected on a connection rather than in application code.
- **`GATEWAY_AUTH_ENABLED=false`**, so the offered load is one request rather
  than a login plus a request. Auth is a fixed cost or an experimental factor,
  never silently both — this fixes it, and records that it did.
- **`OTEL_METRIC_EXPORT_INTERVAL=5000` on the gateway.** The agent's default is
  60 s and every indicator is a one-minute rate on top of that, so an
  unmodified deployment cannot resolve a time-to-detect below about two minutes
  and a cell would report the export interval rather than the fault.

This application already pins per-container CPU and memory limits itself, so
unlike the regulatory overlay the harness does not have to add them.

## What it found

Full detail, provenance and deviations: [`docs/campaign-log.md`](../../docs/campaign-log.md),
run 006. Three repetitions per configuration; the context-specific column is
absent by construction.

| Fault | Latency | Error | client failures | p99 during injection |
|---|---|---|---|---|
| F1 delay | no | no | 0 % | 0.25 s |
| F2 reset | 1 of 3, 10 s | **yes, 5 s** | 100 % | 0.08 s |
| F3 CPU | 2 of 3, 153 s | no | 0 % | 0.32 s |
| F4 partition | **yes, 13 s** | **yes, 23 s** | 100 % | 3.12 s |
| F5 stall | **yes, 10 s** | no | 100 % | 7.24 s |

**F1 is the sharpest calibration case in the suite.** Adding 100 ms to the last
saga hop raises the entry point's p99 from 85 ms to 248 ms — 14.4 baseline
standard deviations, close to a tripling — and breaches nothing, because the
objective inherited from the interactive profile is 500 ms. No client request
fails. The same fault was detected in TraceFlix, whose baseline was 46 ms. One
objective, one fault, one magnitude, opposite verdicts, decided by headroom
under a threshold neither application chose.

**F5 shows the pattern the regulatory application was built to expose, in a
different context.** Pausing the dependency fails every client request, the
latency family detects it — and the error family records nothing at all,
because nobody returned an error.

Two latency cells breached in some repetitions and not others. That is what a
threshold sitting inside the noise band looks like, and it is reported as a
fraction rather than rounded into a verdict.

## Reading the output

**`no data` is not `no`.** A histogram records a request when it finishes, so a
fault that makes requests hang empties the series rather than moving it. The
analysis reports `no data` and the diagnostics block reports what the client
saw from outside — that is the pair to read together.

**`throughput` cannot fill a cell.** It carries `objective: null` in the
profile: it is context, not a detector.

**Times-to-detect are bounded below by the indicator's own window.** Every
query here is a one-minute rate, so nothing can be detected faster than that,
whatever the sampling interval.

## What to do next, in order

1. **Emit the three transactional counters.** They are the critical path for
   the whole suite, not just for this application: two of four row groups in
   the detection matrix cannot be filled without them, and no amount of running
   substitutes.
2. **Settle the `reservation-leak` expression.** It does not currently compute:
   HELD and COMMITTED are disjoint, so the difference goes negative as commits
   accumulate and satisfies `< 1` forever. The gauges are implemented as named;
   what needs deciding is the expression and the objective. The hypotheses are
   pre-registered, so agree the change with the supervisor and record it before
   any run uses it.
3. **Tag the repository** and set `commit:` in `apps/erp-ai-hybrid.yaml`; it
   still reads `TBD-tag-the-repository-first`. The last campaign ran against an
   uncommitted tree and had to record a diff to stay reproducible.
4. **Re-run the transactional matrix** once the saga counters exist, so the
   third column is filled by the same campaign that filled the other two.

The IoT staleness gauge used to be item 3 on this list. It is not any more.
