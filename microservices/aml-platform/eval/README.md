# Evaluation harness

Measures the platform's detection and root-cause performance under injected
faults, and writes results that can be traced back to the run that produced them.

## The constraint it is built around

**No path exists from this code to a figure that is not backed by a stored
measurement.** Everything else here follows from that. A reviewer should be able
to take any number the manuscript reports, name the run it came from, re-run the
scorer over that run's raw files, and get the same number back — or find out that
the run never produced it.

The harness is therefore deliberately unhelpful in one direction. It will not
substitute a plausible value for a missing one, will not score a trial whose
fault it could not confirm went live, and will not draw a figure from an empty
directory. Each of those is a place where a result could quietly stop being a
measurement, so each fails loudly instead.

## The four properties that enforce that

1. **Nothing is drawn without data.** `plot_fig5.py` reads `results/scored/` and
   exits non-zero if it is empty. There is no default, no fallback, no demo mode.
2. **Ground truth is observed, not assumed.** `inject.py` reads T0 back from the
   Kubernetes API — the Chaos Mesh `AllInjected` condition, or a Deployment
   status condition. A trial whose injection time cannot be confirmed is marked
   `unverified` and the scorer drops it.
3. **Missing stays missing.** An unavailable signal is `None` all the way
   through: `collect.py` records why, `score.py` excludes it and counts the
   exclusion, `plot_fig5.py` draws an explicit "no data" slot. Nothing is
   zero-filled or interpolated.
4. **Everything is attributable.** Every artifact carries a `_provenance` block —
   commit SHA, dirty flag, cluster topology, config hash, library versions.
   `score.py` refuses to read a file without one.

## What has been run

`eval/results/scored/` holds the scored runs. The one the current figure and
values file are drawn from is:

| | |
|---|---|
| Run | `20260909T185752Z-103d54` |
| Commit | `c19b177`, clean tree |
| Trials | 9 scored of 9 collected, 0 excluded |
| Fault classes | causal cascade, latency anomaly, resource anomaly — 3 trials each |
| Not covered | `functional-anomaly` |
| Bootstrap | 10,000 resamples, 95% |

Detection F1 is 0.28 [0.22–0.34] with metrics alone, 0.22 [0.22–0.22] adding
logs, and 0.25 [0.22–0.31] with all three signals; the intervals overlap, so the
modalities do not separate at this sample size. Root-cause top-1 is 0.44, 0.33
and 0.33 for the threshold, trace and platform methods. Top-3 is 1.00 for all
three by construction — three services under test means any method that ranks
all of them scores 1.00 — so top-1 is the discriminating column and the values
file carries that caveat as a footnote macro rather than leaving the reader to
notice it.

`eval/config.yaml` sets `trials_per_fault: 20`; this campaign ran 3. Below
roughly 20 the bootstrap interval stops carrying information about a population.
Report the n, which the harness records for exactly this reason.

Three earlier scored runs sit in `results/scored/withdrawn/` and are outside the
directory the plotter reads. `results/scored/withdrawn/README.md` says what was
wrong with them and how it was found; a run that came out wrong is evidence about
the harness and is kept rather than deleted.

## Running it

**`RUNBOOK.md` is the full procedure** — cold machine to filled manuscript, with
measured timings, the capacity and registry steps, and the deployment traps that
have actually cost hours. What follows is the short form for a cluster that is
already up and deployed.

```powershell
# 0. Check the machine can host a campaign at all. Do this first: a cluster
#    without the headroom does not fail fast, it leaves pods Pending and the
#    run stalls hours in.
.\eval\scripts\preflight-capacity.ps1

# 1. Install the fault injection layer (once)
.\eval\chaos\install-chaos-mesh.ps1 -Verify

# 2. Open telemetry endpoints (leave this terminal running)
.\eval\scripts\port-forward.ps1

# 3. Validate the setup before committing hours to a run
python eval\runner\run_experiment.py --dry-run

# 4. Fault injection trials (RQ1, RQ2) — see time estimate below
python eval\runner\run_experiment.py

# 5. Sampling-rate sweep (RQ3)
python eval\runner\run_rq3.py

# 6. Narration latency and schema conformance. Run twice, once either side
#    of LoRA adapter training. Needs a rebuilt llm-engine image.
python eval\runner\narration.py --n 50

# 7. Residency check: flows to addresses outside the cluster's own ranges
python eval\runner\egress.py --minutes 120

# 8. Score, merge, plot
python eval\runner\score.py --run latest
python eval\runner\merge_rq3.py --rq3 <rq3-run-id> --into latest
python eval\runner\plot_fig5.py --run latest
```

