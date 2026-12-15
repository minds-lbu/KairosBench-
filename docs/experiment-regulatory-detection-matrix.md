# Experiment 2 — the regulatory detection matrix

The common fault taxonomy applied to the deadline-bound context, and the first
campaign executed by `kb run` rather than by a purpose-built script.

| | |
|---|---|
| Campaign | `regulatory-detection-matrix` |
| Application | `aml-platform` @ `8dff411` (regulatory context) |
| Fills | Table V, Regulatory row group (15 cells); §6.2 effect sizes |
| Log entry | `campaign-log.md` run 004 |
| Artefacts | `results/regulatory-detection-matrix/20260812-151903/` |
| Machine time | 21 runs + 3 re-runs, ~3.5 h |
| Status | complete and reported |

Shared protocol and provenance rules: [`campaign.md`](campaign.md).

## The question

Which indicator family sees which fault, when the context is deadline-bound?
H1 predicts that the latency and error families — carried over unchanged from
the interactive profile, so they are literally the same measurements — are
substantially empty here, while the deadline and completeness families are
populated.

## What it measures

Indicators are read by scraping `transaction-monitoring`'s exposition endpoint
directly. This application publishes the OpenTelemetry conventions under
Micrometer's names, so the translation is declared in
`faults/mappings/aml-platform.yaml` rather than assumed, and the objectives
come from the profiles rather than from the mapping:

| Family | Indicator | Objective | Source |
|---|---|---|---|
| latency | windowed p99 at the ingestion endpoint | < 500 ms | `slis/interactive.yaml` |
| error | 5xx ratio | < 0.01 | `slis/interactive.yaml` |
| deadline | `aml_obligations_overdue` | == 0 | `slis/regulatory.yaml` |
| completeness | discharged/opened over a 60 s trailing window | ≥ 0.99 | `slis/regulatory.yaml` |

The completeness window must exceed the obligation window (30 s) or the ratio
describes the sampling rather than the pipeline: an obligation opened now
discharges about one window later, so a per-tick ratio of the two counters is
noise and a 0/0 tick is not a completeness failure.

## Mechanisms

Docker Compose equivalents of the taxonomy's Chaos Mesh faults, because the
campaign runs on the single-host testbed. Declared per fault in
`faults/mappings/aml-platform.yaml`.

| Fault | Target | Path | Mechanism |
|---|---|---|---|
| F1 | postgres-monitoring | request | Toxiproxy `latency`, 100 ms + 50 ms jitter |
| F2 | postgres-monitoring | request | Toxiproxy `reset_peer`, at 0.25 **and** 1.0 |
| F3 | transaction-monitoring | request | CPU burners in the container's cgroup |
| F3 | case-management | discharge | same, on the other end of the pipeline |
| F4 | case-management | discharge | detached from the container network |
| F5 | kafka | discharge | `docker pause` — sockets stay open, nothing refused |

**Why the datastore is the target of F1 and F2.** This application has no
synchronous service-to-service hop on the ingestion path: `evaluate` is one
database transaction and the Kafka publication is behind an outbox. The
declared dependency on `customer-kyc` is never called at runtime — `KycClient`
exists and nothing invokes it — so the first version of this mapping injected a
fault that reached nothing.

**Why F3 runs at two targets.** One on the synchronous request path, one on the
asynchronous discharge path. Without the pair, a difference between rows could
be attributed to where the fault landed rather than to what it was.

## Harness equipment in the deployment

In force in **every phase of every run**, baseline included, so it is part of
the measured baseline rather than part of any fault. It lives in
`faults/docker/aml-platform.override.yml`, not in the application:

- **Toxiproxy** carrying transaction-monitoring → Postgres.
- **A 1 CPU cap** on transaction-monitoring and case-management, without which
  a burner competes with the JVM for twelve host cores and produces no
  measurable pressure.

## How to run it

```bash
cd aml-platform
python scripts/kb_campaign.py --check          # preconditions
python scripts/kb_campaign.py                  # ~2.6 h
python scripts/kb_campaign.py --analyse        # cells from the runs on disk
```

`--only F5` restricts to one fault, `--reps N` overrides the repetition count,
`--fresh` recreates volumes so no obligation from an earlier run is outstanding.

## What it found

`n = 3` per cell, every injection verified, no run excluded.

| Fault | Latency | Error | Deadline | Completeness |
|---|---|---|---|---|
| F1 latency @ datastore | **yes, 5 s** | no | no | yes, 20 s |
| F2 errors 0.25 @ datastore | no | no | no | no |
| F2 errors 1.0 @ datastore | **yes, 38 s** | **yes, 8 s** | no | no |
| F3 CPU @ transaction-monitoring | no | no | no | no |
| F3 CPU @ case-management | no | no | no | no |
| F4 partition @ case-management | no | no | **yes, 35 s** | **yes, 5 s** |
| F5 stall @ kafka | no | no | **yes, 35 s** | **yes, 5 s** |

**Where the fault lands decides which family sees it.** F4 and F5 arrest the
discharge path: no 5xx anywhere, entry-point p99 moving by −0.15 and +0.57
baseline SD, and only the context-specific families detecting them. 35 s is the
earliest arithmetically possible detection for the deadline indicator given a
30 s window.

**F1 and F2 land on the request path and the conventional families work.** p99
rises from 20 ms to 1.44 s under F1; under total datastore loss the error
family fires at 8 s.

**Under total datastore loss the deadline family correctly reports nothing.**
No transaction is accepted, so no obligation is opened, and there is nothing
for a deadline to be missed on. Work that never starts is invisible to a
deadline indicator in the same way that work that never finishes is invisible
to a latency one.

**F3 is a calibration non-detection, not a structural one.** CPU saturation at
the entry service raises p99 from 18–23 ms to 63–70 ms — **+7.5 to +10.5
baseline SD** — and breaches nothing, because the objective inherited from the
interactive profile is 500 ms. The same fault at the discharge-path target
moves the entry percentile by +0.08 to +1.66 SD and is invisible to everything.

## Two readings that need care

**F2 at 0.25 was absorbed before it reached any indicator.** Every reset
connection was re-established by the pool; not one request failed, and every
obligation opened and discharged. Reporting that as a non-detection would
credit the indicators with missing something they were never shown. The paper
therefore reports the F2 row at the total-failure rate, and this row is why the
0.25 rate was run at all.

**F1's completeness detection is at the indicator's quantisation floor.** With
about 24 obligations in the trailing window, a single one still in flight puts
the ratio at 0.958 against an objective of 0.99. Nothing is lost and nothing is
late. Under F4 and F5 the same indicator goes to 0.000, so the two cases are
not confusable in the data even though both read "yes". The defect is recorded
in the paper's `STATUS.md`; the indicator is pre-registered, so it is reported
as measured rather than quietly re-specified.

## What it cannot support

3 repetitions, not 10. Phases 90/180/120 s, not 300/300/300 s. Obligation
window compressed to 30 s, so times-to-detect scale with it and are better read
as multiples of the window than as seconds. Docker Compose mechanisms rather
than Chaos Mesh. One application, so the cross-context comparison in H1 is not
made here — it is made against
[experiment 3](experiment-interactive-detection-matrix.md) and
[experiment 4](experiment-transactional-detection-matrix.md).
