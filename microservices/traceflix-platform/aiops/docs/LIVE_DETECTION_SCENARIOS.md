# Live Detection Test Scenarios — the deployed cluster

Repeatable scenarios for the **🛰 Live Cluster** page (`/live/cluster`), the only
surface in the dashboard where both halves of a scored window come from the real
system: the telemetry is whatever PromQL returns for the running services, and the
`truth` column is read from the Chaos Mesh custom resources actually injected into
the cluster (`collectors/chaos.py`).

Each scenario states what to run, what should happen, and what a failure of that
expectation actually means. Numbers marked *(measured)* were observed on this
deployment on 2026-09-01; treat them as the shape to expect, not as targets.

## What this page is not

Three surfaces look similar and answer different questions. Picking the wrong one
is the single most common source of "I injected a fault and nothing happened".

| Surface | Telemetry | Ground truth | Answers |
|---|---|---|---|
| **Live ML** / **Live LLM** | generated (`_synth`) | invented by the engine | how the detector families compare on a controlled stream |
| **Online Mode** | generated, drifting (`ml/drift.py`) | invented | how an online learner survives regime drift |
| **🛰 Live Cluster** | **real** (PromQL, live) | **real** (Chaos Mesh CRs) | does this detect a fault in the deployed system |
| `make live-replay` | **real**, historical | real (labels CSV) | the same, scored after the fact over a recorded campaign |

A Chaos Mesh injection will **never** appear on Live ML, Live LLM or Online Mode.
Those pages generate their own faults — if the `truth` column names a service or a
fault type you did not inject, that is what you are looking at.

## Preconditions

```powershell
# 1. Backends reachable from wherever the dashboard runs
kubectl -n on-demand-observability port-forward svc/prometheus 9090:9090
kubectl -n on-demand-observability port-forward svc/loki       3100:3100
kubectl -n on-demand-observability port-forward svc/tempo      3200:3200
kubectl -n devops-agent           port-forward svc/victoriametrics 8428:8428

# 2. Backend with TF_LIVE=1 (in-cluster this is already set, see k8s/aiops.yaml)
$env:TF_LIVE='1'; python -m uvicorn webui.backend.app:app --port 8000
```

The page's header carries three chips, and **all three must be green before any
number on the page means anything**:

- `TF_LIVE=1 — reading the real stack`. Without it the collectors return
  generated telemetry.
- `Chaos Mesh readable — ground truth is real`. Without it every window is
  labelled `normal` and precision/recall/F1 are meaningless — the page says so in
  a callout rather than reporting a clean-looking score.
- `fitted on N live windows`. The models are fitted on windows collected from
  this cluster, never on the generator. The engine **refuses to start** below 200
  windows / 20 anomalous, because a model fitted on generated data does not fail
  visibly against the cluster — it reports everything as normal, which looks like
  a healthy system.

Verify without opening a browser:

```powershell
curl -s http://localhost:8000/api/live/cluster/info | python -m json.tool
```

## Scenario 1 — CPU saturation (the reference case)

The one to run first: it is the fault the training set covers best.

```powershell
kubectl -n on-demand-observability patch deployment catalog-service --type=strategic `
  -p '{"spec":{"template":{"spec":{"containers":[{"name":"catalog-service","resources":{"requests":{"cpu":"100m"},"limits":{"cpu":"500m"}}}]}}}}'
kubectl -n on-demand-observability rollout status deploy/catalog-service --timeout=180s

