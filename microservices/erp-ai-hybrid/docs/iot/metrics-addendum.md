# Metrics Addendum — IoT / Actuation Path

**Staging document.** Invariant #5 says a metric row lands in `docs/metrics.md` before or with
the code that collects it. These rows are drafted here while the IoT extension is still design
only; **move them into `docs/metrics.md` as each phase ships**, and delete them from here.

## Workload model extension

Two new request classes. Both are **machine-initiated** and both **write to ERP state** — that
is what distinguishes them from A/A′/B, all of which are user-initiated reads.

| Request class | Definition | Trigger | Comparison semantics |
|---|---|---|---|
| **C0** (rule actuation) | Telemetry discrepancy resolved by a deterministic threshold rule; no AI | `telemetry.discrepancy` | Absolute baseline for the actuation path |
| **C1** (AI actuation) | Same physical goal, resolved by a RAG decision over tolerance policy + reading history | Same | **Directly comparable to C0** — measures the architectural *and correctness* effect of AI in a write path |

C0↔C1 is the A↔A′ pairing applied to actuation: same input, same achievable outcome, one path
with AI. C0/C1 are never compared against A, B, or A′.

**Contamination control:** Class C operates only on a disjoint SKU partition (`SKU-9xx`).
Class-A saga runs must not read stock that Class C mutates.

## RQ1 — Architectural impact (additions)

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| Actuation-path hops | Unique `service.name` per trace, device → ERP write | Tempo via `trace_metrics.py` | Median + max, C0 vs C1 |
| Actuation-path depth | Longest parent→child chain, device-rooted | Same | Median, C0 vs C1 |
| Write-path coupling delta | AIS/ADS for inventory-service and order-service, with and without the IoT tier | Tempo service graph | Per-service table, 3 configurations (no IoT / C0 / C1) |

## RQ2 — Scalability (additions)

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| Ingest throughput | Envelopes/s accepted by iot-ingest with `seq`-gap rate < 0.1 % | iot-ingest actuator + edge dedupe counter | Max sustained, per configuration |
| Message loss | Fraction of `seq` values never observed downstream | Kafka consumer vs device counters | Per run; **must be reported, not assumed zero** |
| Ambient-load sensitivity | Δ p95 latency of Classes A / A′ / B at `IOT_RATE` ∈ {0, 1k, 10k} msg/s | Existing B1/B4 re-run under the new factor | Ratio vs `IOT_RATE=0`, per class |

The ambient-load row is the cheapest high-value addition in the whole extension: it reuses B1
and B4 unchanged and closes the "your system was otherwise idle" external-validity threat.

**Open-loop caveat:** k6 VUs are closed-loop; devices are open-loop and do not back off. The
existing saturation-point definition (RQ2) assumes closed-loop arrival and must be restated for
arrival-rate-driven load before C0/C1 numbers are reported.

## RQ3 — Communication patterns (additions)

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| Telemetry latency decomposition | Per-hop split: device→edge, edge→ingest, ingest→Kafka, Kafka→decision, decision→ERP write | Tempo span boundaries; device→edge bounded by SNTP error and reported separately | Median + p95 per hop |
| AI-call amplification | AI invocations per 1 000 telemetry envelopes | llm-gateway counter ÷ ingest counter | Per configuration and per triage policy |
| Protocol-boundary cost | Span duration across MQTT→Kafka translation in iot-ingest | Tempo | Median; compare against the HTTP→Kafka cost already measured in B6 |

## RQ4 — Emergent bottlenecks and correctness (additions)

The rows that only IoT makes definable. Physical ground truth turns `fail_open` from "free" into
something with a measurable price.

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| **Decision accuracy** | Fraction of C0/C1 decisions matching the oracle-labelled correct action | `device-sim` oracle scorer over `actuation.results` | Proportion + Wilson CI, per class, per failure mode, **per load level** |
| **Belief–truth divergence** | ∫\|ERP on-hand − physical truth\| dt, in unit·minutes | Oracle vs inventory-service state, sampled 1 Hz | Mean per run; the headline cost-of-outage number |
| **Time-to-reconcile** | Discrepancy onset → ERP state corrected | Oracle timestamp → `actuation.results` | Median, p95, per failure mode |
| **Unresolved backlog** | Depth of `telemetry.discrepancy` awaiting a decision | Kafka consumer lag | Max + slope during AI-layer fault (B5 window) |
| **Shed rate** | Fraction of telemetry-triggered assists dropped/aggregated under `AI_FAILURE_MODE=shed` | llm-gateway counter | Traded against decision accuracy on the same axes |

**Decision accuracy under load** is the point. Every latency-only evaluation implicitly assumes
correctness is load-invariant. With an oracle you can test that, and if accuracy degrades before
latency does, that is a finding on its own.

