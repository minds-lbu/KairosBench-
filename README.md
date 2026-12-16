# KairosBench

**An open-source, observability-aware benchmark suite of cloud-native AI-hybrid
microservice applications.**

KairosBench provides three purpose-built microservice applications that differ
in scale, in time-sensitivity context and in where AI sits in the architecture.
Every application is instrumented with OpenTelemetry. Beside them, the suite
provides a measurement harness, a common fault taxonomy and context-specific
indicator profiles. Together these measure **whether each injected fault is
observable** from the telemetry alone and, where it is not, why. Observability
is the measured outcome, not a property assumed of the system under test.

**Contents:** [Applications](#the-applications) ·
[Dimensions of variation](#dimensions-of-variation) ·
[Repository layout](#repository-layout) ·
[Getting started](#getting-started) ·
[Experiments and results](#experiments-and-results) ·
[Design rules](#design-rules) ·
[Known limitations](#known-limitations) ·
[Licence](#licence)

---

## The applications

Each application has its own folder under [`microservices/`](microservices/).
Its README is organised the same way in each case: a brief description, the
system architecture, a table of all services, and step-by-step deployment on
Kubernetes and Docker Compose.

| Application | Domain | Context | AI class | Services | Guide |
|---|---|---|---|---|---|
| **TraceFlix** | Media streaming front end | interactive | A1 | 9 | [`microservices/traceflix-platform/`](microservices/traceflix-platform/README.md) |
| **AML Platform** | Anti-money-laundering compliance | regulatory | A4 | 10 (3 domain + 7 control loop) | [`microservices/aml-platform/`](microservices/aml-platform/README.md) |
| **ERP AI-Hybrid** | Enterprise resource planning | transactional | A2, A3 | 14 (8 Java + 6 Python) | [`microservices/erp-ai-hybrid/`](microservices/erp-ai-hybrid/README.md) |
| *OpenTelemetry Demo* | E-commerce | interactive | A1 | 14 | third-party **control**, used unmodified: [opentelemetry-demo](https://github.com/open-telemetry/opentelemetry-demo) (release v1.2.1) |

|  | TraceFlix | AML Platform | ERP AI-Hybrid | OpenTelemetry Demo |
|---|---|---|---|---|
| Languages | Java, Python | Java, Python | Java, Python | 10+ |
| Communication | REST | REST, Kafka (outbox) | REST, Kafka | gRPC, HTTP, Kafka |
| Persistence | embedded database | PostgreSQL ×3 | PostgreSQL, vector store | PostgreSQL, Redis |
| Deployment | Kubernetes | Docker Compose, Kubernetes | Docker Compose, Kubernetes | Docker Compose, Kubernetes |
| Fault mechanism | Chaos Mesh | Chaos Mesh; Compose equivalents | Chaos Mesh; Compose equivalents | flagd (native) |
| Defining constraint | telemetry non-stationarity | no telemetry egress | model non-determinism | — |
| Licence | MIT | MIT | MIT | Apache-2.0 |

The service counts are the static counts declared by each application. The
number of services a request actually traverses is derived from its traces.

## Dimensions of variation

**Time-sensitivity contexts.** Each context decides which indicator can see a
failure:

| Context | Measured by |
|---|---|
| `interactive` | Tail latency of requests |
| `transactional` | Correctness of multi-service sagas |
| `regulatory` | Deadlines and auditability |
| `streaming` | Bounded staleness |

Existing microservice suites model the interactive context only.

**AI workload classes.**

| Class | Meaning |
|---|---|
| `A0` | No AI |
| `A1` | Classical inference on the critical path |
| `A2` | Language-model augmentation: a new capability with no non-AI baseline |
| `A3` | Language-model replacement of a deterministic path, directly comparable with it |
| `A4` | AI in the control loop: it consumes the telemetry of the system it manages |

No prior suite represents A3 or A4.

## Repository layout

```
microservices/         the three applications, one folder each, each with its own README
  traceflix-platform/  interactive context: nine-service media front end
  aml-platform/        regulatory context: AML services and the AIOps control loop
  erp-ai-hybrid/       transactional context: ERP order saga with language-model services
apps/*.yaml            application descriptors: the only coupling between harness and
                       application (context, AI class, request classes, lifecycle,
                       source repository and the commit results came from)
faults/taxonomy.yaml   one fault taxonomy, applied identically to every application
faults/mappings/       how each fault is produced against each deployment
faults/docker/         the Compose overlays and proxy configuration that fault
                       injection needs; the applications are not modified to be faulted
campaigns/*.yaml       what to run: faults, schedule, repetitions, seed
slis/                  context-specific indicator profiles (one file per context)
src/kairosbench/       the harness (HTTP + YAML only)
  backends/            Tempo (TraceQL) · Prometheus (PromQL) · Loki (LogQL)
  campaign.py          campaign runner: matrix, injection, verification, provenance
  probe.py             reads indicators off a running application
  analyse.py           turns runs into detection-matrix cells
  metrics.py           trace-derived metrics
  independence.py      dependency-overlap statistic across the applications
results/               per-campaign, per-run outputs, committed as evidence
docs/                  campaign runbook, one document per experiment, and the run log
tests/                 harness tests
```

The folders in `microservices/` are source snapshots of each application's own
repository, whose address is the `repo:` field of `apps/<app>.yaml`. To
reproduce a reported run exactly, check out the commit named in that
descriptor's `commit:` field.

## Getting started

**1. Deploy an application.** Follow §4 of its README:
[TraceFlix](microservices/traceflix-platform/README.md#4-deployment) ·
[AML Platform](microservices/aml-platform/README.md#4-deployment) ·
[ERP AI-Hybrid](microservices/erp-ai-hybrid/README.md#4-deployment).
Deploy one application at a time: running two together would make them
compete for the host's resources.

**2. Install the harness** (Python 3.11 or later):

```bash
make install           # installs the `kb` command
export KB_APPS_DIR=microservices      # the harness finds the applications here
make apps              # list the suite and each application's workload configuration
make verify            # backends, live-mode gates and provenance, per application
```

**3. Run a campaign.** Use the harness directly, or the application's own
script, which prepares the deployment first (see §5 of each application
README):

```bash
kb run <campaign> --dry-run    # show the randomised order without running it
kb run <campaign>              # execute the matrix
kb analyse <campaign>          # collapse the runs into detection-matrix cells
```

Other targets: `make independence` (dependency-overlap statistic),
`make check-isolation` (proves the harness imports no application code),
`make test` (harness tests). `make help` lists them all.

## Experiments and results

[`docs/campaign.md`](docs/campaign.md) is the runbook. Each experiment has its
own document, covering:
- what it measures;
- the fault mechanisms and any deviation from the taxonomy;
- how to run it;
- what it found;
- what it cannot support.

| # | Experiment | Application | Runs | Document | Results |
|---|---|---|---|---|---|
| 1 | AML obligation deadline | AML Platform | 3 | [doc](docs/experiment-obligation-deadline.md) | [`microservices/aml-platform/eval/rq2/`](microservices/aml-platform/eval/rq2/) |
| 2 | Regulatory detection matrix | AML Platform | 21 + 3 re-runs | [doc](docs/experiment-regulatory-detection-matrix.md) | [`results/regulatory-detection-matrix/`](results/regulatory-detection-matrix/) |
| 3 | Interactive detection matrix | TraceFlix | 15 | [doc](docs/experiment-interactive-detection-matrix.md) | [`results/interactive-detection-matrix/`](results/interactive-detection-matrix/) |
| 4 | Transactional detection matrix | ERP AI-Hybrid | 15 | [doc](docs/experiment-transactional-detection-matrix.md) | [`results/transactional-detection-matrix/`](results/transactional-detection-matrix/) |
| 5 | Request-class characterisation | all three | 6 request classes | [doc](docs/experiment-request-class-characterisation.md) | [`results/classes/`](results/classes/) |
| 6 | AI-fault matrix | ERP AI-Hybrid | 9, under two breaker settings | [doc](docs/experiment-ai-fault-matrix.md) | [`results/ai-fault-matrix/`](results/ai-fault-matrix/) |

[`docs/campaign-log.md`](docs/campaign-log.md) records every run that has been
executed: the commit and configuration that produced it, and the defects it
exposed. The log is append-only. A gap in a result is marked in place:
- a dash where the available instrumentation cannot identify the quantity;
- `n/i` where no application implements the indicator;
- an absent row where the application or tier was not deployed.

**What the measurements show.** Which indicator family detects a fault depends
on the form of failure that reaches it, not on the fault's name.

- **Interactive context.** A two-way network partition makes 97 % of client
  requests fail, yet neither latency nor error indicators breach. A percentile
  computed over completed requests never records a request that hangs. The
  same fault is detected within seconds where the caller fails fast.
- **Regulatory context.** Faults that halt asynchronous work move no latency
  or error indicator at all. Only the deadline indicators detect them.
- **AI on the request path.** The network's share of the critical path falls
  from 38.5 % to below 1 % once an inference span is on the path. Replacing a
  deterministic lookup with a model costs 197 times the median latency. Under
  a `fail_open` circuit breaker, losing the model entirely makes the system
  look **54 times faster**, while every conventional indicator stays silent.

## Design rules

**1. The harness imports no application code.** Its only contract with an
application is to emit OpenTelemetry using the agreed semantic conventions.
Everything else comes from a YAML descriptor in [`apps/`](apps/), or is read
back from Tempo, Prometheus and Loki over HTTP. `make check-isolation` enforces
the rule. It is also why the suite can include an application that we did not
write.

**2. The applications have independent lineage.** If a suite's applications
share one codebase, one tracer and one team's idioms, it cannot separate
properties of microservices from properties of its own implementation. The
three KairosBench applications were built independently, on different stacks
and with no shared code. A finding that replicates across all three is
therefore independent of the implementation. `make independence` measures this
claim instead of asserting it.

**3. The unit of comparison is `(context × fault × indicator)`, never one
application's throughput against another's.** The applications differ in
everything at once, so comparing their absolute performance would be unsound,
and no result here does so.

## Known limitations

- **Context-specific indicators that are not yet instrumented.** Indicators in
  [`slis/`](slis/) marked `status: to-be-instrumented` are not yet emitted by
  any application. They include the saga indicators of the transactional
  context. Where they are missing, the harness records the indicator as
  unmeasured, never as undetected.
- **Streaming context.** It is defined but out of scope. ERP AI-Hybrid's
  IoT/edge tier stays deployed, but no campaign exercises it.
- **Pinned commits.** `apps/aml-platform.yaml` names the commit its results
  came from. The TraceFlix and ERP AI-Hybrid descriptors still carry
  placeholders until those repositories are tagged.
- **TraceFlix live mode.** TraceFlix also contains a telemetry simulator. The
  harness refuses to record a TraceFlix run unless the live-mode gate
  (`TF_LIVE=1`) is set.
- **Host.** Every campaign runs on a single host, one application at a time.

## Licence

MIT, as are all three suite applications. The control application is
Apache-2.0. It is **linked, not vendored**: it is neither relicensed nor copied
into this repository.
