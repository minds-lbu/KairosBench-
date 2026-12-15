# The measured campaign

The IEEE paper's results move from a generator to the deployed cluster. This is
how that campaign runs, how to check on it, and what to do when it breaks.

Two processes, both required, running concurrently:

| | where | what |
|---|---|---|
| `faults/run_campaign.py` | **host** (needs `kubectl`) | injects faults, stages the four operating points |
| `streaming/record_campaign.py` | **in-cluster** (`deploy/campaign-recorder`) | collects and labels C1–C4 windows |

The driver is on the host because it needs `kubectl` write access; the recorder
is in-cluster because a thirty-hour run should not depend on four port-forwards
surviving, and because the aiops pod already has `TF_LIVE=1` and the four backend
URLs pointing at in-cluster services.

## Preconditions

Both are enforced, not documented-and-hoped-for, because both fail silently and
a silent failure costs the whole campaign.

1. **Resource limits on all nine services.** A CPU stressor on a pod with no
   cgroup limit, on a twelve-core node, contends with nothing: the CR reports
   `AllInjected`, the label says `cpu_saturation`, and the telemetry is
   indistinguishable from normal. Same for memory — no limit, no OOMKill, no
   events pillar, so C4 loses the signal that distinguishes it from C3.
   `run_campaign.py` refuses to start without them; `--patch-limits` sets them.

   *This was the state of the cluster before 2026-09-04: none of the nine had a
   memory limit and eight had no CPU limit, which is why the earlier live data
   showed `cpu ≈ 0.002` and no fault signal.*

2. **Readable ground truth.** The recorder aborts if the Chaos Mesh CRs cannot
   be listed, and *pauses* if they become unreadable mid-run rather than writing
   windows it cannot label. A window whose label could not be read is not a
   normal window.

3. **All four pillars time-bounded.** Every pillar must summarise the same recent
   past as its label, and three of the four silently did not:

   | pillar | source | bound | was |
   |---|---|---|---|
   | metrics | Prometheus | `[2m]` rate, evaluated `at` | correct |
   | logs | Loki | `[2m]` `count_over_time` | correct |
   | traces | Tempo | `start`/`end`, 300 s | **unbounded, and capped at `limit`** |
   | events | k8s API | 120 s by `last_timestamp` | **unbounded (~1 h retention)** |

   The trace pillar returned exactly `limit` traces every time, so `trace_count`
   was a constant, and `error_spans` looked for fields Tempo's search response
   does not have, so it was always zero — the pillar had no error signal at all,
   which is the signal the C2→C3 contrast depends on. The events pillar counted
   everything Kubernetes still retained, so a `pod_kill`'s BackOff events sat in
   the features long after the episode was relabelled normal, and the pod churn
   from staging an operating point appeared in every window of that regime.

   Traces need a window of at least a couple of minutes: a trace is not
   time-searchable the instant it is written, and a 120 s window returns nothing
   even under load. That is why traces use 300 s where the metric rates use 120 s.

## Running it

```bash
# from aiops/ -- always dry-run first, it touches nothing
python faults/run_campaign.py --plan

# the recorder (once; it restarts itself and resumes onto the PVC)
kubectl apply -f k8s/campaign-recorder.yaml

# the driver, detached so it outlives the shell
python -u faults/run_campaign.py --rounds 3,7,15,25 \
    --labels data/labels_campaign.csv > data/campaign_driver.log 2>&1 &
```

### Why rounds, not blocks

`--rounds 3,7,15,25` visits all four operating points in each round, with the
rounds growing: 50 episodes per regime, 200 total, ~27.5 h, and **every regime
staged and sampled within the first 1.8 h**. Running the regimes as four long
blocks instead is worse in three ways, the last one badly:

- R3 would first be staged at hour 24, so a scale-out that cannot schedule is
  discovered with no time left to re-run it.
- A run that dies at hour 20 would hold R0, R1 and half of R2 and *no* R3 — the
  two-axis design incomplete rather than merely thin. Interleaved, any prefix is
  the same design at lower resolution.
- **Regime would be confounded with time.** Every R3 window would also be a late
  window, so a filling disk, warming caches or a thermal ceiling on the host is
  indistinguishable from the operating point being manipulated. Interleaving
  turns cluster drift into noise common to all four regimes.

Within a round every regime runs the *same* (fault, service) pairs, so the
per-regime comparison is paired; across rounds the pairs advance, so coverage of
the 5×9 grid accumulates. The cost is one settle period per regime *visit*
(16 rather than 4), about an hour over the campaign.

## Checking on it

```bash
tail -5 data/campaign_driver.log                 # which episode, which regime
wc -l data/labels_campaign.csv                   # episodes completed
kubectl -n on-demand-observability exec deploy/campaign-recorder -c recorder -- \
  sh -c 'wc -l < data/campaign_windows_v3.jsonl'    # windows collected
kubectl -n on-demand-observability logs deploy/campaign-recorder --tail=20
```

