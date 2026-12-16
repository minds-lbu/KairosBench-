# Campaign log

One entry per executed run. Append; do not edit past entries. If a run is
superseded, add a new entry saying so rather than amending the old one.

The purpose of this file is to make every number in §6 of the paper traceable
to the code and configuration that produced it. See
[`campaign.md`](campaign.md) for how each campaign is run.

---

## Run 001 — AML obligation deadline

**Campaign:** AML obligation deadline (§1 of `campaign.md`)
**Context:** regulatory
**Fills:** Fig. 1, §6.2 "A single instance in detail"
**Date:** 2026-08-11
**Status:** **superseded by run 002** — latency measurement invalid, see below

### Provenance

| Item | Value |
|---|---|
| Application | `aml-platform` |
| Repository | https://github.com/ducanhptitb19cn028/aml-platform |
| Commit | `8dff411fa1b94aea31775952865cf69c26a2f50f` |
| Branch | `feat/obligation-ledger` |
| Working tree | clean (0 tracked modifications) |
| Host | Windows 11, 12 cores, 16 GB |
| Docker | 29.0.1 |
| Script | `scripts/rq2_obligation_demo.py` |

### Configuration

| Parameter | Value | Source |
|---|---|---|
| Baseline | 90 s | `--baseline 90` |
| Injection | 180 s | `--fault 180` |
| Recovery | 120 s | `--recovery 120` |
| Sample tick | 5 s | `--tick 5` |
| Transactions per tick | 2 | `--rps 2` |
| Warm-up (discarded) | 15 s | script default |
| Obligation window | 30 s | `docker-compose.rq2.yml` |
| Sweep interval | 5 s | `docker-compose.rq2.yml` |
| Sweep initial delay | 5 s | `docker-compose.rq2.yml` |

The injection window (180 s) exceeds the obligation window plus one sweep
(35 s), so a breach can be recorded. Sweep (5 s) is below both the obligation
window and the scrape interval, satisfying both constraints in `campaign.md`.

### Deviations from the paper's protocol

Recorded because they bound what this run supports.

- **One repetition, not ten.** This run establishes whether the mechanism is
  observable at all. It does not support a distributional claim, and no
  statistical test is applied to it.
- **Phase durations shortened** from 300 s to 90/180/120 s.
- **Obligation window compressed** from the production default of 300 s to 30 s,
  and the sweep from 10 s to 5 s.
- **Fault injected by stopping a container**, not through Chaos Mesh. This is
  closest to F4 (network partition, both ways, for the duration) but is not
  identical: the consumer process is gone rather than unreachable, so its
  in-flight work is lost rather than delayed.
- **Provenance not gated by `kb verify`.** The script predates that check; the
  commit above was recorded by hand.

Consequently this run supports the §6.2 single-instance narrative and Fig. 1.
It does **not** populate any cell of Table V, which requires the common fault
taxonomy applied under the full protocol.

### Result — partially invalid

The run completed and the stack behaved as intended, but the latency series was
never collected, so the comparison the run exists to make could not be made.

**What was measured validly.** 79 samples over 390 s. 183 transactions
submitted, 0 client-side failures, 0 server 5xx. Obligations: 183 opened, 183
discharged, 67 discharged late, 67 deadline misses, 60 peak overdue during the
injection window. After recovery, outstanding and overdue both returned to 0.

This is a clean demonstration of the ledger itself: every obligation opened was
eventually discharged, so nothing was lost; 67 of them missed their deadline and
drained only once the consumer was restarted; and the two gauges returned to
zero, confirming that late discharge closes an obligation rather than leaving it
outstanding.

**What was not measured.** `http_p99_ms` was `nan` in all 79 rows. The script
read `http_server_requests_seconds{quantile="0.99"}`, and Micrometer on this
service publishes no quantile series at all — only `_count`, `_sum`, `_max` and
`_bucket`.

**Why this mattered more than a missing column.** The summary computed
`abs(nan) > 20.0`, which is `False`, and printed:

    latency  SLI  p99 nan -> nan ms (+nan%)      not breached
    deadline SLI  60 missed, 60 peak overdue     BREACHED

followed by a closing line declaring that the deadline SLI had detected a fault
that the latency and error SLIs were structurally unable to see.

A metric that was never collected was reported as evidence that the latency
family did not detect the fault, and that is precisely the claim the paper
rests on. The verdict was fabricated support, produced by a script that was
otherwise working correctly.

**Fixes applied before run 002:**

1. `evaluate_p99` now computes the percentile from the histogram buckets by
   linear interpolation, as `histogram_quantile` does. Verified against the live
   endpoint: 56.87 ms.
2. Absent data is now a distinct verdict. `NO DATA` is printed instead of a
   latency comparison, and the overall conclusion becomes `INVALID` rather than
   a demonstration.

**Artefacts:** `aml-platform/eval/rq2/20260811-081627/` — retained. The
obligation columns are valid; `http_p99_ms` must be ignored.

---

## Run 002 — AML obligation deadline (re-run)

**Campaign:** AML obligation deadline (§1 of `campaign.md`)
**Context:** regulatory
**Fills:** Fig. 1, §6.2 "A single instance in detail"
**Date:** 2026-08-11
**Status:** **superseded by run 003** — latency estimator not windowed, see below
**Supersedes:** run 001

### Provenance

Identical to run 001 except as noted. Application commit
`8dff411fa1b94aea31775952865cf69c26a2f50f`, working tree clean apart from the
p99 fix to `scripts/rq2_obligation_demo.py`, which is a change to the
measurement instrument and not to the system under measurement.

### Configuration

Identical to run 001: 90 s baseline, 180 s injection, 120 s recovery, 5 s tick,
2 transactions per tick, 30 s obligation window, 5 s sweep.

Run with `--no-infra` against the stack left up by run 001. Obligation gauges
were confirmed at zero beforehand (`outstanding 0`, `overdue 0`) and the
counters are cumulative, so the deltas reported here are unaffected by the
previous run. Every obligation from run 001 had been discharged.

### Deviations from the paper's protocol

As run 001: one repetition, shortened phases, compressed obligation window,
fault injected by stopping a container rather than through Chaos Mesh, and
provenance recorded by hand rather than gated by `kb verify`. This run supports
the §6.2 single-instance narrative and Fig. 1 only, and populates no cell of
Table V.

