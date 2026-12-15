# Experiment 6 — the AI-fault matrix

The two faults no existing microservice benchmark suite can apply, because no
existing suite has a model tier to apply them to.

| | |
|---|---|
| Campaign | `ai-fault-matrix` |
| Application | `erp-ai-hybrid`, driven on the A3 request class |
| Fills | Table V, AI fault rows; §6.3 failure semantics |
| Log entry | `campaign-log.md` run 008 |
| Artefacts | `results/ai-fault-matrix/20260813-121150` (fail_open) and the fail_closed set beside it |
| Machine time | 9 runs across two breaker settings, ~1.3 h |
| Status | complete and reported |

Shared protocol and provenance rules: [`campaign.md`](campaign.md).

## The question

F7 makes the model endpoint unavailable. What that produces at the API boundary
depends on the circuit breaker in front of it: under `fail_open` the caller
proceeds without the model and the request succeeds with a degraded answer,
under `fail_closed` it fails and availability indicators record it. The same
fault, opposite signals, decided by a configuration choice — which is H6, and
more generally the question of whether a setting chosen for availability can
suppress the signal that a fault occurred at all.

F6 is the case in between: the model degrades without failing.

## The breaker is a factor, not a fault

It is fixed for a whole campaign and never changed inside one. Changing it
requires recreating `llm-gateway`, and a mid-campaign restart would make the
comparison a comparison of restarts. Run the campaign **twice**:

```bash
cd erp-ai-hybrid
python scripts/kb_campaign.py --campaign ai-fault-matrix --failure-mode fail_open
python scripts/kb_campaign.py --campaign ai-fault-matrix --failure-mode fail_closed --only F7
```

F7 is reported from both. F6 does not interact with the breaker and is reported
from the `fail_open` campaign.

## What it measures, and one thing it cannot

The transactional profile's inherited latency and error families, as in
[experiment 4](experiment-transactional-detection-matrix.md). The
context-specific family for these rows would be *quality* —
`ai-path-fallback-rate` — and it is `status: to-be-instrumented`, so those
cells are marked `n/i`. It is the indicator that would have detected the
`fail_open` case, where nothing else did.

**Settling is gated on the error family only**, declared in the campaign spec.
A healthy A3 request takes seconds, so the 500 ms latency objective this
profile inherits from the interactive one is **in breach at baseline with no
fault present**. Gating on it would block every run forever. The latency cells
are consequently reported as baseline-contaminated — which is the finding, not
a nuisance to be suppressed: an objective carried unchanged across contexts can
be unattainable for a request class in its healthy state, and an indicator
always in breach detects nothing.

## The load

The **A3 class**, not the order saga: a fault in the model tier is only
observable on a request that reaches the model. One request per tick with a
90 s client timeout, because a model call costs seconds — the tick stretches to
whatever a request costs, and that is recorded per sample rather than assumed.

## Mechanisms

Both injected on the connection carrying the model call, through a Toxiproxy
entry declared in `faults/docker/toxiproxy-erp.json` and pointed at by
`rag-service`'s `LLM_URL`.

| Fault | Mechanism |
|---|---|
| F6 | Toxiproxy `latency` toxic, +2 s ± 0.5 s on the model's response stream |
| F7 | the proxy carrying the model call is **disabled** — connections dropped, new ones refused |

The model is a self-hosted `llama3.2:1b` via Ollama, not a commercial endpoint.

## What it found

`n = 3` per cell, no run excluded.

| Fault | Breaker | Latency | Error | Client failures | Client latency, baseline → injection |
|---|---|---|---|---|---|
| F6 degradation | fail_open | no† | no | 0 % | 2 555 → 5 142 ms |
| F7 unavailable | fail_open | no† | no | 0 % | 2 909 → **54 ms** |
| F7 unavailable | fail_closed | no† | **yes, 10 s** | **100 %** | nothing completes |

† baseline-contaminated: the inherited 500 ms objective is exceeded fivefold by
this class when perfectly healthy, so the indicator cannot register a change.

**The same fault produces opposite signals depending on one flag.** Under
`fail_closed` the error indicator goes to 1.0 and throughput to zero within a
sampling interval. Under `fail_open` nothing moves except latency, which
*falls*: the class becomes **fifty-four times faster** the moment its model
disappears, because the fallback path costs a few tens of milliseconds. A
latency objective is a ceiling, so the one signal that moved moved in the
direction no objective watches. The setting chosen for availability is the one
that hides the failure.

Every AI-path request during the `fail_open` injection window was served
without the model — the endpoint was unreachable throughout and every request
nonetheless returned successfully. Under `fail_closed` none was, because none
completed at all.

**Degradation is the worst of the three.** F6 doubles the class's latency while
no request fails and nothing breaches, because the objective was already
unattainable. The failure is not a missed threshold; it is a threshold that was
never usable for this class of work.

## Three false starts, recorded because each nearly produced a wrong number

**1. `reset_peer` was not total.** The first F7 used a reset toxic at toxicity
1.0. It was verified as attached and reached only a minority of requests — most
still completed through the model, and the injection min/median split (20 ms
against 2 638 ms) gave it away. A fault whose finding is "nothing downstream
noticed" cannot rest on a mechanism that only sometimes arrives. Replaced with
disabling the proxy outright.

**2. A leaked toxic contaminated two campaigns.** An interrupted run left the
`reset_peer` toxic attached; the replacement mechanism disabled the proxy
without noticing it, so every baseline in the next two campaigns carried an
uncontrolled intermittent fault on the model connection. Both were discarded
and re-run. The mechanism now clears whatever is attached before injecting and
after clearing, and `settle()` refuses to start a run while any proxy still
carries a fault or sits disabled.

**3. A verification timeout discarded a valid run.** The read-back of the
proxy's state timed out at five seconds while the host was saturated by model
inference, so a run in which the fault had demonstrably been applied was marked
invalid. Control-plane calls now use a longer timeout and retry, and fall back
to the mutation's own response with `verified_by` recorded, so it is always
visible which evidence supported the injection.

## What it cannot support

3 repetitions, not 10; compressed phases. The model is self-hosted rather than
a commercial endpoint. The circuit breaker's state carries across requests, so
a run inherits whatever state the previous traffic left it in — the campaign
controls the *setting* but not the breaker's instantaneous state, and a paired
design that resets it between runs would be stronger.

The quality family is not instrumented, so the one indicator that could have
caught the `fail_open` case is absent. Instrumenting `ai-path-fallback-rate` is
the highest-value next piece of work in the suite: three `n/i` cells, and the
only family that would have seen the failure everything else missed.