Expect ~36 windows/min (15 s cadence × 9 services), so ~2,100/h and ~69,000 over
a full run, of which roughly 5–8 % are anomalous — the origin service only, for
the length of each episode.

## Recovering

- **Driver interrupted.** `--resume` continues from `data/campaign_state.json`
  on the *same* seeded schedule, so the campaign composition is unchanged.
- **Recorder pod restarted.** It appends to the same PVC file and the analysis
  de-duplicates on `(service, instant)`. Nothing to do.
- **Never rename or move the output file while the recorder runs.** The open
  handle follows the inode, so a `mv` silently redirects every subsequent window
  into the new name while the original path stops growing. To start a fresh file,
  edit `args` in `k8s/campaign-recorder.yaml` and re-apply.
- **Cleaning up by hand**, if the driver was killed hard: every fault CR carries
  a `duration` and expires on its own, but the standing drift CR does not.

  ```bash
  kubectl -n on-demand-observability delete networkchaos tf-drift-latency --ignore-not-found
  kubectl -n on-demand-observability scale deploy/load-generator deploy/mesh-load-generator --replicas=1
  ```

## Pulling the data out

```bash
p=$(kubectl -n on-demand-observability get pod -l app=campaign-recorder \
      -o jsonpath='{.items[0].metadata.name}')
kubectl -n on-demand-observability cp \
  "$p:/opt/traceflix/aiops/data/campaign_windows_v3.jsonl" \
  data/campaign_windows_v3.jsonl -c recorder
```

### File versions

The recorder writes a **new filename whenever a collector's semantics change**,
rather than appending across the change:

| file | trace pillar | events pillar |
|---|---|---|
| `campaign_windows.jsonl` (v1) | dead | unbounded |
| `campaign_windows_v2.jsonl` | bounded | unbounded |
| `campaign_windows_v3.jsonl` | bounded | bounded — **analysis default** |

Concatenating them would put a discontinuity in several features at one point in
time, which is exactly where the regime boundaries also fall — so it would
masquerade as drift. Earlier files are kept for provenance and excluded.

## Scoring it

```bash
python -m ml.experiments.live_campaign --rq describe   # sanity: counts, prevalence
python -m ml.experiments.live_campaign --rq shift      # measured drift amplitude
python -m ml.experiments.live_campaign                 # RQ1-RQ4 -> data/results_campaign/
```

`--rq shift` is worth running early. It reports how far each regime actually
moved the healthy operating point, which is the x-axis the generated study swept
as a free parameter. If R1–R3 come back at ≈1.0, the regimes are not landing and
there is no point collecting further.

## Regenerating the paper

Every result table, every figure, and every number quoted in the prose is
generated from the campaign. Nothing is typed into `bare_jrnl.tex` by hand, which
is the mechanism that stops a stale figure surviving a re-run — the failure this
whole revision exists to remove.

```bash
# 1. pull the latest windows (see above), then score them
python -m ml.experiments.live_campaign --out data/results_campaign

# 2. tables + the macros the prose quotes
python scripts/emit_paper_tables.py

# 3. figures
python scripts/emit_paper_figures.py

# 4. rebuild
cd .. && make paper_IEEE
```

Step 1 is the slow one: a RandomForest refit every 500 windows and a prequential
pass over every window, at four configurations. It retains per-window predictions
to `predictions_live.csv`, so the per-regime breakdown, the bootstrap spread and
the cost table are computed from *the same fits* rather than from four separate
runs that could disagree.

### Before submitting

```bash
grep -n 'pending{' paper/paper_IEEE/bare_jrnl.tex
```

`\pending` renders as loud red text in the PDF and marks anything still carrying a
figure from the superseded generated campaign. Hits inside the `\IfFileExists`
fallback block in the preamble are expected — they only render if
`tables/campaign_macros.tex` is missing. **Any other hit means the paper is not
ready.**

### What has no measured equivalent

Two things the generated study could produce cheaply and a measured campaign
cannot, both stated as such in the paper rather than quietly dropped:

- **Seed replication.** A campaign cannot be re-seeded; re-running it means
  driving the cluster for another day. `tab:rq3-seeds` now reports a *bootstrap*
  over the scored windows, which is sampling variability, not run-to-run
  variability. The caption says so.
- **A drift-amplitude crossover.** A generator can interpolate smoothly towards
  no drift; a cluster cannot be asked to drift slightly. The three staged
  operating points are all far enough from $R_0$ that no batch policy recovers at
  any of them, so there is no crossover to locate, and §RQ3 says that rather than
  implying one was found.

## Related

- [`LIVE_DETECTION_SCENARIOS.md`](LIVE_DETECTION_SCENARIOS.md) — the web UI's live
  path, and why the replay is C1-only.
- `ml/experiments/live_replay.py` — reconstructs *past* episodes from Prometheus.
  C1 only: Loki, Tempo and the event API answer for now, so C2–C4 would mix
  replay-time values into a past window.
