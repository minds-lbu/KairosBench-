#!/usr/bin/env python3
"""Score the *same* detectors on a generated stream and on the measured cluster.

The platform already holds this contrast: ``streaming/cluster_detect.ClusterEngine``
subclasses ``streaming/live_detect.MLEngine`` so that the six model families, the
feature builder and the scoring loop are literally the same objects, and only the
window source differs. This module makes the same comparison offline, at campaign
scale, so it can be reported rather than watched.

Why it is worth a section of the paper. A study whose evidence is generated can
be dismissed, and correctly, because the generator's parameterisation decides the
answer. Deleting the generator answers that objection by removing the evidence.
Running both answers it by *measuring the gap*: how far would a simulation-based
study of this system have been wrong, and in which direction? That turns the
weakest part of the earlier design into the object of study, and it is a question
the AIOps literature -- much of which evaluates on generated or replayed traces --
has reason to care about.

The measured arm is the evidence. The generated arm is here to be criticised by
it, never to support a claim of its own.

Fairness. The two streams cannot be made identical -- if they could there would be
nothing to report -- so the comparison holds the *protocol* fixed and lets the
data differ:

  * identical scoring code (``live_campaign.rq1_rq3``), identical policies,
    identical train/test rule (fit on R0, score on R1--R3);
  * matched shape: same number of operating points, comparable window count,
    comparable episode composition;
  * prevalence is *not* matched, because the generator labels the whole affected
    set while the campaign labels the injected origin only. F1 is not comparable
    across different base rates, so every row also carries the trivial
    always-alarm floor and the lift over it.

Usage:
    python -m ml.experiments.sim_vs_real --out data/results_campaign
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from durability import atomic_csv, atomic_json
from ..drift import REGIME_NAMES, generate_drifting_run
from .live_campaign import (REGIME_ORDER, describe, load_campaign, regime_shift,
                            rq1_rq3)


def simulated_stream(n_episodes: int, seed: int):
    """The generated counterpart, with regime indices mapped to R0..R3 labels."""
    windows, regimes = generate_drifting_run(n_episodes=n_episodes, seed=seed)
    labels = np.array([REGIME_ORDER[min(int(r), 3)] for r in regimes])
    return windows, labels


def _floor(y) -> float:
    p = float(np.mean(y))
    return float(2 * p / (1 + p)) if p else 0.0


def _with_floor(df: pd.DataFrame, floor: float, source: str) -> pd.DataFrame:
    df = df.copy()
    df.insert(0, "source", source)
    df["always_alarm_f1"] = round(floor, 4)
    # F1 alone is not comparable across streams whose prevalence differs. Lift
    # states how much of the distance from the trivial floor to a perfect score
    # the detector actually covered.
    df["lift"] = ((df["f1"] - floor) / (1.0 - floor)).round(4)
    return df


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--windows", default="data/campaign_windows_v3.jsonl")
    ap.add_argument("--out", default="data/results_campaign")
    ap.add_argument("--episodes", type=int, default=0,
                    help="generated episodes; 0 matches the measured window count")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    root = Path(__file__).resolve().parents[2]
    out = root / args.out
    out.mkdir(parents=True, exist_ok=True)

    # --- measured ---------------------------------------------------------
    mw, mr = load_campaign(root / args.windows)
    md = describe(mw, mr)
    print(f"[measured] {md['windows']} windows, {md['anomalous']} anomalous "
          f"({md['prevalence']:.3f}), regimes {md['by_regime']}")
    if min(md["by_regime"].values()) == 0:
        raise SystemExit("ABORT: the measured campaign has an empty regime; "
                         "the comparison would not be like-for-like.")

    # --- generated, matched in size --------------------------------------
    n_ep = args.episodes
    if not n_ep:
        # generate_drifting_run emits one window per service per episode-step, so
        # scale the episode count to land near the measured window count rather
        # than guessing.
        probe_w, _ = simulated_stream(40, args.seed)
        per_ep = max(1, len(probe_w) // 40)
        n_ep = max(40, round(md["windows"] / per_ep))
    sw, sr = simulated_stream(n_ep, args.seed)
    sd = describe(sw, sr)
    print(f"[generated] {sd['windows']} windows, {sd['anomalous']} anomalous "
          f"({sd['prevalence']:.3f}), regimes {sd['by_regime']}  "
          f"({n_ep} episodes)")

    # --- the drift each stream actually contains --------------------------
    shift = {"measured": regime_shift(mw, mr), "generated": regime_shift(sw, sr)}
    atomic_json(out / "sim_vs_real_shift.json", shift)
    print("\n[*] operating-point displacement per regime")
    print(f"    {'regime':8} {'measured':>10} {'generated':>10}")
    for reg in REGIME_ORDER[1:]:
        m = shift["measured"].get(reg, {}).get("shift", float("nan"))
        s = shift["generated"].get(reg, {}).get("shift", float("nan"))
        print(f"    {reg:8} {m:10.3f} {s:10.3f}")

    # --- identical scoring on both ---------------------------------------
    ym = np.array([w.fault != "normal" for w in mw], dtype=int)
    ys = np.array([w.fault != "normal" for w in sw], dtype=int)
    print("\n[*] scoring measured ...")
    dm = _with_floor(rq1_rq3(mw, mr), _floor(ym), "measured")
    print("[*] scoring generated ...")
    ds = _with_floor(rq1_rq3(sw, sr), _floor(ys), "generated")

    both = pd.concat([dm, ds], ignore_index=True)
    atomic_csv(both, out / "sim_vs_real.csv")

    # --- the divergence ---------------------------------------------------
    key = ["config", "policy"]
    wide = dm.merge(ds, on=key, suffixes=("_meas", "_gen"))
    wide["d_f1"] = (wide["f1_meas"] - wide["f1_gen"]).round(4)
    wide["d_lift"] = (wide["lift_meas"] - wide["lift_gen"]).round(4)
    cols = key + ["f1_meas", "f1_gen", "d_f1", "lift_meas", "lift_gen", "d_lift"]
    atomic_csv(wide[cols], out / "sim_vs_real_divergence.csv")
    print("\n[*] where the generator and the cluster disagree")
    print(wide[cols].to_string(index=False))
    print(f"\n    mean |dF1| = {wide['d_f1'].abs().mean():.4f}   "
          f"max |dF1| = {wide['d_f1'].abs().max():.4f}")
    print(f"\n[*] -> {out}")


if __name__ == "__main__":
    main()