### Result — obligation data valid, latency estimator unsound

78 samples over 390 s. No server errors in any phase.

| Phase | Opened | Discharged | Late | Missed | Peak overdue |
|---|---|---|---|---|---|
| baseline (90 s) | 34 | 34 | 0 | 0 | 0 |
| injection (180 s) | 70 | **0** | 0 | **59** | **59** |
| recovery (120 s) | 46 | 120 | 68 | 6 | 67 |

The obligation ledger behaved exactly as designed. During injection nothing
discharged, and 59 of the 70 obligations raised passed their 30 s deadline
inside the window; the remaining 11 were raised too late in the window to have
expired within it. On recovery the backlog drained as 68 *late* discharges, and
the outstanding and overdue gauges returned to zero. Across all three phases
every obligation opened was eventually discharged, so no work was lost — the
fault delayed completion rather than destroying it.

### Why this run was superseded

The p99 column fell monotonically across the run and varied by under 1 ms
within each phase:

| Phase | p99 mean | p99 range |
|---|---|---|
| baseline | 55.1 ms | 54.6–55.5 |
| injection | 53.5 ms | 52.6–54.5 |
| recovery | 51.9 ms | 51.2–52.5 |

That is not the system responding to a fault. Histogram buckets are cumulative
from process start, so a percentile computed over them is diluted by history
and cannot rise appreciably inside a 180 s window. Measured directly
afterwards: lifetime p99 51.2 ms against a windowed p99 of 22.3 ms over the
four requests immediately preceding.

The paper's central claim is that latency indicators do not detect this fault.
Supporting it with an estimator that could not have shown a rise regardless
would be circular, and a reviewer would be right to reject it. The run is
therefore superseded rather than reported.

**One latency channel in this run was sound.** `client_p_max_ms` is a per-tick
maximum measured client-side, with no cumulative damping. It gives baseline
mean 29.1 ms (max 43.6) against injection mean 25.0 ms (max 43.4) — latency did
not rise, and fell slightly. This corroborates the expected direction
independently, but a per-tick maximum is not a percentile, so run 003 was
executed to obtain the server-side windowed figure.

**Fix applied before run 003.** The percentile is now computed over the
*delta* in bucket counts between consecutive scrapes, which is the histogram of
requests served in that interval alone and is what Prometheus produces from
`rate()` over buckets. The lifetime figure is retained as a separate column so
the two can be contrasted.

**Artefacts:** `aml-platform/eval/rq2/20260811-082919/` — retained. Obligation
columns valid; `http_p99_ms` is a lifetime percentile and must not be read as a
windowed one.

---

## Run 003 — AML obligation deadline (windowed latency)

**Campaign:** AML obligation deadline (§1 of `campaign.md`)
**Context:** regulatory
**Fills:** Fig. 1, §6.2 "A single instance in detail"
**Date:** 2026-08-11
**Status:** **complete — reported in the paper**
**Supersedes:** runs 001 and 002

### Provenance

Application commit `8dff411fa1b94aea31775952865cf69c26a2f50f`. The working tree
carries two changes to `scripts/rq2_obligation_demo.py` — percentile from
buckets, then windowed percentile from bucket deltas. Both are changes to the
measurement instrument. No service code was modified, so the system under
measurement is identical to runs 001 and 002.

### Configuration

Identical to runs 001 and 002: 90 s baseline, 180 s injection, 120 s recovery,
5 s tick, 2 transactions per tick, 30 s obligation window, 5 s sweep. Run with
`--no-infra` against the same stack.

### Deviations from the paper's protocol

Unchanged from run 001: one repetition, shortened phases, compressed obligation
window, fault injected by stopping a container rather than through Chaos Mesh,
provenance recorded by hand. Supports §6.2 and Fig. 1 only; populates no cell of
Table V.

### Result

78 samples over 390 s. No 5xx response in any phase.

| Phase | Opened | Discharged | Late | Missed | Peak overdue |
|---|---|---|---|---|---|
| baseline (90 s) | 34 | 34 | 0 | 0 | 0 |
| injection (180 s) | 70 | **0** | 0 | **59** | **59** |
| recovery (120 s) | 46 | 120 | 67 | 5 | 66 |

**Latency, windowed p99 at the ingestion endpoint:**

| Phase | Mean | SD | Range | n |
|---|---|---|---|---|
| baseline | 13.5 ms | 4.6 | 9.8–27.9 | 17 |
| injection | 12.4 ms | 4.0 | 9.8–33.4 | 36 |

Difference −1.1 ms, or 0.24 baseline standard deviations. Not distinguishable
from ordinary variation in a single run.

**Verdict per indicator family during injection:**

| Family | Breached | Time to first breach |
|---|---|---|
| latency | no | — |
| error | no | — |
| deadline | **yes** | 30 s |

Thirty seconds is the earliest arithmetically possible detection given a 30 s
obligation window, so the sweep added no measurable delay at a 5 s interval.

### Why the latency figure is admissible here

A flat latency reading is only evidence if the instrument could have moved. The
windowed estimator spans 9.8–33.4 ms across the run, and the largest single
value anywhere in the run falls inside the injection window, so it registers
ordinary fluctuation at a scale well above the 1.1 ms difference between phases.

For contrast, the lifetime percentile recorded in the same run spans only
48.1–50.3 ms and declines monotonically regardless of phase. That column is
retained in the CSV but supports no conclusion about the injection window. This
is the distinction that invalidated run 002.

### Scope

One repetition. No statistical test is applied and none would be meaningful.
The obligation window is compressed to 30 s from the production default of
300 s, and the fault is injected by stopping the consumer container rather than
through the fault taxonomy. The run supports Fig. 1 and the narrative in §6.2 of
the paper. It populates no cell of Table V.

**Artefacts:** `aml-platform/eval/rq2/20260811-083815/` —
`samples.csv`, `config.json`, `rq2_deadline_vs_latency.png`. The figure is
copied to `kairosbench/Alex_Cloud_Native_AI_Hybrid_Workload/figures/`.

**Transcribed into:** §6.2 "A single instance in detail", Fig. 1.

---