`plot_fig5.py` writes the LaTeX macro file the manuscript reads and prints every
quantity the manuscript asks for that this run did not produce, naming the stage
that would fill each. That printed list is the authoritative one: it is derived
from the run rather than maintained by hand, so it cannot go stale. The current
run defines 71 macros and leaves none outstanding.

A smoke run first: `--fault latency-anomaly --trials 2` takes about 30 minutes
and exercises every stage.

**Full run time.** A trial is baseline + fault + recovery + settle, about 16
minutes, so 4 fault classes x 20 trials is roughly 21 hours of wall clock. Run it
overnight, or reduce `trials_per_fault` — but report whatever number you used.
Twenty trials is the floor at which the bootstrap interval means anything.

**The campaign needs load.** `run_experiment.py` drives none of its own: without
k6 running the services sit idle, the metrics are flat, there is nothing to
detect, and the achieved request rate has no referent. `RUNBOOK.md` gives the
profile.

## Verify the pipeline before trusting it

```powershell
python eval\tests\test_scoring.py
```

Scores a synthetic fixture whose correct answer is known in advance and checks
that the scorer reproduces it — including that a trial the platform missed is
counted as a miss rather than dropped from the denominator. That check exists
because the first version of `score.py` had exactly that bug, and it turned a
7-of-8 hit rate into a reported 1.00 without anyone touching a number.

The fixture lives in `eval/tests/`, writes only to a temp directory, and cannot
reach `results/`.

## Layout

```
eval/
  RUNBOOK.md             cold machine -> scored campaign, step by step
  config.yaml            experiment conditions — never outcomes
  scripts/
    preflight-capacity.ps1     can this machine host a campaign
    free-capacity.ps1          snapshot replica counts, then scale others to zero
    restore-cluster-state.ps1  put them back from the snapshot
    build-images.ps1           build+push all 13 images, summary at the end
    port-forward.ps1           telemetry endpoints: 9090 3100 3200 8085
    load-forwards.ps1          application endpoints: 8080 8081 8082
    run-campaign.ps1           staged driver with preflight gates
  chaos/
    install-chaos-mesh.ps1
    templates/           NetworkChaos and StressChaos, rendered per trial
  runner/
    provenance.py        stamping; refuses unattributed inputs
    inject.py            fault injection, observed T0/T1
    collect.py           Prometheus / Loki / Tempo / alerting-service
    run_experiment.py    orchestration for detection and localisation trials;
                         records, computes nothing
    run_rq3.py           sampling sweep, randomised visit order
    rq3_from_log.py      recover a sweep from its console log
    narration.py         narration latency and schema conformance
    egress.py            connections to addresses outside the cluster's ranges
    score.py             metrics, baselines, bootstrap CIs, failure cases
    merge_rq3.py         attaches the sweep; refuses cross-commit merges
    paper_values.py      the LaTeX macro writer
    plot_fig5.py         figure + values file; fails closed
  tests/test_scoring.py  fixture test of the scoring pass
  results/
    raw/<run-id>/        per-trial observations, immutable
    scored/<run-id>.json computed metrics
    scored/withdrawn/    scored runs kept out of the plotter's reach, with why
    figures/             fig5_eval.pdf, fig5_eval.png, fig5_values.tex
```

## What the fault classes actually are

Two of the four are Chaos Mesh custom resources; two are Kubernetes API
operations that Chaos Mesh does not model. They differ in what they perturb and
in what evidence of injection they leave behind, so do not describe all four as
Chaos Mesh faults in a write-up.

| Class | Target | Mechanism |
|---|---|---|
| latency-anomaly | transaction-monitoring | Chaos Mesh `NetworkChaos` (egress delay toward Kafka) |
| resource-anomaly | case-management | Chaos Mesh `StressChaos` (CPU) |
| functional-anomaly | transaction-monitoring | `kubectl patch` on the rules ConfigMap |
| causal-cascade | customer-kyc | `kubectl scale --replicas=0` |

The latency class delays the network path to the broker rather than the consumer
loop itself. Describe it that way.

## Reporting rules

- Numbers reach the manuscript only through `fig5_values.tex`. `sn-article.tex`
  contains no typed numbers at all: each is a `\meas{macro}{description}` that
  prints the measurement if the macro is defined and a red `[TBD: ...]` marker if
  it is not. Because the figure and the prose resolve against the same macro, the
  two cannot drift apart — there is no second place to type a number.
- Report `trials_scored` and `trials_excluded`, not just the means.
- Report the failure cases. `score.py` computes them as a first-class output
  because they are the first thing to vanish from a write-up otherwise.
- The testbed is a single-node Docker Desktop cluster. That does not support
  claims about multi-node or geographically distributed behaviour, and the
  harness cannot fix that — only a different cluster can.
