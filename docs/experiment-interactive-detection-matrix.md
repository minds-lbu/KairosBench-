# Experiment 3 — the interactive detection matrix

The control row group, and the only campaign that uses **Chaos Mesh**, the
mechanism the paper declares, rather than a container-level equivalent.

| | |
|---|---|
| Campaign | `interactive-detection-matrix` |
| Application | `traceflix-platform` on the local Kubernetes cluster |
| Fills | Table V, Interactive row group |
| Log entry | `campaign-log.md` run 005 |
| Artefacts | `results/interactive-detection-matrix/20260812-193537/` |
| Machine time | 15 runs, ~2 h |
| Status | complete and reported |

Shared protocol and provenance rules: [`campaign.md`](campaign.md).

## The question

The suite's claim is that indicator families which work in the incumbent
context fail in the others. That claim is worth nothing unless they
demonstrably work **here**, against the same taxonomy on the same schedule.
This row group is the control the other three are read against.

It is also the only application in the suite with the topology the taxonomy
assumes: nine services with real fan-out, no shared datastore on the measured
path, and every fault applicable to a single target. Elsewhere the mechanism
forces a different target per fault; here it does not, so a difference between
rows is attributable to the fault alone.

## The live-mode gate — do not remove it

**Every number previously reported from this repository came from the `_synth`
telemetry simulator, not from the running cluster.** The harness refuses to
record a run unless `TF_LIVE=1` is set, the campaign script refuses to start
without it, and the assertion is written into every run's provenance. It is the
cheapest protection against publishing generated numbers as measured ones, and
this project has already been bitten by exactly that failure.

## What it measures

`slis/interactive.yaml`'s **own PromQL, unmodified**, evaluated against the
application's Prometheus. This application is instrumented by the OpenTelemetry
Java agent and exports through a collector, so it publishes the semantic
conventions under their own names and no translation is needed — the numbers
reported are produced by the same expressions the paper prints.

| Family | Indicator | Objective |
|---|---|---|
| latency | p99 at the root span | < 0.5 s |
| error | 5xx ratio | < 0.01 |
| saturation | throughput | **none** — context, not a detector |

The third family carries `objective: null`, so it cannot fill a cell by
declaration. In the incumbent context the context-specific indicator and the
general-purpose one coincide, which is why a single-context suite never had to
tell them apart.

## Mechanisms

Chaos Mesh, declared in `faults/mappings/traceflix-platform.yaml`. One target
throughout — `movie-service`, one hop below the entry point and itself calling
two further services, so a fault there is neither at the edge nor at a leaf.

| Fault | Chaos Mesh resource |
|---|---|
| F1 | NetworkChaos `delay`, 100 ms + 50 ms jitter |
| F2 | HTTPChaos `abort` on every request — the taxonomy's 1.0 level |
| F3 | StressChaos, 2 CPU workers at 95 % |
| F4 | NetworkChaos `partition`, both directions, gateway ↔ movie-service |
| F5 | NetworkChaos `loss` 100 % on the target's egress |

**F5 is not a partition.** Total loss on the target's egress means requests
still arrive and are still processed, and every reply is dropped: nothing is
refused, no connection is closed, and the caller waits on a dependency that is
working and silent.

Injection is verified from the Chaos Mesh resource's own status — the selector
must have matched something *and* every selected container must report
`Injected`. `AllInjected` alone is true of an experiment that selected no pods.

## The measurement configuration this campaign applies

The OpenTelemetry Java agent exports metrics **every 60 s by default**, and
every indicator in the profile is a `rate(...[1m])` on top of that. Left alone,
no time-to-detect below about two minutes can be resolved and every cell would
report the export interval rather than the fault. The campaign script sets the
gateway's `OTEL_METRIC_EXPORT_INTERVAL` to 5 s for the duration and restores it
afterwards, identically in every phase of every run.

Run with `--no-set-export-interval` to measure the deployment as it normally
stands, and expect coarse detection times.

The two load generators deployed alongside the application are **left running**
at roughly 5 requests/s, which is what makes a p99 over a one-minute window a
percentile rather than the maximum of a handful of samples. The harness adds
its own 2 requests per 5 s tick for a client-side view independent of anything
the system reports about itself.

