#!/usr/bin/env python3
"""Regenerate the paper's result figures from the measured campaign.

The three PDFs the paper includes were rendered from the superseded generated
campaign. They are regenerated here from the same CSVs the tables come from, so a
figure cannot disagree with the table beside it -- which is the failure this whole
revision exists to remove.

    fig_rq1_completeness.pdf   detection F1 against telemetry configuration
    fig_rq3_headline.pdf       policy F1 against configuration
    fig_rq3_cost.pdf           F1 against what the policy costs to operate

Deliberately plain: no seaborn, no style sheet, greyscale-safe markers, and font
sizes that survive a single IEEE column at 0.62 width.

    python scripts/emit_paper_figures.py
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

# Run as `python scripts/emit_paper_figures.py`, which puts scripts/ on sys.path
# and not the package root, so the root has to be added before an aiops-level
# import.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from durability import atomic_savefig  # noqa: E402


CFGS = ["C1", "C2", "C3", "C4"]
# Distinguishable without colour: a reader printing this in greyscale, or a
# reviewer with a monochrome proof, still gets three separable series.
STYLE = {
    "static": ("o", "-", "#444444", "static (frozen)"),
    "periodic": ("s", "--", "#888888", "periodic refit"),
    "online": ("^", "-", "#1a1a1a", "online adaptive"),
    "reference_R0_heldout": ("D", ":", "#666666", "$R_0$ reference"),
}


def _fig(w=3.2, h=2.2):
    fig, ax = plt.subplots(figsize=(w, h))
    ax.spines[["top", "right"]].set_visible(False)
    ax.tick_params(labelsize=7)
    ax.grid(axis="y", lw=0.4, alpha=0.35)
    return fig, ax


def _save(fig, out: Path) -> None:
    fig.tight_layout(pad=0.3)
    atomic_savefig(fig, out, bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)
    print(f"    {out.name}")


def rq1(res: Path, out: Path, floor: float) -> None:
    df = pd.read_csv(res / "rq1_rq3_live.csv")
    piv = df.pivot_table(index="config", columns="policy", values="f1")
    cfgs = [c for c in CFGS if c in piv.index]
    fig, ax = _fig()
    for pol in ("reference_R0_heldout", "online"):
        if pol not in piv.columns:
            continue
        m, ls, col, lab = STYLE[pol]
        ax.plot(cfgs, [piv.loc[c, pol] for c in cfgs], marker=m, ls=ls,
                color=col, ms=4, lw=1.2,
                label="held-out reference" if pol.startswith("ref")
                else "drifted stream")
    ax.axhline(floor, color="#bbbbbb", lw=0.9, ls=(0, (1, 2)))
    ax.text(0, floor + 0.012, "always-alarm floor", fontsize=6, color="#777777")
    ax.set_ylabel("detection F1", fontsize=8)
    ax.set_ylim(0, 1.0)
    ax.legend(fontsize=6.5, frameon=False, loc="lower right")
    _save(fig, out)


def rq3_head(res: Path, out: Path, floor: float) -> None:
    df = pd.read_csv(res / "rq1_rq3_live.csv")
    piv = df.pivot_table(index="config", columns="policy", values="f1")
    cfgs = [c for c in CFGS if c in piv.index]
    fig, ax = _fig()
    for pol in ("static", "periodic", "online"):
        if pol not in piv.columns:
            continue
        m, ls, col, lab = STYLE[pol]
        ax.plot(cfgs, [piv.loc[c, pol] for c in cfgs], marker=m, ls=ls,
                color=col, ms=4, lw=1.2, label=lab)
    ax.axhline(floor, color="#bbbbbb", lw=0.9, ls=(0, (1, 2)))
    ax.text(0, floor + 0.012, "always-alarm floor", fontsize=6, color="#777777")
    ax.set_ylabel("F1 on $R_1$--$R_3$", fontsize=8)
    ax.set_ylim(0, 1.0)
    ax.legend(fontsize=6.5, frameon=False, loc="upper left")
    _save(fig, out)


def rq3_cost(res: Path, out: Path) -> None:
    """Quality against retained history -- the cost that scales with deployment.

    Wall-clock belongs to one machine; how many labelled windows a policy must
    keep is a property of the policy, so that is the axis plotted.
    """
    cost = res / "rq3_cost_live.csv"
    if not cost.exists():
        print("    fig_rq3_cost: no cost results yet")
        return
    c = pd.read_csv(cost).groupby("policy").agg(
        retained=("retained_windows", "max"), ms=("score_ms_per_window", "mean"))
    f = pd.read_csv(res / "rq1_rq3_live.csv").pivot_table(
        index="policy", values="f1", aggfunc="max")
    fig, ax = _fig()
    for pol in ("static", "periodic", "online"):
        if pol not in c.index or pol not in f.index:
            continue
        m, _, col, lab = STYLE[pol]
        # +1 so a policy retaining nothing is plottable on a log axis
        ax.scatter(c.loc[pol, "retained"] + 1, f.loc[pol, "f1"], marker=m,
                   s=38, color=col, label=lab, zorder=3)
    ax.set_xscale("log")
    ax.set_xlabel("labelled windows retained ($+1$)", fontsize=8)
    ax.set_ylabel("best F1 on $R_1$--$R_3$", fontsize=8)
    ax.set_ylim(0, 1.0)
    ax.legend(fontsize=6.5, frameon=False, loc="upper right")
    _save(fig, out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="data/results_campaign")
    ap.add_argument("--figures", default="../paper/paper_IEEE")
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[1]
    res = (root / args.results).resolve()
    fig_dir = (root / args.figures).resolve()
    if not (res / "rq1_rq3_live.csv").exists():
        raise SystemExit(f"ABORT: no rq1_rq3_live.csv in {res}")
    import json
    floor = json.loads((res / "campaign_summary.json").read_text())["always_alarm_f1"]
    print(f"[*] {res} -> {fig_dir}")
    rq1(res, fig_dir / "fig_rq1_completeness.pdf", floor)
    rq3_head(res, fig_dir / "fig_rq3_headline.pdf", floor)
    rq3_cost(res, fig_dir / "fig_rq3_cost.pdf")
    print("[*] done -- rebuild the paper")


if __name__ == "__main__":
    main()