make inject SVC=catalog-service FAULT=cpu_saturation DUR=300
```

**Expected**

1. Within one collection cadence (default 10 s) the `truth` column for
   `catalog-service` flips to `cpu_saturation`, and the service appears under
   **Injected faults, right now**. This tracks the CR, not the telemetry, so it
   is immediate.
2. One to three minutes later the metrics move and the detectors follow. *(measured:
   detectors fired at t+35 s on a warm engine, and at window 17 — about 170 s — on
   one started cold.)*
3. Most of the batch detectors flip to ANOMALY on that service while the other
   eight services stay `normal`.

*(measured, 240 s episode, whole session including normal windows)*

```
detector            tp   fp   fn   tn    f1
Online SGD          12   1    2    174   0.889
GradientBoosting    11   0    3    175   0.880
XGBoost             11   0    3    175   0.880
Multimodal fusion   11   0    3    175   0.880
LSTM (temporal)      7   72   7    103   0.151
RandomForest         1    0   13   175   0.133
```

**Underlying telemetry** *(measured)* — useful when the page shows nothing and you
need to know whether the fault or the detector is at fault:

| | baseline | under fault |
|---|---|---|
| `avg(jvm_cpu_recent_utilization_ratio)` | 0.0012 | **0.372** |
| `sum(rate(http_server_request_duration_seconds_count[2m]))` | 11.0/s | **0.0/s** |

**If the truth column flips but no detector ever fires**, the fault is not
reaching the telemetry. Check the CPU limit (see the troubleshooting table) before
suspecting the models.

## Scenario 2 — Latency spike (the honest stress test)

`latency_spike` is absent from the recorded training set, so this is the scenario
that shows what the page does with a fault type it has never been fitted on.

```powershell
make inject SVC=user-service FAULT=latency_spike DUR=300
```

**Expected**: the `truth` column flips (it reads the CR, which does not care what
the models were trained on). Detection is genuinely uncertain — a miss here is a
real, reportable result about training coverage, not a bug. Needs no resource
limit: `latency_spike` is netem, not contention.

## Scenario 3 — Pod kill

```powershell
make inject SVC=recommendation-service FAULT=pod_kill DUR=180
```

**Expected**: the sharpest signal of the five — the pod disappears and its series
stop, so `req_rate` and every JVM metric collapse rather than shift. Note that
`inject.py` builds `PodChaos` with no `duration`: the pod is killed once and the
caller holds the window open, so `truth` is `pod_kill` for the whole `DUR` while
the service is in fact recovering for most of it. The label is deliberately
coarser than the telemetry here.

Needs no resource limit.

## Scenario 4 — Memory leak

Requires the memory half of `k8s/resource-limits-patch.yaml`, which is what makes
the 300 MB stressor drive a real `OOMKilled`:

```powershell
kubectl -n on-demand-observability patch deployment catalog-service --type=strategic `
  -p '{"spec":{"template":{"spec":{"containers":[{"name":"catalog-service","resources":{"limits":{"memory":"384Mi"}}}]}}}}'
make inject SVC=catalog-service FAULT=memory_leak DUR=300
```

**Expected**: `mem` climbs, then the pod is OOM-killed and restarts. Watch for a
CrashLoop — 384 Mi is tight for a service that has never been memory-bounded, and
if it will not stay up, remove the memory limit rather than fighting it.

## Scenario 5 — Negative control

Run the page for ten minutes with **nothing injected**.

**Expected**: `Injected faults, right now` stays empty, every `truth` cell reads
`normal`, and the only interesting number is the false-alarm count. Precision,
recall and F1 are all 0 by construction — there are no positives to score — so
read the **FP** column, not F1.

This is the scenario that exposes a detector fitted on the wrong distribution, and
the one that catches the LSTM's false-alarm rate *(measured: 72 FP over one
session)*.

## Scenario 6 — Ground truth unavailable

Deliberately break the label source and confirm the page says so instead of
quietly reporting good numbers:

Point *the backend process only* at a kubeconfig that does not exist, so the rest
of your session — port-forwards included — keeps working:

```powershell
$env:KUBECONFIG='C:\nonexistent\config'; $env:TF_LIVE='1'
python -m uvicorn webui.backend.app:app --port 8000
```

**Expected**: the second header chip turns red, a callout states that every window
will be labelled `normal` and that the scores are meaningless until it is fixed,
and the detectors keep scoring. A page that shows a healthy F1 in this state is
the bug this scenario exists to catch.