## How to run it

```bash
cd traceflix-platform
$env:TF_LIVE = "1"                        # PowerShell; the gate is enforced
python scripts/kb_campaign.py --check     # cluster, pods, Chaos Mesh, gate
python scripts/kb_campaign.py             # ~2 h
python scripts/kb_campaign.py --analyse
```

The script owns the port-forwards into the namespace and supervises them: a
forward that dies three hours into a run takes the run with it, and the samples
it leaves behind look like an application that stopped answering rather than a
tunnel that closed. It adopts a port that is already in use rather than
restarting against it, and says which it did.

## What it found

`n = 3` per cell, every injection verified, no run excluded.

| Fault | Latency | Error | Client failures | p99 during injection | Throughput |
|---|---|---|---|---|---|
| F1 delay | **yes, 15 s** | no | 0 % | 0.70 s | 2.4 /s |
| F2 abort | no | **yes, 15 s** | **99 %** | 0.04 s | 0.8 /s |
| F3 CPU | no | no | 0 % | 0.05 s | 4.8 /s |
| F4 partition | no | no | **97 %** | 0.04 s | 0.8 /s |
| F5 stall | **yes, 67 s** | **yes, 67 s** | **97 %** | 6.7 s | 0.8 /s |

Baseline is about 5 requests/s at a p99 of 46 ms in every run.

**The incumbent context misses two of five faults, and one is catastrophic.**
Under F4, 97 % of client requests fail and neither objective-bearing family
breaches; latency reads 1.4 standard deviations *better* than baseline. A
histogram records a request when it finishes, a partition makes requests hang
rather than fail, and the percentile is therefore computed over the minority
that still complete. The only indicator that moves is throughput, which falls
from 5.0 to 0.8 requests/s and carries no objective.

**The latency family did breach under F4 — during recovery.** In all three
repetitions the p99 jumped to the histogram's top bucket as the backlog drained
after the fault was removed. An indicator that fires only once the fault is
gone is not a detection, and the harness records it separately as
`breached_only_in_recovery`.

**F2 and F5 separate two failure shapes that look identical from outside.**
Both fail ~98 % of client requests. An aborted request is a fast request, so
latency reads better than baseline and only the error family fires; a dropped
reply is a slow one, so both families fire, at 6.7 s.

This is a **partial falsification of H1**, which predicted the latency and
error columns would be populated throughout this group. They are populated for
three faults of five, and where they fail they fail for a reason that has
nothing to do with time-sensitivity context — which means a non-detection
elsewhere cannot be attributed to context without checking that the same fault
produced a completed response there too.

## Readings that need care

**`10 s` is a bound, not a measurement.** The OpenTelemetry histogram's largest
finite bucket is 10 seconds, so any percentile at or above it means "at least
10 s" and nothing more precise.

**Times-to-detect here are not comparable with the regulatory group's.** Every
indicator is a one-minute rate, so nothing can be detected faster than that
window allows, whatever the sampling interval. The regulatory indicators are
read from counters at the sampling interval.

## Two corrections this campaign forced

**The descriptor's request classes were not routable.** `/api/catalog/movies`,
`/api/search` and `/api/recommendations` all return 404 at the gateway. As
deployed the gateway exposes exactly one route, `GET /api/browse?userId=N`,
which fans out across all nine services **including recommendation-service** —
so there is no entry point that avoids the ML tier and the class cannot be
labelled A0. This costs the suite its A0/A1 separation for TraceFlix.

**A fault that Chaos Mesh reported as injected had no effect.** The first form
of F5 used `direction: from` with the caller as target; Chaos Mesh reported
`AllInjected=True` and every request continued to succeed. "The mechanism
reports success" and "the fault reached the system" are different claims, and
only the second licenses reading a cell.

## Provenance gap

The pods were deployed 22 days before this campaign from `traceflix/*:1.0.0`
images built at an unrecorded revision. The harness records the **image ID of
every workload measured**, which pins the bits; nothing pins them to a source
commit. This is the weakest provenance of any run in the log, and it is why
`apps/traceflix-platform.yaml` still reads
`commit: TBD-tag-the-repository-first`. Tag the repository, rebuild from the
tag, and re-run before this row group goes to a reviewer.
