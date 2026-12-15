# Experiment 5 — request-class characterisation

Not a fault campaign. Drive a request class, read its traces back, and three of
the paper's tables fall out of one measurement.

| | |
|---|---|
| Command | `kb classes <app>` |
| Applications | all three, driven one at a time |
| Fills | Table IV (topology), Table VI (architectural tax), Table VII (telemetry volume); §6.1 and §6.4 |
| Log entry | `campaign-log.md` run 007 |
| Artefacts | `results/classes/<app>/<timestamp>/classes.json` |
| Machine time | ~40 min across six classes |
| Status | complete and reported |

Shared protocol and provenance rules: [`campaign.md`](campaign.md).

## The questions

- **H3.** Does the classic computation:communication characterisation survive
  an LLM tier? The 2019 characterisation reports up to 36 % of the critical
  path in the network for a social-network service. Does that hold when a
  single inference span is on the path?
- **H4.** What does replacing a deterministic path with a model cost, in
  central tendency *and* in dispersion?
- **H5.** Do AI request classes emit markedly more telemetry than non-AI ones?

## What it does

For each request class in the descriptor:

1. warm up (discarded), then time `--requests` requests client-side;
2. wait for the exporter and ingester to flush;
3. search the trace store for that class's traces **within the driven window**,
   fetch each one, and reduce it to `TraceMetrics` plus telemetry volume;
4. report medians.

Two ERP classes share a root span name, because the gateway collapses both
routes onto one template. The class a trace belongs to is therefore decided by
the window it started in, and that filter is exact rather than padded —
searched with padding, then filtered on `startTimeUnixNano`.

Each class declares its own `trace_query` in the descriptor. The root span's
name is a property of the application's instrumentation, not something the
harness can infer from a URL.

## Two properties that decide what it can support

**The network share is only identifiable where client spans exist.** The
decomposition subtracts a server span's duration from its caller's client span.
Where the callee is uninstrumented — a database, a broker, a model endpoint —
there is nothing to subtract, and attributing the whole client span to network
would overstate it badly. Those spans are counted and reported as the unmatched
fraction; where it is large the network column is an upper bound. Where an
application emits **no** client spans at all the column is reported as absent,
not as zero: a zero would be a statement about the instrumentation dressed as
one about the system.

**Latency here is client-side.** It includes the harness's own request path,
which is constant across the classes being compared and cancels in the ratio
H4 asks for. It is not the same quantity as a server-side percentile and is
never pooled with one.

## How to run it

```bash
cd kairosbench
kb classes erp-ai-hybrid --requests 100 --warmup 10 --traces 30
kb classes erp-ai-hybrid --only A3-nl-lookup --only A2-assist --requests 40
TF_LIVE=1 kb classes traceflix-platform --requests 100
kb classes aml-platform --requests 100
```

One application at a time — they share a host, and a latency measured while
another application is under load measures the host. `--label` records what
configuration a measurement describes, which matters when comparing two runs of
the same classes.

## What it found

| App | Class | p50 ms | p95 ms | p99 ms | IQR | Hops | Depth | RPCs | Net % | Unm % | Spans | Bytes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| AML | A0 | 65.9 | 195.4 | 285.3 | 69.9 | 1 | 2 | 0 | — | — | 2 | 2 377 |
| ERP | A0 saga | 50.1 | 84.6 | 206.2 | 15.9 | 5 | 8 | 22 | 14.7 | 77.3 | 69 | 89 377 |
| ERP | A0 lookup | 11.4 | 29.5 | 33.3 | 10.5 | 2 | 6 | 2 | 20.2 | 50.0 | 7 | 17 598 |
| TraceFlix | A1 | 31.1 | 54.6 | 64.0 | 16.6 | 9 | 10 | 18 | **38.5** | 44.4 | 51 | 118 480 |
| ERP | A2 | 1 375.1 | 2 326.3 | 2 472.9 | 191.5 | 5 | 9 | 5 | **0.7** | 20.0 | 21 | 24 762 |
| ERP | A3 | 2 245.0 | 3 321.5 | 3 979.4 | 309.0 | 6 | 11 | 7 | **0.5** | 28.6 | 27 | 39 207 |

**The network share collapses once a model is on the path.** 38.5 % for the
non-AI interactive class — close to the 36 % of the 2019 characterisation,
which is the comparison this column exists to make — against 0.5 % and 0.7 %
for the two model classes. Optimising inter-service communication is worth
roughly what communication costs, so on an AI path it is worth almost nothing.
A suite-level ratio pooled across request classes would average 38 % and 0.5 %
into a number describing neither.

**The architectural tax is two orders of magnitude.** The same question, over
the same data, in the same deployment: 11.4 ms by identifier, 2 245 ms in
natural language. **197× at the median**, above 110× at both tails, and **29×
the interquartile range** — the model path's IQR alone is wider than the entire
deterministic distribution. Measured against a self-hosted model, which is the
honest configuration for a tax; a commercial endpoint would add network latency
to the same substitution.

**H5 does not survive.** AI classes emit *less* telemetry, not more: 27 spans
and 39 kB for the model lookup against 69 and 89 kB for the saga. Volume tracks
remote calls, not models — the saga issues twenty-two calls and each produces
spans, while the seconds the model lookup spends inside the model produce one
span however long they last. Per unit of *time* the ordering reverses (1.4
spans/ms for the saga against 0.012), so which class is costlier depends on
whether telemetry is budgeted per request or per second.

**Traversal bears little relation to declared size.** AML declares ten services
and its ingestion class touches one. ERP declares fourteen and its saga touches
five with twenty-two calls — more calls than services, because the saga
revisits its dependencies. Depth predicts critical-path length better than
fan-out: the saga issues twenty-two calls at depth eight and finishes in 50 ms;
the model lookup issues seven at depth eleven and takes 2.2 s.

## What it could not measure

- **The control application**: not checked out or deployed, so its row is
  absent from both tables rather than empty.
- **TraceFlix has no A0 class**: its gateway exposes one route and that route
  traverses the recommendation tier.
- **AML's network share**: its trace contains no client spans at all, so the
  split is not identifiable in either direction.
- **The A4 control-loop row** of Table VII: the AIOps tier was not deployed.
- **The overhead column** of Table VII — see below.

## The telemetry overhead column: attempted, not reported

Volume is one cost and slowdown is another. Isolating the second needs the same
classes measured with the SDK disabled, which needs the containers recreated —
and the run-to-run variation a restart introduces (JIT, pools refilling, a
model paged back in) turned out to be **larger than the effect**. With the SDK
disabled and a forty-request warm-up, the three ERP classes ran 76 %, 37 % and
168 % *slower* than the same classes with telemetry on.

Removing instrumentation cannot slow a system down, so those differences are
drift, and any overhead figure taken from them would be drift too. The column
is dashed and the requirement stated instead: a paired design alternating the
configuration several times within one session on a quiescent host, with
warm-up long enough that the restart is no longer visible, reporting the paired
difference rather than two independent medians.

The volume columns are unaffected — they are counted from the traces
themselves, not inferred from a comparison. The telemetry-off overlays are kept
at `faults/docker/*.notrace.yml` for whoever runs the paired design.
