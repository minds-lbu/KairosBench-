# Withdrawn scored runs

These three scored files are kept, not deleted, and they must never be read back
into a figure or a values file. `plot_fig5.py` and `merge_rq3.py` resolve
`latest` from `results/scored/*.json`, which this subdirectory is outside of.

## Why they were withdrawn, 2026-08-26

Every trial behind them was collected while **no fault was injected**.

The Chaos Mesh templates selected pods on `app: <service>`. The AML deployments
label their pods `app.kubernetes.io/name: <service>` and never carried an `app`
label — not in these manifests, and not in any commit. The selector therefore
matched nothing. Chaos Mesh created the resource, reported `Selected: False` and
`AllInjected: False`, and delayed no traffic.

The harness did not notice, because `_wait_for_injection` falls back to the
resource's `creationTimestamp` when `AllInjected` never appears, and `verified`
accepted that fallback. A T0 was recorded, the trial was marked verified, and it
was scored. What the numbers in `20260825T152344Z-6769f5.json` describe — F1
0.48, RCA top-1 0.00, detection latency 590 s — is the platform's behaviour on
an unfaulted system under background load.

That is why they are kept. A run that came out wrong is evidence about the
harness, and deleting it is how a result stops being a measurement. It is also
the only record of how long the mistake stood.

## What changed so it cannot recur

- `eval/chaos/templates/*.yaml` select on `app.kubernetes.io/name`, and the
  latency fault's Kafka target names the `data` namespace where the broker
  actually runs.
- `inject.is_verified` accepts only ground-truth sources that observe the fault
  becoming live. `chaos-mesh/creationTimestamp` is recorded and is no longer
  scoreable; `score.py` names it in the exclusion reason rather than reporting
  "unverified".
- `run_experiment.py` aborts a fault class whose first trial produces no
  verified T0, instead of spending five more hours on nineteen more of them.

Re-running `score.py` over the raw runs now excludes every trial and refuses to
write a scored file, which is the correct outcome and can be reproduced:

```powershell
python eval\runner\score.py --run 20260825T152344Z-6769f5
```

The raw trials stay under `eval/results/raw/` with their provenance stamps
intact.