**Failure-mode reframing:** on a read path, `fail_open` yields a degraded answer string and
`fail_closed` yields an error. On a write path, `fail_open` yields an **unguided ERP mutation**
and `fail_closed` yields **growing physical divergence**. Both now have numbers, so the
fail_open/fail_closed contrast becomes latency-vs-correctness rather than latency-vs-availability.

## Collection change — edge forwarding moved off the MQTT callback thread

`edge-agent` used to POST to iot-ingest **synchronously inside the paho callback**. Paho
serialises callbacks on one network thread, so every forward blocked all MQTT processing for an
HTTP round trip — a fleet ceiling of roughly one envelope per round trip, reached by a 50-node
rig on its own. It also failed in the worst shape: while the callback blocked, QoS-1 PUBACKs
stalled, the broker retransmitted, and the extra duplicates made the callback busier still.

Forwarding now runs on worker threads **sharded by `device_id`** (`forwarder.py`). Round-robin
would have been wrong: iot-ingest reasons over `seq` history and how long a divergence has
stayed open, so reordering one device's stream corrupts precisely the temporal context that
separates C1 from C0. Sharding buys fleet parallelism while keeping each device serial.

Check these before comparing against any run collected earlier:

| Metric | Effect | Why |
|---|---|---|
| Service hops | **unchanged** | Same services, same call. |
| RPC count (RQ3) | **unchanged** | Still one POST per forwarded envelope; no new client spans. |
| Trace depth / span count | **unchanged** | The context captured on the MQTT thread is re-attached in the worker, so httpx's CLIENT span still parents to `edge.triage`. No span was added. |
| `edge.triage` **duration** | **narrower** | It now measures triage only; the forward is no longer inside it. End-to-end trace duration is unaffected — the HTTP span still ends at the same wall-clock instant. |

**Verify the stitching in Tempo before trusting any of it.** A parent whose span has already
ended is legal (the relationship is by SpanContext, not liveness), but this project has been
bitten by a thread/queue hand-off silently splitting a trace before — see the Kafka span-link
note in the README. Confirm device → `edge.triage` → HTTP → iot-ingest is still **one** trace.

Newly derivable and worth adding:

| Metric | Formal definition | Collection | Aggregation |
|---|---|---|---|
| Edge queue residence | HTTP client span start − `edge.triage` span end, same envelope | Tempo | Median, p95 per `IOT_RATE` level |
| Edge queue depth | Pending forwards at hand-off | `edge.queue_depth` span attribute; `/stats.forward.queue_depth` | Max + slope during a burst |
| Edge shed rate | Envelopes rejected because every shard was saturated ÷ triaged | `/stats.shed` | Per load level; **must be 0 in any run reported as lossless** |

The shed counter is the honest half of the fix. Under sustained overload the edge drops and
counts rather than blocking, because blocking would put the stall back on the MQTT thread and
restart the retransmit amplification. A run with a non-zero shed rate is a run where the edge,
not the AI layer, was the bottleneck — and it must be reported that way rather than averaged in.

## Two device-tier factors that must not be switched on silently

| Factor | Levels | What it moves |
|---|---|---|
| `MQTT_TLS` | `0` · `1` | A TLS handshake adds roughly a second to every broker reconnect. **Reconnect time is itself a reported metric** (RQ4 recovery time), so enabling transport security re-baselines it. It also raises device heap pressure, which interacts with the store-and-forward ring size. Report the level used; do not average across it. |
| Startup phase | phase-locked · staggered | Nodes powered from one rack boot together and, with an identical publish interval, heartbeat together forever. The resulting periodic burst is an artefact of the rig and lands directly in tail latency and queue depth. Offsets are now derived deterministically per device, so a repeated run reproduces the same arrival pattern. |

The second is the one to state explicitly in threats to validity. Any figure collected
before staggering was measured against a fleet publishing in lockstep — a load shape the
rig manufactured rather than one the architecture produces.

## New benchmarks

| Target | Benchmark | RQ | Notes |
|---|---|---|---|
| `make bench-b7` | B7 actuation path, C0 vs C1 | RQ1/RQ4 | Paired; ≥10 reps; repeat under `fail_open` / `fail_closed` / `shed` |
| `make bench-b8` | B8 ambient telemetry load | RQ2/RQ4 | Re-runs B1/B4 across `IOT_RATE`; no new load script logic |

Statistical treatment is unchanged: ≥10 reps, 60 s warm-up discarded, randomized order,
Mann-Whitney U + Cliff's delta via `scripts/stats_compare.py`. Accuracy proportions use Wilson
intervals rather than the latency machinery.

## Ecological-validity runs

The physical rig produces a small number of runs (order 10, not 10 000) reported in an
**appendix**, exactly as real-LLM runs are relative to `mock-llm`. Their purpose is to show the
simulator's distribution is not a fiction — report the distributional comparison
(device→edge latency, `seq`-gap rate, weight-noise SD), not a re-run of the full matrix.
