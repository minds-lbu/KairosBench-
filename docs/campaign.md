# Running the measurement campaign

This is the runbook for producing the numbers in §6 of the paper. It covers what
can be run today, what is blocked, and the steps for each.

Two rules govern everything here.

1. **No number enters the paper without a run behind it.** Placeholders stay red
   until a completed run produces the value. `Alex_Cloud_Native_AI_Hybrid_Workload/check_placeholders.py`
   enforces this.
2. **Every result records the commit that produced it.** The applications are
   separate repositories referenced by URL, so nothing records this
   automatically. See [Provenance](#provenance).

---

## Status: what is runnable

| Experiment | Context | State |
|---|---|---|
| **1. AML obligation deadline** | regulatory | **run** — campaign-log run 003 |
| **2. Regulatory detection matrix** | regulatory | **run** — run 004 |
| **3. Interactive detection matrix** | interactive | **run** — run 005 |
| **4. Transactional detection matrix** | transactional | **partial** — run 006; latency and error only, the context-specific families are not instrumented |
| **5. Request-class characterisation** | — | **run** — run 007; the overhead column could not be isolated |
| **6. AI-fault matrix** | — | **run** — run 008, both breaker settings |
| Streaming detection matrix | streaming | **out of scope** — the ERP edge tier is descoped (2026-08-13) |

The paper has no placeholders left: every quantity it reports came out of one
of the runs above. That is not the same as complete coverage — §7 below lists
what is still missing and why, and the paper marks each gap in place.

Each campaign runs against one application, on one host, one at a time. The
protocol fixes per-container resource limits and randomises order within a
campaign; running two applications at once would put them in contention and
make the comparison between their row groups a comparison of what else was
running.

### Blockers, in the order they must be cleared

1. **Two indicator families are not instrumented**, and between them they
   account for every `n/i` cell in Table V.

   - `slis/transactional.yaml` queries saga counters ERP does not emit
     (`erp_saga_compensated_total`, `erp_saga_committed_total`,
     `erp_inventory_reserved_units`). Five cells, and the prediction that
     application exists to test.
   - The AI rows need a quality indicator, `ai-path-fallback-rate`. Three
     cells — and experiment 6 showed it is the only family that would have
     detected the `fail_open` case, where a model vanished and every
     conventional indicator stayed silent while the system looked faster.

   This is the critical path and no amount of running clears it. The streaming
   family is in the same state and is no longer a blocker, because the tier
   that would emit it is out of scope; that row group is not reported at all
   rather than reported empty.
2. **The control application is not checked out.** `make clone` fetches it; it
   then needs `faults/mappings/otel-demo.yaml` written against its feature
   flags, and its collector repointed at the KairosBench backend.
3. **Two application commits are unpinned.** `apps/aml-platform.yaml` declares
   the commit its results came from. `traceflix-platform` and `erp-ai-hybrid`
   still read `commit: TBD-tag-the-repository-first`, and TraceFlix is measured
   from images whose source revision is not recorded anywhere.
4. **Three indicator defects are open**, each found by a campaign and each
   affecting cells already reported: the error-rate query is undefined when
   nothing fails, `pipeline-completeness` breaches at its own quantisation
   floor, and `reservation-leak` does not compute. All three are recorded in
   the paper's `STATUS.md`. They are pre-registered indicators, so they are
   reported as measured and corrected only by agreement.

Cleared since this file was written: `kb run` exists, with a campaign spec
format, a fault-mapping format per application, Chaos Mesh and container-level
mechanisms, and `kb analyse` to collapse runs into cells.

### Scale of the full campaign

From the protocol in §5 of the paper: 60 s warm-up, 300 s baseline, 300 s
injection, 300 s recovery is **960 s per run**. At ten repetitions across
roughly 30–40 configurations this is **80–107 hours** of continuous machine
time, before any re-runs. Randomised ordering and fixed per-container resource
limits rule out parallelising across applications on one host.

---

## The experiments

One file per experiment, each covering what it asks, what it measures, the
mechanisms and their deviations, how to run it, what it found and what it
cannot support. They are the reference; this file is the index, and
[`campaign-log.md`](campaign-log.md) is the append-only record of every
execution with full provenance.

### 1. AML obligation deadline

One fault, two indicator families, opposite verdicts, in the regulatory
context. The cheapest real result in the suite and the one that motivated the
rest. Produces Figure 1 and §6.2. Driven by a script that predates the harness.

→ [`experiment-obligation-deadline.md`](experiment-obligation-deadline.md)

### 2. Regulatory detection matrix

The common taxonomy applied to the deadline-bound context; the first campaign
executed by `kb run`. Seven configurations, three repetitions. Fills the
Regulatory row group of Table V.

→ [`experiment-regulatory-detection-matrix.md`](experiment-regulatory-detection-matrix.md)

### 3. Interactive detection matrix

The control row group, and the only campaign that uses Chaos Mesh — the
mechanism the paper declares — rather than a container-level equivalent. Fills
the Interactive row group.

→ [`experiment-interactive-detection-matrix.md`](experiment-interactive-detection-matrix.md)

### 4. Transactional detection matrix

Two thirds of a row group: the inherited latency and error families are
instrumented, the correctness families that make the context transactional are
not. The missing third is the part that application exists to provide.

→ [`experiment-transactional-detection-matrix.md`](experiment-transactional-detection-matrix.md)

### 5. Request-class characterisation

Not a fault campaign. Drive a class, read its traces back; three tables fall
out of one measurement — topology, architectural tax and telemetry volume.

→ [`experiment-request-class-characterisation.md`](experiment-request-class-characterisation.md)

### 6. AI-fault matrix

F6 and F7, the two faults no existing suite can apply, crossed with the circuit
breaker in front of the model tier. Fills the AI fault rows and §6.3.

→ [`experiment-ai-fault-matrix.md`](experiment-ai-fault-matrix.md)

### 7. The rest, and what blocks it

| Not yet run | Blocked on |
|---|---|
| Streaming row group | **out of scope** — the ERP edge tier is descoped (2026-08-13) |
| Transactional context-specific column | ERP emitting the three saga counters |
| AI quality column | ERP emitting `ai-path-fallback-rate` |
| Control-application rows | the app is not checked out; needs `faults/mappings/otel-demo.yaml` |
| A4 control-loop detection and telemetry | the AIOps tier was not deployed |
| Telemetry overhead column | a paired alternating design on a quiescent host |
| Everything, at ten repetitions | machine time; everything reported is three |

## Two pilots

Neither is a result and neither fills a cell. Both are kept because they
explain why the campaigns have the shape they do.

- `campaigns/regulatory-smoke.yaml` — one repetition per configuration at a
  fifth of the phase durations, run to prove the five mechanisms before
  committing hours. It established that AML's declared KYC dependency carries
  no runtime traffic, and that F2 at the 0.25 rate is absorbed entirely.
- `campaigns/interactive-smoke.yaml` — the same for Chaos Mesh. It caught an
  F5 that Chaos Mesh reported as injected while having no effect on any
  request.

## Provenance

Every reported number must be traceable to the code that produced it. Record,
per run: the application commit, the harness commit, image digests, host
specification, per-container resource limits, and every configuration value that
influences a reported quantity.

`kb verify <app>` checks the local checkout against the `commit:` declared in
the descriptor and refuses to record a run on a mismatch, on a placeholder, or
when tracked files are modified. The AML demo script predates that gate and does
not call it, so its provenance is recorded by hand in
[`campaign-log.md`](campaign-log.md).

`kb run` writes `provenance.json` itself, per campaign, with the application
commit and branch, the list of modified tracked files, a digest of the fully
merged compose configuration, the Docker version, the host, the schedule and the
randomised order. It refuses to start if any modified tracked file is service
code, since the declared commit would then not describe what runs; a modified
measurement script is recorded rather than refused, because it does not change
the system under measurement.

## Mapping results into the paper

| Experiment | Fills | State |
|---|---|---|
| 1. AML obligation deadline | Fig. 1, §6.2 "A single instance in detail" | **done**, run 003 |
| 2. Regulatory detection matrix | Table V, Regulatory rows | **done**, run 004 |
| 3. Interactive detection matrix | Table V, Interactive rows | **done**, run 005 |
| 4. Transactional detection matrix | Table V, Transactional rows (2 of 3 columns) | **done**, run 006 |
| 5. Request-class characterisation | Table IV, Table VI, Table VII volume columns; §6.1, §6.4 | **done**, run 007 |
| 6. AI-fault matrix | Table V, AI fault rows; §6.3 | **done**, run 008 |
| — | Table VII overhead column | not isolable; requires a paired design |
| — | Table V, Streaming rows | out of scope |

After transcribing, run `python Alex_Cloud_Native_AI_Hybrid_Workload/check_placeholders.py` to confirm the
count has dropped by the number of values filled, and
`python Alex_Cloud_Native_AI_Hybrid_Workload/proofread.py` to confirm nothing has broken in the rendered
output.