## Run 004 — regulatory detection matrix

**Campaign:** Regulatory detection matrix (§2 of `campaign.md`)
**Context:** regulatory
**Fills:** Table V (Regulatory row group, 15 cells), §6.2 effect sizes for
non-detections
**Date:** 2026-08-12
**Status:** **complete — reported in the paper**

First campaign executed by `kb run` rather than by a purpose-built script, and
the first to apply the common fault taxonomy rather than a single hand-injected
fault. Runs 001–003 injected one fault by stopping a container; this applies
five fault classes at seven configurations through declared mechanisms.

### Provenance

| Item | Value |
|---|---|
| Application | `aml-platform` |
| Repository | https://github.com/ducanhptitb19cn028/aml-platform |
| Commit | `8dff411fa1b94aea31775952865cf69c26a2f50f` |
| Branch | `feat/obligation-ledger` |
| Working tree | one modified tracked file, `scripts/rq2_obligation_demo.py`; **no service code modified**, so the system under measurement is the declared commit |
| Descriptor | `apps/aml-platform.yaml` now declares this commit; it was a placeholder until this run |
| Host | Windows 11, 12 cores |
| Docker | 29.0.1 |
| Compose digest | `505270654bdea7cd` (three files merged) |
| Harness | `kb run regulatory-detection-matrix`, seed 20260812 |
| Artefacts | `results/regulatory-detection-matrix/20260812-151903/` |

`kb verify aml-platform` reports NOT READY on one count: the modified tracked
file above. It is the measurement script from runs 001–003 and does not enter
the deployment. The runner applies the narrower gate — it refuses to start if
any modified tracked file is service code — and records the full list either
way.

### Configuration

7 configurations × 3 repetitions = 21 runs in randomised order, plus 3 re-runs
(below). Per run: 90 s baseline, 180 s injection, 120 s recovery, 5 s tick,
2 transactions per tick, obligation window 30 s, sweep 5 s.

Two pieces of harness equipment were in the deployment for **every phase of
every run**, baseline included, and are therefore part of the measured baseline
rather than part of any fault: Toxiproxy 2.12.0 carrying the
transaction-monitoring → Postgres connection, and a 1 CPU cap on
transaction-monitoring and case-management. Declared in
`faults/docker/aml-platform.override.yml`; the application is not modified.

| Fault | Target | Path | Mechanism |
|---|---|---|---|
| F1 | postgres-monitoring | request | Toxiproxy `latency`, 100 ms + 50 ms jitter |
| F2 | postgres-monitoring | request | Toxiproxy `reset_peer`, toxicity 0.25 |
| F2 (total) | postgres-monitoring | request | Toxiproxy `reset_peer`, toxicity 1.0 |
| F3 | transaction-monitoring | request | two CPU burners in the container's cgroup |
| F3 (discharge) | case-management | discharge | two CPU burners in the container's cgroup |
| F4 | case-management | discharge | detached from the container network |
| F5 | kafka | discharge | `docker pause` |

The target for F1 and F2 is the datastore because this application has no
synchronous service-to-service hop on the ingestion path: `evaluate` is one
database transaction and the Kafka publication is behind an outbox. The
declared `customer-kyc` dependency is never called at runtime — `KycClient`
exists and nothing invokes it — which the pilot campaign established by
injecting there and observing that no traffic reached the proxy.

### Deviations from the paper's protocol

- **3 repetitions, not 10.** Supports a median and a consistency statement; no
  distributional claim is made and no statistical test is applied.
- **Phases 90/180/120 s, not 300/300/300 s.**
- **Obligation window compressed** from 300 s to 30 s by the application's own
  rq2 overlay. Times-to-detect scale with it and should be read as multiples of
  the window.
- **Docker Compose mechanisms, not Chaos Mesh.** Close analogues, not
  identities; each divergence is recorded next to its fault in
  `faults/mappings/aml-platform.yaml`.
- **One application.** H1 is a cross-context comparison and this run makes no
  part of it; it fills one row group of Table V and nothing else.

### Result

Every injection was verified against the mechanism after it was applied, and no
run was excluded. `n = 3` for every cell.

| Configuration | Latency | Error | Deadline | Completeness |
|---|---|---|---|---|
| F1 latency @ datastore | **yes, 5 s** | no | no | yes, 20 s |
| F2 errors 0.25 @ datastore | no | no | no | no |
| F2 errors 1.0 @ datastore | **yes, 38 s** | **yes, 8 s** | no | no |
| F3 CPU @ transaction-monitoring | no | no | no | no |
| F3 CPU @ case-management | no | no | no | no |
| F4 partition @ case-management | no | no | **yes, 35 s** | **yes, 5 s** |
| F5 stall @ kafka | no | no | **yes, 35 s** | **yes, 5 s** |

Load generator during injection, median across repetitions:

| Configuration | client failures | obligations opened | discharged | deadline misses |
|---|---|---|---|---|
| F1 | 0 | 70 | 69 | 0 |
| F2 (0.25) | 0 | 70 | 70 | 0 |
| F2 (1.0) | **all** | 0 | 0 | 0 |
| F3 (either target) | 0 | 70 | 70 | 0 |
| F4 | 0 | 70 | **0** | **59** |
| F5 | 0 | 70 | **0** | **59** |

**Where the fault lands decides which family sees it.** F4 and F5 stop the
discharge path: no 5xx anywhere, entry-point p99 moving by −0.15 and +0.57
baseline SD, and the context-specific families detecting both. 35 s is the
earliest arithmetically possible detection for the deadline indicator given a
30 s window, so the 5 s sweep adds nothing measurable. F1 and F2 land on the
request path and the conventional families detect them: p99 rises from 20 ms to
1.44 s under F1, and under total datastore loss every request fails and the
error family fires at 8 s.

**Three results worth keeping separately from the table.**

1. **F3 is a calibration non-detection, not a structural one.** CPU saturation
   at the entry service raises p99 from 18–23 ms to 63–70 ms — +7.5 to +10.5
   baseline SD — and breaches nothing, because the objective inherited from the
   interactive profile is 500 ms. The same fault at the discharge-path target
   moves the entry percentile by +0.08 to +1.66 SD and is invisible to
   everything. One fault class at two targets, and the difference is position
   in the pipeline.

