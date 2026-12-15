# Results

Everything under this directory is machine-written output. Nothing here is
edited by hand, ever.

```
raw/<run-id>/
  manifest.json                 run configuration and trial index
  trials/<fault>-t<NNN>.json    one trial: observed T0/T1, telemetry, detections
  manifests/*.yaml              the exact Chaos Mesh resource applied per trial
  rq3.json                      sampling sweep observations (RQ3 runs)

scored/<run-id>.json            metrics computed from raw/, with CIs
scored/withdrawn/               scored runs the plotter must not read, and why
figures/                        fig5_eval.pdf, fig5_eval.png, fig5_values.tex
```

The run behind the current figure is `20260909T185752Z-103d54`: 9 trials scored
of 9 collected, three fault classes, commit `c19b177` on a clean tree.

## Rules

**Raw files are immutable.** If a run is wrong, run it again and keep both. A
run that was discarded is itself a finding — deleting the trials that disagreed
is how a result stops being a measurement.

**No hand-editing.** Every file carries a `_provenance` block naming the commit,
the cluster and the config hash that produced it. `score.py` refuses to read a
file without one. Editing a value by hand leaves the stamp intact and lying,
which is worse than an obviously missing file.

**Commit the results.** These files are the evidence for every number in any
write-up. A figure whose backing data is not in version control cannot be checked
by anyone but its author, which is the whole reason for keeping them here.

**Missing is not zero.** A `null` in these files means the signal could not be
retrieved. It must stay `null`. The scorer counts exclusions and the plotter
draws an explicit "no data" slot; neither substitutes a plausible value.

## Reproducing a figure

```powershell
python eval\runner\score.py --run <run-id>
python eval\runner\plot_fig5.py --run <run-id>
```

Both are pure functions of the raw files. If they produce something different
from what a paper shows, the paper is wrong.