Restore by restarting the backend without the `KUBECONFIG` override.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Fault injected, `truth` column never changes | Watching Live ML / Live LLM / Online Mode | Those generate their own faults. Use 🛰 Live Cluster. |
| `truth` flips, telemetry stays flat | Target has no CPU limit, so the stressor has nothing to contend for on a 12-core node | Patch requests/limits (Scenario 1). Affects every `tier=mesh` service. |
| Fault visible for only a window or two | `DUR=120` — most of it is spent in the export + `[2m]` rate-window lead-in | Use `DUR=300`. |
| Engine status `error`, "not enough training data for C<n>" | Fewer than 200 windows / 20 anomalous **eligible for that configuration** | Record more: inject, then `make live-replay LIVE_LABELS=<csv> LIVE_OUT=<own dir>` (C1 only). For C2–C4 only live collection counts, so leave the page running with faults injected — every instant it collects is committed to `data/live_windows.db`. |
| `make live-replay` refuses to start | `data/results_live/` is reserved for the campaign the write-up reports | Pass `LIVE_OUT=data/results_live_<name>`. Never share an out directory between campaigns: the replay resumes from `live_windows_cache.jsonl` and returns *every* window it holds. |
| `Input X contains NaN` during the fit | Old cache from before `_prom_instant` mapped a NaN quantile to 0.0 | Fixed at collection; old caches are repaired once, on import into the store (`window_store._clean`), rather than on every read. |
| Everything scores as `normal`, no errors | Models fitted on generated data (live baseline `cpu` ≈ 0.003 sits below the generator's *normal* ≈ 0.25) | Cannot happen through this page — it refuses to fit on generated windows — but it is what `make live` used to do. |

## Reading the results honestly

- **Scored labels trail the CR by `TF_LABEL_GRACE` (150 s).** The metrics are
  `[2m]` rates, so a fault's clearest telemetry arrives after its Chaos Mesh
  resource is gone. A service therefore stays labelled with its fault for 150 s
  after the CR disappears, both when scoring and when fitting. The store keeps
  the raw CR label; the grace is applied on top of it.
- **Nothing is scored for the first ~3 minutes per service.** The detectors see
  each signal as a deviation from that service's own rolling reference (the same
  `RollingBaseline` the LLM detector uses, `streaming/relative.py`). Until a
  service has 18 instants of history there is no reference, so its windows are
  observed but not scored; the page reports them as `baseline_warming` /
  `cold_skipped`. The same windows are left out of the fit.
- **The measured campaign is in the training pool.** `data/campaign_windows_v3.jsonl`
  (25,452 windows, all five faults on all nine services) is imported as `live`,
  because it was collected at its labelled instants with the same collector.
  v1 and v2 are not (dead trace pillar; smoke file).
- **An instant is scored in one pass.** Nine windows cost ~0.15-0.3 s together,
  which keeps the 10 s cadence. Scoring them one by one cost ~15 s and stretched
  the cadence to 40-120 s, leaving two or three windows per 300 s fault.
- **The pod's store does not survive a restart.** `data/` sits on the pod's
  `emptyDir`, rebuilt from the source image, so anything the page collected
  is lost on `aiops-refresh` unless it is copied out first.

- **C1–C4, on different samples.** The restriction was never about live
  collection, which serves all four pillars honestly — a window collected *now*
  has genuine current logs, traces and events. It was about the training sample.
  A replayed window's metrics belong to its label (`collect_metrics_live` takes an
  `at`), but its logs do not (`collect_logs_live` does not), so replayed windows
  are admitted to **C1 only** and **C2–C4 are fitted on live-collected windows
  alone**. Provenance is a stamped column in the store, written by the collector,
  never inferred from which file a row came out of. A configuration whose eligible
  pool is under 200/20 is refused by name, with the shortfall, rather than fitted
  on whatever is to hand.
- **A fit is capped, and says when the cap binds.** At nine windows every ten
  seconds the store gains ~78,000 a day, so a fit sees at most `TF_FIT_CAP`
  (default 6,000) of them: every eligible anomalous window first, then normal
  windows spread evenly over the store's history. (Newest-first normals gave
  the fit one morning of one campaign regime and 544 false alarms in a session.) Below the cap the sample *is* the pool and nothing changes.
  Above it the page reports the sampled anomaly rate beside the store's true one,
  because stratifying to keep rare faults shifts the base rate and that moves
  precision.
- **The training set is thin.** *(measured: 873 windows, 72 anomalous, no
  `latency_spike` at all.)* RandomForest's low F1 and the LSTM's false alarms are
  symptoms of that, not of the live path.
- **It improves itself.** Every instant the page collects — all nine services,
  or none of them — is committed to `data/live_windows.db` as one transaction.
  *(measured: 549 → 873 → 1,962 live windows across the test injections.)* The
  original `data/live_stream_cache.jsonl` is kept and imported from, never
  written to again; the store is rebuildable from it and from the replay caches,
  which is why it is gitignored.
- A single episode is far too small to quote. The replay of one 300 s episode
  scored F1 0.80 against an always-alarm floor of 0.20 over 81 windows with three
  anomalous windows in the test split — enough to show the detector sees
  something, not enough to be a result.

## Related

- [`DATA_LABELLING.md`](DATA_LABELLING.md) — the label schema both paths emit.
- [`INTEGRATION.md`](INTEGRATION.md) — metric-name mapping and the collector flow.
- `streaming/cluster_detect.py` — the engine, and why it refuses rather than
  falls back.
- `collectors/chaos.py` — how a CR becomes a label, and why `AllInjected` matters.