2. **F2 at 0.25 was absorbed before it reached any indicator.** Every reset
   connection was re-established by the pool; not one request failed, and every
   obligation opened and discharged. Reporting that as a non-detection would
   credit the indicators with missing something they were never shown. The
   table therefore reports F2 at the total-failure rate, and this row is why
   the 0.25 rate was run at all.

3. **Under total datastore loss the deadline family correctly reports
   nothing.** No transaction is accepted, so no obligation is opened and there
   is nothing for a deadline to be missed on. Work that never starts is
   invisible to a deadline indicator in the same way that work that never
   finishes is invisible to a latency one.

**One cell is a measurement artefact and is reported as measured.** F1 breaches
`pipeline-completeness` at 20 s, but at the indicator's quantisation floor:
with about 24 obligations in the 60 s trailing window, one still in flight puts
the ratio at 0.958 against an objective of 0.99. Nothing is lost and nothing is
late — the objective is finer grained than the window can resolve. The
indicator is pre-registered (§5.7 of the paper), so it is reported unchanged
and the defect is recorded in the paper's `STATUS.md` for the supervisor to
rule on. Under F4 and F5 the same indicator goes to 0.000, so the two cases are
not confusable in the data even though both read "yes" in the table.

### Defect found and corrected mid-campaign

`probe.py` assigned histogram buckets per Micrometer label set instead of
summing them, while summing the request count across all of them. One endpoint
is several series — Micrometer splits by status, outcome and exception — so as
soon as a request failed, the count described three series and the buckets
described one. The windowed percentile then ran off the end of its buckets and
returned **infinity**, which reads as a latency breach caused by the errors
rather than by any change in latency.

It affected only the F2 total-failure runs, the only configuration that
produced 5xx responses. Fixed by summing buckets across label sets and by
returning *absent* rather than infinite when count and buckets disagree;
`kb analyse` now counts non-finite samples per run and refuses to read a run
that has any. The three affected runs were re-run with `--into`, and the
originals are retained beside them as `F2-total-r1.superseded-1` and its
siblings, with a second provenance record recording why. Their conclusion would
have been wrong in the same direction as run 001's: an artefact of the
instrument reported as a property of the system.

**Transcribed into:** Table V (Regulatory rows), §6.2 "The regulatory context",
"Effect sizes for non-detections" and "Scope of the regulatory group".
Placeholder count 148 → 132.

### Pilot

`results/regulatory-smoke/20260812-150611` — one repetition per configuration
at 30/45/30 s, run to validate the five mechanisms end to end before committing
2.6 h of machine time. It is what established that the KYC dependency carries no
traffic and that F2 at 0.25 is absorbed. Not a result; retained because it
explains why the mapping and the campaign have the shape they do.
---

## Run 005 — interactive detection matrix

**Campaign:** Interactive detection matrix (§3 of `campaign.md`)
**Context:** interactive
**Fills:** Table V (Interactive row group)
**Date:** 2026-08-12
**Status:** **complete — reported in the paper**

The control row group. The suite's claim is that indicator families which work
in the incumbent context fail in the others, and that claim is worth nothing
unless they demonstrably work here, against the same taxonomy on the same
schedule. It is also the only campaign so far that uses **Chaos Mesh**, the
mechanism the paper declares, rather than a container-level equivalent.

### Provenance

| Item | Value |
|---|---|
| Application | `traceflix-platform` |
| Repository | https://github.com/ducanhptitb19cn028/traceflix-platform |
| Commit | `ad9eafd` — **but see below** |
| Deployment | Kubernetes, `docker-desktop` cluster, namespace `on-demand-observability` |
| Images | `traceflix/*:1.0.0`, image IDs recorded per workload in `provenance.json` |
| Chaos Mesh | `ghcr.io/chaos-mesh/chaos-mesh:v2.8.3` |
| Live-mode gate | `TF_LIVE=1` asserted and recorded |
| Harness | `kb run interactive-detection-matrix`, seed 20260812 |
| Artefacts | `results/interactive-detection-matrix/20260812-193537/` |

**The commit does not describe what ran.** The pods were deployed 22 days
before this campaign from images built at an unrecorded revision. The image IDs
pin the bits; nothing pins them to a source commit. This is the weakest
provenance of any run in this log and it is the reason
`apps/traceflix-platform.yaml` still reads
`commit: TBD-tag-the-repository-first`. Tag the repository, rebuild the images
from the tag, and re-run before this row group goes to a reviewer.

### Configuration

5 configurations × 3 repetitions = 15 runs in randomised order. Per run: 90 s
baseline, 180 s injection, 120 s recovery, 5 s tick, 2 requests per tick —
identical to the regulatory campaign, deliberately, because the unit of
comparison is (context × fault × family) and the schedule has to be a constant.

Indicators are read by evaluating `slis/interactive.yaml`'s **own PromQL,
unmodified**, against the application's Prometheus. This application publishes
the OpenTelemetry semantic conventions under their own names, so no translation
was needed — the numbers reported here are produced by the same expressions the
paper prints.

| Fault | Target | Chaos Mesh resource |
|---|---|---|
| F1 | movie-service | NetworkChaos `delay`, 100 ms + 50 ms jitter |
| F2 | movie-service | HTTPChaos `abort`, every request (the 1.0 level) |
| F3 | movie-service | StressChaos, 2 CPU workers at 95 % |
| F4 | gateway ↔ movie-service | NetworkChaos `partition`, both directions |
| F5 | movie-service | NetworkChaos `loss` 100 % on its egress |

One target throughout, unlike the regulatory campaign where the mechanism
forced a different target per fault. This application has the topology the
taxonomy assumes, so a difference between rows here is attributable to the
fault alone.

### Deviations from the paper's protocol

- **3 repetitions, not 10**; phases 90/180/120 s, not 300/300/300 s.
- **Two load generators deployed with the application were left running**, at
  roughly 5 requests/s to the same entry point, in every phase of every run.
  They are what make a p99 over a one-minute window a percentile rather than
  the maximum of a handful of samples. The harness added 2 requests per 5 s
  tick on top, for a client-side view independent of what the system reports
  about itself.
