# The design space, and the rules that keep it sound

## Why the suite exists

Every existing microservice benchmark suite — TrainTicket, Sock Shop, Online
Boutique, µSuite, TeaStore, the OpenTelemetry Demo — occupies essentially one
cell of the space below: **interactive**, latency-critical, AI-free or
AI-as-leaf.

Two axes are held constant across all of them, and both matter:

**Time-sensitivity regime** — what "working correctly" means, in time.

| Regime | The obligation | What a fault looks like |
|---|---|---|
| `interactive` | respond fast | p99 rises |
| `transactional` | complete atomically | saga compensates — API still returns 200 |
| `regulatory` | discharge before a deadline, provably | nothing visible until the deadline passes |
| `streaming` | serve data no older than X | latency *improves* while data goes stale |

**AI workload class** — how AI enters the architecture.

| Class | Meaning | Reporting rule |
|---|---|---|
| `A0` | no AI | absolute baseline |
| `A1` | classical ML on/near the critical path | comparable to A0 |
| `A2` | LLM augmentation, net-new capability | **marginal cost only — never compare to A0** |
| `A3` | LLM replacement of a deterministic path | comparable to the path it replaced — this is the architectural tax |
| `A4` | AI in the control loop | consumes the telemetry of the system it manages |

`A2` has no baseline by construction. The harness enforces this: a descriptor
declaring both `ai_class: A2` and `comparable_to:` is rejected at load time
(`descriptor.py`), because that comparison is a category error and it would be
easy to make it accidentally in a results table.

---

## The unit of comparison

> **`(regime × fault × SLI)` — never app-vs-app throughput.**

The four applications differ in domain, language, scale, framework and
deployment simultaneously. Any claim of the form "app X is faster than app Y"
would be uninterpretable. No result in this suite makes one.

What *is* comparable: given the same fault from `faults/taxonomy.yaml`, injected
on the same schedule, which SLI family first registers a breach — and does that
answer change with the regime? That comparison is valid precisely because the
fault and the schedule are held identical while the regime varies.

---

## Exercising A4

`A4` (AI in the control loop) is not client-driven. There is no HTTP request
class that exercises it, because its input *is* the telemetry of the system it
manages. It is triggered by injecting a fault, not by sending a request.

Consequence: the AML platform's AIOps tier is measured on a different clock from
the other request classes — detection latency from fault onset, not response
latency from request arrival. Treat it as a separate table; do not merge it into
the per-request-class results.

There is also a reflexivity problem worth stating explicitly in the paper: the
AIOps tier emits its own telemetry, which enters the same pipeline it consumes.
Its observability cost must be counted in the telemetry-cost measurement, and its own faults are inside the
system under test.

---

## Uninstrumented callees

`metrics.from_trace` computes network time as
`Σ(client span duration − matching server span duration)`.

When a callee is uninstrumented — a database, a broker, an external LLM endpoint
— there is no matching server span, and the whole client span duration is
unattributable. Charging it to *network* would be badly wrong for exactly the
case the computation:communication characterisation cares about: an LLM call is almost entirely callee-side compute, and
counting it as network would manufacture the opposite of the expected result.

The harness therefore charges unmatched client spans to **application** time and
should report the unmatched fraction alongside every computation:communication figure. If that
fraction is large, the computation:communication split is weakly identified and
the claim must be softened accordingly.

---

## Known threats, recorded as they are found

### Base images are shared between AML and ERP (measured: Jaccard = 1.000)

`kb independence` reports **identical base images** between `aml-platform` and
`erp-ai-hybrid`, and 0.52 pip overlap between `aml-platform` and
`traceflix-platform`.

This partially qualifies the independent-lineage claim. It should be reported,
not hidden. The honest framing:

- Maven overlap is low (0.13–0.26) and pooled overlap is low (0.12–0.29), so the
  *application* stacks are genuinely independent.
- The *container base layer* and parts of the *Python tooling* are not.

So the claim that survives is: **the application implementations are independent;
the runtime substrate is partly shared.** Findings at the application level are
implementation-independent; findings that could plausibly be artefacts of the JVM
base image or a shared Python library are not, and must be flagged individually.

This is still far more independence than a single-repository suite can claim, and
it is stated as a measurement rather than an assertion — which is the whole point
of §3.2.

### The control app's backend must match

The OTel Demo ships its own collector and visualisation stack. If it is measured
through its own backend while the three suite members are measured through the
KairosBench stack, backend differences confound the comparison. Reconfigure its
collector to export to the KairosBench stack (`backend_parity` in its
descriptor).

### TraceFlix live-mode gate

Previously reported TraceFlix numbers came from the `_synth` simulator rather
than the cluster. `kb verify` refuses to record a run unless `TF_LIVE=1`. Do not
remove that gate for convenience.
