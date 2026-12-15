# KairosBench

**An OpenTelemetry-native microservice benchmark suite spanning time-sensitivity
regimes and AI workload classes.**

Existing microservice benchmark suites hold two things constant: the workload is
interactive and latency-critical, and AI, where present, is a leaf. KairosBench
asks what changes when they vary — and whether, because every suite holds both
fixed, the field has quietly optimised for one corner of the design space.

> **Status: one context measured of four.** The applications exist and are
> instrumented. The harness runs campaigns, and the regulatory context has been
> measured end to end — `results/regulatory-detection-matrix/` and
> [`docs/campaign-log.md`](docs/campaign-log.md). The interactive, transactional
> and streaming contexts have not: two of their four indicator profiles are not
> emitted by any application yet, which is the critical path and is not a matter
> of running for longer. See [Open work](#open-work).

---

## The design space

| | TraceFlix | AML-Platform | ERP-AI-Hybrid | *OTel Demo* |
|---|---|---|---|---|
| **Role** | suite | suite | suite | ***control (third-party)*** |
| **Services** | 9 | 10 | ~15 + edge tier | ~15–20 |
| **Regime** | interactive | regulatory | mixed | interactive |
| **AI class** | A1 | A4 | A2 / A3 | A1 |
| **Languages** | Java, Python | Java, Python | Java, Python, TS, C++ | 10+ |
| **Comms** | REST | REST + Kafka | REST + Kafka + MQTT | gRPC + HTTP + Kafka |
| **Constraint** | concept drift | no telemetry egress | non-determinism | — |

**AI workload classes.** `A0` none · `A1` classical ML on the critical path ·
`A2` LLM augmentation (net-new, no baseline) · `A3` LLM replacement of a
deterministic path (directly comparable — measures the architectural tax) ·
`A4` AI in the control loop (consumes the telemetry of the system it manages).

`A3` and `A4` are not benchmarked anywhere in the existing literature.

**Time-sensitivity regimes.** `interactive` (tail latency) · `transactional`
(saga correctness) · `regulatory` (deadline + auditability) · `streaming`
(bounded staleness). Every prior suite is `interactive` only.

---

## The two design rules

**1. The harness imports no application code.**
Its only contract with an application is *"emit OpenTelemetry using these
semantic conventions."* Everything else arrives through a YAML descriptor in
[`apps/`](apps/) or is read back out of Tempo, Prometheus and Loki over HTTP.
Checked by `make check-isolation`.

This is why the suite can include an application we did not write, and it is why
the three suite members keep their **independent lineage** — vendoring a shared
harness library into them would reintroduce exactly the confound that
independence buys.

**2. Independent lineage is a feature, not an accident.**
A suite whose applications share one repository, one tracer and one team's idioms
cannot separate properties of microservices from properties of its own
implementation. The three KairosBench applications were built independently on
different stacks with no shared code, so **a finding that replicates across all
three is implementation-independent**. `make independence` measures that claim
rather than asserting it.

---

## The applications

Each application is its own repository. This one holds the instrument, the fault
taxonomy, the indicator profiles and the paper — it does not vendor them.

| Application | Role | Repository |
|---|---|---|
| **AML Platform** | suite — regulatory | https://github.com/ducanhptitb19cn028/aml-platform |
| **TraceFlix** | suite — interactive | https://github.com/ducanhptitb19cn028/traceflix-platform |
| **ERP AI-Hybrid** | suite — transactional / streaming | https://github.com/ducanhptitb19cn028/erp-ai-hybrid |
| **OpenTelemetry Demo** | **third-party control** | https://github.com/open-telemetry/opentelemetry-demo |

The harness expects them as sibling directories by default. `make clone`
fetches any that are missing; set `KB_APPS_DIR` if they live elsewhere.

This directory is not itself version-controlled. It holds the instrument, the
profiles and the paper; the applications it measures are versioned in the
repositories above.

Nothing records automatically which application state produced a result. Each
descriptor therefore declares a `commit:`, and `kb verify` checks the local
checkout against it and refuses to record a run that does not match.

## Layout

```
apps/*.yaml            descriptors — the only harness↔application coupling.
                       Design-space coordinates, request classes, lifecycle,
                       repository URL and the commit results came from.
faults/taxonomy.yaml   ONE fault taxonomy, applied identically to every app
faults/mappings/       how each fault is produced against one deployment —
                       the second and last coupling point
faults/docker/         the compose overlay and proxy configuration the
                       mechanisms need. Harness equipment: the applications
                       are not modified to be faulted
campaigns/*.yaml       what to run: faults, schedule, repetitions, seed
slis/                  regime-specific SLI profiles — this is the RQ2 argument
src/kairosbench/       the harness (HTTP + YAML; nothing else)
  backends/            Tempo (TraceQL) · Prometheus (PromQL) · Loki (LogQL)
  campaign.py          the runner: matrix, injection, verification, provenance
  probe.py             reads indicators off a running application
  analyse.py           runs -> detection-matrix cells
  metrics.py           trace-derived metrics
  independence.py      the section-3.2 statistic
Alex_Cloud_Native_AI_Hybrid_Workload/
                       the manuscript in Springer format for the Journal of
                       Cloud Computing, plus the scripts that build and check
                       it. main.tex is generated from sections/ by flatten.py,
                       because Springer requires a single .tex file.
results/               per-app, per-run outputs — committed as evidence
microservices/         the three applications, one folder each:
  aml-platform/        regulatory (AML) pipeline
  erp-ai-hybrid/       transactional ERP with AI services
  traceflix-platform/  interactive streaming platform
```

The applications in `microservices/` are source snapshots of their own
repositories (see `repo:` in each `apps/*.yaml`). To run campaigns against
them, set `KB_APPS_DIR=microservices`.

## Quickstart

```bash
make clone           # clone any application not already beside this repo
make install         # install the harness (kb)
make apps            # list the suite and its design-space coordinates
make pin             # show what each application is checked out at
make verify          # backends, live-mode gates, provenance — per app
make independence    # dependency-overlap statistic

kb run <campaign> --dry-run   # the randomised order, without running it
kb run <campaign>             # execute the matrix
kb analyse <campaign>         # collapse the runs into cells
```

## What has been measured

| Campaign | Application | Runs | Fills |
|---|---|---|---|
| AML obligation deadline | AML | 3 | Fig. 1, the §6.2 illustration |
| Regulatory detection matrix | AML | 21 + 3 re-runs | Table V, Regulatory rows |
| Interactive detection matrix | TraceFlix | 15 | Table V, Interactive rows |
| Transactional detection matrix | ERP | 15 | Table V, Transactional rows (2 of 3 columns) |
| Request-class characterisation | all three | 6 classes | Tables IV, VI, VII |
| AI-fault matrix | ERP | 9, two breaker settings | Table V, AI rows; §6.3 |

**The paper has no placeholders left.** Every quantity in it came out of a run
recorded in [`docs/campaign-log.md`](docs/campaign-log.md). Gaps that remain are
marked in place rather than left pending: a dash where a quantity is not
identifiable from the available instrumentation, `n/i` where the indicator is
not implemented in any application, and an absent row where the application or
tier was not deployed.

**What the measurements show.** Which indicator family sees a fault is decided
by the shape of failure that reaches it, not by the fault's name. A two-way
partition fails 97 % of client requests in the interactive context while
neither objective-bearing family breaches, because a percentile over completed
requests never records a request that hangs — and the same fault is caught in
seconds where the caller fails fast. In the regulatory context, faults that
arrest asynchronous work move no latency or error indicator at all. On the AI
axis: the network share of the critical path collapses from 38.5 % to below
1 % once an inference span is on the path, replacing a deterministic lookup
with a model costs 197× the median latency, and under a `fail_open` breaker
losing the model entirely makes the system look **54× faster** while every
conventional indicator stays silent.

## Running a campaign

[`docs/campaign.md`](docs/campaign.md) is the index: what is runnable today,
what is blocked and in what order the blockers must clear.

**Each experiment has its own file beside it**, covering what it asks, what it
measures, the mechanisms and how they deviate from the declared taxonomy, how
to run it, what it found, and what it cannot support:

| | |
|---|---|
| 1 | [`experiment-obligation-deadline.md`](docs/experiment-obligation-deadline.md) |
| 2 | [`experiment-regulatory-detection-matrix.md`](docs/experiment-regulatory-detection-matrix.md) |
| 3 | [`experiment-interactive-detection-matrix.md`](docs/experiment-interactive-detection-matrix.md) |
| 4 | [`experiment-transactional-detection-matrix.md`](docs/experiment-transactional-detection-matrix.md) |
| 5 | [`experiment-request-class-characterisation.md`](docs/experiment-request-class-characterisation.md) |
| 6 | [`experiment-ai-fault-matrix.md`](docs/experiment-ai-fault-matrix.md) |

[`docs/campaign-log.md`](docs/campaign-log.md) records every run that has
actually been executed, with the commit and configuration that produced it, and
the defects each one exposed. It is append-only.

## Research questions

| | Question | Status |
|---|---|---|
| **RQ1** | Does the classic computation:communication characterisation survive an LLM tier? | metrics implemented, uncollected |
| **RQ2** | Does time-sensitivity regime determine which SLI can see a fault? | regulatory context measured; three contexts blocked on SLIs |
| **RQ3** | How does an LLM/RAG tier change tail-at-scale and failure propagation? | factors declared in descriptors |
| **RQ4** | What does full-fidelity OpenTelemetry cost per request class? | `metrics.telemetry_cost` implemented |
| **RQ5** | Edge rule vs cloud LLM — where should the decision run? | **out of scope** — ERP's edge tier is descoped |

**The unit of comparison is `(regime × fault × SLI)` — never app-vs-app
throughput.** The applications differ in everything at once; comparing their
absolute performance would be unsound, and no result here does so.

## Open work

Ordered. Item 1 blocks everything downstream.

1. **Instrument the regime-specific SLIs.** Every SLI in `slis/` marked
   `status: to-be-instrumented` does not exist yet in the applications. They are
   the entire point of RQ2 — without them the suite can produce the regulatory
   row group and latency numbers for the rest, which is close to the
   single-regime result it exists to challenge.
2. **Write a fault mapping per application.** `faults/mappings/aml-platform.yaml`
   is the only one. Each needs Chaos Mesh for the Kubernetes deployments and
   flagd for the control app, expressed in the same declarative form so the
   taxonomy stays common.
3. **Tag a release in the two unpinned application repositories.**
   `aml-platform` now declares the commit its results came from;
   `traceflix-platform` and `erp-ai-hybrid` still carry placeholders, so `main`
   moves under them and their results would not be reproducible.
4. **Run the TraceFlix live campaign (`TF_LIVE=1`).** Its previously reported
   numbers came from a simulator; `kb verify` refuses to record a run without
   the live-mode gate satisfied.
5. Collect the topology and telemetry-cost tables, which need trace-side and
   collector-side accounting rather than fault injection.
6. Decide where the instrument is released, and record it in the paper's
   Availability section — currently a placeholder.

## Licence

MIT — as are all three suite applications. The control application is
Apache-2.0 and is **linked, not vendored** — it is neither relicensed nor
copied into this repository.