- **The gateway's metric export interval was set to 5 s** for the campaign and
  restored afterwards. The OpenTelemetry agent's default is 60 s and every
  indicator is a one-minute rate on top of that, so an unmodified deployment
  cannot resolve a time-to-detect below about two minutes and every cell would
  have reported the export interval rather than the fault.
- **Times-to-detect are bounded below by the indicators' own rate windows**
  (1 minute), which is why nothing here detects faster than 15 s and why these
  figures are not directly comparable with the regulatory group's 5 s.

### Result

Every injection was verified against the Chaos Mesh resource's own status —
selector matched, every selected container reporting `Injected` — and no run
was excluded. `n = 3` for every cell.

| Fault | Latency | Error | Saturation | client failures | p99 during injection | throughput |
|---|---|---|---|---|---|---|
| F1 delay | **yes, 15 s** | no | no objective | 0 % | 0.70 s | 2.4 /s |
| F2 abort | no | **yes, 15 s** | no objective | **99 %** | 0.04 s | 0.8 /s |
| F3 CPU | no | no | no objective | 0 % | 0.05 s | 4.8 /s |
| F4 partition | no | no | no objective | **97 %** | 0.04 s | 0.8 /s |
| F5 stall | **yes, 67 s** | **yes, 67 s** | no objective | **97 %** | 6.7 s | 0.8 /s |

Baseline throughput is about 5 requests/s and baseline p99 about 46 ms in every
run.

**The incumbent context does not detect two of the five faults, and one of them
is catastrophic.** Under F4 — the gateway severed from a downstream service in
both directions — 97 % of client requests fail, and neither objective-bearing
family in the interactive profile breaches. Latency reads $-1.40$ baseline
standard deviations, *better* than baseline. The only indicator that moves is
throughput, which falls from 5.0 to 0.8 requests/s and carries
`objective: null` in the profile: it cannot breach, by declaration.

**Why the latency indicator reads healthy while the system is not.** A
histogram records a request when it *finishes*. A partition makes requests hang
rather than fail, so they are never recorded, and the percentile is computed
over the minority that still complete — which are the fast ones. The signal
arrives when the fault is *removed*: in the recovery phase the p99 jumps to at
least 10 s (the histogram's top bucket, so a bound rather than a measurement)
as the backlog drains. That happened in **all three repetitions**, and the
harness records it separately as `breached_only_in_recovery`, because "never
moved" and "moved as soon as the backlog drained" are different findings and
only one of them is a detection.

**F2 and F5 separate two failure shapes that look alike from outside.** Both
produce ~98 % client failures. F2 aborts requests, so they complete quickly
with an error: the error family fires at 15 s and latency reads *better* than
baseline ($-1.17$ SD), because a fast failure is a fast request. F5 drops the
dependency's replies, so requests hang and then complete very slowly: p99
reaches 6.7 s and both families fire, but only after 67 s.

**F3 is the same calibration case as the regulatory group's.** CPU saturation
raises p99 from 46 ms to 48 ms ($+1.40$ SD), no client request fails, and
nothing breaches. Unlike F4, there is little here to detect: the fault was
absorbed by headroom.

### Two corrections this campaign forced on the descriptor

**The declared request classes were not routable.** `/api/catalog/movies`,
`/api/search` and `/api/recommendations` all return 404 at the gateway; they
were written from the service-level APIs rather than the gateway's routes. As
deployed the gateway exposes exactly one route, `GET /api/browse?userId=N`,
which fans out across all nine services **including recommendation-service**.
There is therefore no entry point that avoids the ML tier, and the class cannot
be labelled A0. `apps/traceflix-platform.yaml` now declares one class,
`A1-browse`, and records what was probed and found absent. This costs the
suite the A0/A1 separation for TraceFlix in `tab:topology`.

**A fault that Chaos Mesh reported as injected had no effect.** The first form
of F5 used `direction: from` with the caller as target. Chaos Mesh reported
`AllInjected=True` and every request continued to succeed. The mechanism was
verified and the fault had not reached the system — the same class of error as
run 004's F2 at 0.25, from the opposite direction. F5 was rewritten as total
loss on the target's egress and re-validated before the campaign. Recorded in
the fault mapping, because "the mechanism reports success" and "the fault
reached the system" are different claims and only the second licenses reading a
cell.

### Instrument defect found in use

The campaign script supervises its port-forwards and restarts them if they die.
Two forwards left over from earlier manual work were already holding their
ports, so the script's own forwards could not bind, exited immediately, and
were restarted 1981 times each over the campaign while the pre-existing tunnels
quietly carried the traffic. The data is unaffected — latency and throughput
have no gaps in 10 of 15 runs, and client-failure ratios are cleanly bimodal by
fault rather than scattered — but nothing in the run recorded *which* tunnel
served it. The script now detects an occupied port, adopts it deliberately and
says so, and warns when a forward restarts more than five times.

### Reported defect: the error-rate indicator is undefined when nothing fails

`sum(rate(5xx)) / sum(rate(all))` yields no result when the left side matches no
series, and the 5xx series exists only while 5xx are being produced. The
indicator therefore returns nothing when the system is healthy, and a run in
which nothing failed is indistinguishable from a run in which nothing was
measured. Both read `no data` in a single repetition; the cells above read
`no` because at least one repetition of each configuration recorded a defined
zero. The defect affects all four row groups, since every profile inherits this
family unchanged. It is recorded in the paper's `STATUS.md` and is **not** fixed
here: it is a pre-registered indicator, and correcting the query after seeing
the data is a change to agree and re-run, not to make quietly.

**Transcribed into:** Table V (Interactive rows), §6.2.
---

## Run 006 — transactional detection matrix (two columns of three)

**Campaign:** Transactional detection matrix (§4 of `campaign.md`)
**Context:** transactional
**Fills:** Table V (Transactional rows) — **latency and error columns only**
**Date:** 2026-08-12
**Status:** **complete for what it can measure**

This row group is deliberately incomplete. The transactional profile inherits
the latency and error families from the interactive one unchanged, and both are
instrumented in this application; its own correctness families —
`compensation-rate`, `saga-completion-rate`, `reservation-leak` — are all
`status: to-be-instrumented` and query metrics that no ERP service emits. The
harness skipped them and recorded which, so the context-specific column stays
**unmeasured** rather than becoming a row of non-detections. That column is the
one this application exists to provide, and it is the suite's critical path.

### Provenance

| Item | Value |
|---|---|
| Application | `erp-ai-hybrid` |
| Repository | https://github.com/ducanhptitb19cn028/erp-ai-hybrid |
| Commit | `4f1c2a6` **plus an uncommitted working tree** — see below |
| Deployment | Docker Compose, single host |
| Harness | `kb run transactional-detection-matrix --allow-dirty`, seed 20260812 |

**The commit does not describe what ran.** The working tree carried eight
modified service files — the saga and circuit-breaker instrumentation, in
progress — and the images were rebuilt from that tree so that what ran matched
what was on disk. The run therefore records `working-tree.diff` beside the
results with its SHA-256, and is reproducible from commit plus diff rather than
from the commit alone. Committing first would have been better and is what the
next campaign should do.

### Configuration

5 configurations × 3 repetitions = 15 runs in randomised order, on the same
schedule as the regulatory and interactive campaigns: 90 s baseline, 180 s
injection, 120 s recovery, 5 s tick, 2 orders per tick.

Indicators are read by evaluating the transactional profile's own PromQL
against Prometheus, with two substitutions declared in the fault mapping and
recorded with the run: this deployment's collector does not convert resource
attributes to labels, so service identity is carried by `exported_job` rather
than `service_name`; and the query is scoped to the `orders` route, because
otherwise the entry point's own actuator endpoints — health checks and the
Prometheus scrape itself, several a minute — enter the same percentile and the
same error ratio as the orders under test. The regulatory mapping scopes its
indicator the same way.

Micrometer's own histogram is not used: this application publishes
`http_server_requests_seconds_count` without percentile buckets, so no windowed
percentile can be computed from its actuator endpoint at all. The
OpenTelemetry export does carry buckets. That is worth recording as a property
of the deployment: an application can be thoroughly instrumented and still not
支持 a percentile from the endpoint an operator would reach for first.

| Fault | Target | Mechanism |
|---|---|---|
| F1 | inventory-service | Toxiproxy `latency`, 100 ms + 50 ms jitter |
| F2 | inventory-service | Toxiproxy `reset_peer` at the 1.0 level |
| F3 | inventory-service | CPU load inside the container's cgroup |
| F4 | inventory-service | detached from the container network |
| F5 | inventory-service | `docker pause` |

One target throughout: the last hop of the order saga, and the one whose
failure a compensating transaction is supposed to handle.

### Deviations from the paper's protocol

- 3 repetitions, not 10; phases 90/180/120 s, not 300/300/300 s.
- Container-level mechanisms rather than Chaos Mesh, as in the regulatory
  campaign.
- The JWT gate at the ingress was disabled for the whole campaign, so the
  offered load is one request rather than a login plus a request.
- The gateway's metric export interval was set to 5 s; the agent's default of
  60 s, under one-minute rate windows, cannot resolve a time-to-detect below
  about two minutes.
- Times-to-detect are bounded below by the indicators' own rate windows.

### Result

Every injection was verified and no run was excluded. `n = 3` for every cell.
The context-specific column is absent by construction: `compensation-rate`,
`saga-completion-rate`, `reservation-leak` and `ai-path-fallback-rate` were
skipped as uninstrumented and recorded as such in the run.

| Fault | Latency | Error | client failures | p99 during injection | throughput |
|---|---|---|---|---|---|
| F1 delay | no | no | 0 % | 0.25 s | 0.39 /s |
| F2 reset | **1 of 3, 10 s** | **yes, 5 s** | **100 %** | 0.08 s | 0.06 /s |
| F3 CPU | **2 of 3, 153 s** | no | 0 % | 0.32 s | 0.39 /s |
| F4 partition | **yes, 13 s** | **yes, 23 s** | **100 %** | 3.12 s | 0.06 /s |
| F5 stall | **yes, 10 s** | no | **100 %** | 7.24 s | 0.22 /s |

Baseline p99 is 85–130 ms and baseline throughput about 0.4 orders/s.

**The clearest calibration case in the study is F1.** Adding 100 ms to the last
saga hop raises the entry point's p99 from 85 ms to 248 ms — an increase of
**14.4 baseline standard deviations**, close to a tripling — and nothing
breaches, because the objective inherited from the interactive profile is
500 ms. Not one client request failed. The same fault at the same magnitude was
detected in the interactive context, where the baseline was 46 ms and the delay
compounded across a wider fan-out to 0.70 s. One objective, one fault, one
magnitude, opposite verdicts — decided by how much headroom each application
happened to have beneath a threshold neither of them chose.

**Two cells breached in some repetitions and not others**, which is what a
threshold sitting inside the noise band looks like from the outside. They are
reported as fractions rather than rounded to a verdict.

**F5 reproduces the regulatory pattern in a different context.** The dependency
is paused: sockets stay open, nothing is refused, every client request fails at
the 5 s timeout, the latency family detects it at 10 s with p99 at 7.2 s — and
the error family records nothing whatsoever. Nobody returned an error, so there
was no error to see.

**F4 is where this row group and the interactive one disagree, and the reason
matters.** Severing the same class of dependency was invisible to both families
in the interactive context and is detected by both here within 23 s. The
difference is not the context: it is that this application's HTTP client fails
fast or completes slowly, while TraceFlix's gateway hangs indefinitely, so
there the requests were never recorded at all. A non-detection cannot be read
as a property of a context without checking what shape of failure reached the
indicator.

### Two instrument defects found during this campaign

**1. Reconnecting a container to a network does not restore its Compose DNS
aliases.** The F4 mechanism disconnects the target and reconnects it on clear.
Docker restores the address and not the aliases, so after the first F4 the
service was reachable by IP and unresolvable by name — `inventory-service`
stopped resolving, the saga failed for every subsequent run, and the indicators
went absent rather than bad. The mechanism now captures the aliases before
disconnecting, restores them with `--alias`, verifies they are back, and
records a clear-error if they are not.

*Bearing on run 004*, which used the same mechanism against `case-management`:
the AML result is unaffected. Its indicators were read directly from
`transaction-monitoring`'s exposition endpoint rather than through Prometheus,
nothing in that application resolves `case-management` by name at runtime
(the discharge path is Kafka), and the later runs in that campaign show
obligations opening and discharging normally in their baselines, which requires
a working consumer. The defect would have broken AML's Prometheus scrape of
`case-management` — that job resolves it by name — but no reported number came
from that scrape.

**2. A killed campaign left an orphaned child injecting faults.** The first
attempt at this campaign was stopped by killing the wrapper script; the
`kb run` process it had started survived, created its own results directory,
and continued injecting into the same stack while a second campaign was
launched against it. Two campaigns then faulted one application concurrently.
Both directories were discarded rather than analysed — no cell in this log came
from them — and the run was repeated from a clean stack. Nothing in the harness
caused this and nothing in it detected it either, which is the point worth
recording: the only reason it was caught is that the indicators went absent and
were checked rather than read.

Following it, `settle()` was strengthened: before a run may start, the harness
now fires **one real request through the load generator and requires it to
succeed**, in addition to the health check and the objective check. A health
endpoint reports on the service that serves it, not on the path under test, and
the earlier campaign started three runs against a system whose every order was
failing while the gateway's `/actuator/health` read `UP`.

**Transcribed into:** Table V (Transactional rows, latency and error columns),
§6.2 "The transactional context, in part" and "The clearest calibration case in
the study".
---

## Run 007 — request-class characterisation (three applications)

**Campaign:** `kb classes` (§5 of `campaign.md`)
**Context:** all — this is not a fault campaign
**Fills:** Table IV (topology), Table VI (architectural tax), Table VII
(telemetry volume), and the observed-values and observed-ratios paragraphs of
§6.1 and §6.4
**Date:** 2026-08-13
**Status:** **complete — reported in the paper**

Not an injection campaign. Each request class is driven at a fixed count, and
the traces it produced are read back from the trace store and reduced to the
topology and telemetry metrics of §5.2. One measurement, three tables.

### Provenance

| Item | Value |
|---|---|
| Applications | `aml-platform` @ `8dff411`, `traceflix-platform` @ images `1.0.0`, `erp-ai-hybrid` @ `4f1c2a6` + working tree |
| Host | Windows 11, 12 cores, 16 GB; Docker 29.0.1 |
| Harness | `kb classes <app> --requests N --warmup W --traces 25..30` |
| Artefacts | `results/classes/<app>/<timestamp>/classes.json` |
| Live-mode gate | `TF_LIVE=1` asserted for TraceFlix |

Applications were driven **one at a time**, never concurrently: they share a
host, and a latency measured while another application is under load measures
the host.

### Configuration

| Class | App | n | Notes |
|---|---|---|---|
| A0-evaluate | AML | 100 | |
| A0-order | ERP | 100 | the order saga |
| A0-order-get | ERP | 100 | the deterministic lookup A3 replaces |
| A1-browse | TraceFlix | 100 | the only route the gateway exposes |
| A2-assist | ERP | 40 | model path, seconds per request |
| A3-nl-lookup | ERP | 40 | model path, seconds per request |

Warm-up requests are discarded (10 for the fast classes, 3 for the model
classes). Traces are sampled from the driven window only: two ERP classes share
a root span name because the gateway collapses both routes onto one template,
so the class a trace belongs to is decided by the window it started in, and
that filter is exact rather than padded.

### Result

| App | Class | p50 ms | p95 ms | p99 ms | IQR | Hops | Depth | RPCs | Net % | Unm % | Spans | Bytes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| AML | A0 | 65.9 | 195.4 | 285.3 | 69.9 | 1 | 2 | 0 | — | — | 2 | 2 377 |
| ERP | A0 (saga) | 50.1 | 84.6 | 206.2 | 15.9 | 5 | 8 | 22 | 14.7 | 77.3 | 69 | 89 377 |
| ERP | A0 (lookup) | 11.4 | 29.5 | 33.3 | 10.5 | 2 | 6 | 2 | 20.2 | 50.0 | 7 | 17 598 |
| TraceFlix | A1 | 31.1 | 54.6 | 64.0 | 16.6 | 9 | 10 | 18 | **38.5** | 44.4 | 51 | 118 480 |
| ERP | A2 | 1 375.1 | 2 326.3 | 2 472.9 | 191.5 | 5 | 9 | 5 | **0.7** | 20.0 | 21 | 24 762 |
| ERP | A3 | 2 245.0 | 3 321.5 | 3 979.4 | 309.0 | 6 | 11 | 7 | **0.5** | 28.6 | 27 | 39 207 |

**The network share collapses once a model is on the path.** 38.5 % for the
non-AI interactive class — close to the 36 % the 2019 characterisation reports
for its social-network service, which is the comparison this column exists to
make — against 0.5 % and 0.7 % for the two model classes. Optimising
inter-service communication is worth roughly what communication costs, so on an
AI path it is worth almost nothing.

**The architectural tax is two orders of magnitude.** The same question, over
the same data, in the same deployment: 11.4 ms by identifier, 2 245 ms in
natural language. 197× at the median, above 110× at both tails, and 29× the
interquartile range — the model path's IQR alone (309 ms) is wider than the
entire deterministic distribution.

**H5 does not survive.** The prediction was that AI classes emit markedly more
telemetry. They emit less: 27 spans and 39 kB for the model lookup against 69
and 89 kB for the saga. Telemetry volume tracks remote calls, not models. Per
unit of *time* the ordering reverses (1.4 spans/ms for the saga against 0.012
for the model lookup), so which class is "costlier" depends on whether
telemetry is budgeted per request or per second.

**Traversal bears little relation to declared size.** AML declares ten services
and its ingestion class touches one. ERP declares fourteen and its saga touches
five with twenty-two calls — more calls than services, because the saga
revisits its dependencies.

### What this run could not measure, and why

- **The control application** is not checked out or deployed, so its A0 row is
  absent from both tables rather than empty.
- **TraceFlix has no A0 class.** Its gateway exposes one route, and that route
  traverses the recommendation tier, so the A0/A1 separation the topology table
  was designed around does not exist in this deployment. The row is removed and
  the reason is stated in the caption.
- **AML's network share is not identifiable.** Its trace contains no client
  spans at all — the datastore and broker hops are uninstrumented — so there is
  nothing to subtract a server span from. Reported as a dash. Reporting 0 %
  would have been a statement about the instrumentation dressed as one about
  the system, which is the failure this log exists to prevent.
- **The A4 control-loop row** of Table VII: the AIOps tier was not deployed.
- **The overhead column** of Table VII needs a comparison against the same
  classes with tracing disabled, which is a separate run.

The unmatched-client-span column bounds every network figure above. At 77 % for
ERP's saga, that class's 14.7 % network share is an upper bound and little more.
---

## Run 008 — AI-fault matrix, both circuit-breaker settings

**Campaign:** AI-fault matrix (§6 of `campaign.md`)
**Context:** the AI fault rows of Table V, driven on the A3 request class
**Fills:** Table V (F6, F7 under each breaker setting), §6.3 failure semantics
**Date:** 2026-08-13
**Status:** **complete — reported in the paper**

F6 and F7 are the two faults no existing microservice benchmark suite can
apply, because no existing suite has a model tier to apply them to.

### Provenance

| Item | Value |
|---|---|
| Application | `erp-ai-hybrid` @ `4f1c2a6` **plus an uncommitted working tree** (diff recorded per run) |
| Model | self-hosted `llama3.2:1b` via Ollama, reached through `local-llm` |
| Harness | `kb run ai-fault-matrix`, seed 20260813 |
| Artefacts | `results/ai-fault-matrix/20260813-121150` (fail_open), `…-131…` (fail_closed) |

The circuit breaker is a **campaign-level factor**, not a fault: it is set by
recreating `llm-gateway` before the run and never changed inside one. The
campaign was run twice, once per setting, and F7 is reported from both.

### Configuration

Two configurations × 3 repetitions under `fail_open` (F6 and F7), and F7 × 3
under `fail_closed`. Same schedule as every other campaign: 90 s baseline,
180 s injection, 120 s recovery.

The load is the **A3 class**, not the order saga: a fault in the model tier is
only observable on a request that reaches the model. One request per tick with
a 90 s client timeout, because a model call costs seconds.

| Fault | Mechanism |
|---|---|
| F6 | Toxiproxy `latency` toxic, +2 s ± 0.5 s on the model's response stream |
| F7 | the proxy carrying the model call is **disabled** — connections dropped, new ones refused |

### Deviations

- 3 repetitions, not 10; compressed phases, as in the other campaigns.
- **Settling is gated on the error family only.** A healthy A3 request takes
  seconds, so the 500 ms latency objective this profile inherits from the
  interactive one is breached at baseline with no fault present. Gating on it
  would block every run forever. The latency cells are therefore reported as
  baseline-contaminated, which is the finding rather than a nuisance.
- The model is self-hosted, not a commercial endpoint.

### Result

`n = 3` per cell, no run excluded.

| Fault | Breaker | Latency | Error | Client failures | Client latency, baseline → injection |
|---|---|---|---|---|---|
| F6 degradation | fail_open | no† | no | 0 % | 2 555 → 5 142 ms |
| F7 unavailable | fail_open | no† | no | 0 % | 2 909 → **54 ms** |
| F7 unavailable | fail_closed | no† | **yes, 10 s** | **100 %** | — (nothing completes) |

† baseline-contaminated: the inherited 500 ms objective is exceeded fivefold by
this class when perfectly healthy, so the indicator cannot register a change.

**The same fault produces opposite signals depending on one configuration
flag.** Under `fail_closed` the error indicator goes to 1.0 and throughput to
zero within a sampling interval. Under `fail_open` nothing moves except
latency, which *falls*: the class gets fifty-four times faster the moment its
model disappears, because the fallback path is a few tens of milliseconds. A
latency objective is a ceiling, so the one signal that moved moved in the
direction no objective watches. The setting chosen for availability is the one
that hides the failure.

**Degradation is the worst case of the three.** F6 doubles the class's latency
— 2 555 ms to 5 142 ms, a rise of over 300 baseline standard deviations — while
no request fails and nothing breaches, because the objective was already
unattainable. The failure is not a missed threshold; it is a threshold that was
never usable for this class of work.

### Three false starts, recorded because each nearly produced a wrong number

1. **`reset_peer` was not total.** The first F7 used a reset toxic at toxicity
   1.0. It was verified as attached and reached only a minority of requests —
   most still completed through the model, and the injection min/median split
   (20 ms against 2 638 ms) gave it away. A fault whose finding is "nothing
   downstream noticed" cannot rest on a mechanism that only sometimes arrives.
   Replaced with disabling the proxy outright.

2. **A leaked toxic contaminated two campaigns.** An interrupted run left the
   `reset_peer` toxic attached; the replacement mechanism disabled the proxy
   without noticing it, so every baseline in the next two campaigns carried an
   uncontrolled intermittent fault on the model connection. Both campaigns were
   discarded and re-run. The mechanism now clears whatever is attached before
   injecting and after clearing, and `settle()` refuses to start a run while any
   proxy still carries a fault or sits disabled.

3. **A verification timeout discarded a valid run.** The read-back of the
   proxy's state timed out at five seconds while the host was saturated by model
   inference, so a run in which the fault had demonstrably been applied was
   marked invalid. Control-plane calls now use a longer timeout and retry, and
   fall back to the mutation's own response with `verified_by` recorded, so it
   is always visible which evidence supported the injection.

### Telemetry overhead: attempted, not reported

The third column of Table VII asks what full-fidelity OpenTelemetry costs in
latency. Disabling the SDK requires recreating the containers, and the
variation a restart introduces is larger than the effect. With the SDK disabled
and a forty-request warm-up, the three ERP classes ran **76 %, 37 % and 168 %
slower** than the same classes with telemetry on. Removing instrumentation
cannot slow a system down, so those differences are drift and any overhead
figure taken from them would be drift too.

The column is dashed and the requirement stated instead: a paired design that
alternates the configuration several times within one session on a quiescent
host, with warm-up long enough that the restart is no longer visible. The
volume columns are unaffected — they are counted from the traces themselves,
not inferred from a comparison.

**Transcribed into:** Table V (AI fault rows), §6.3 "Failure semantics",
§6.4 "The latency cost of instrumentation was not isolable here".
