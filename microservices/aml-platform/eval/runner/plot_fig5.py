"""Figure generation from scored results — and only from scored results.

This script replaces ml/ml-engine/gen_fig5.py, which simulated its inputs.

The structural difference is the point of this file: it has no data of its own.
There is no default, no fallback, no `--demo` mode, and no synthetic path. If the
scored results file is absent it exits non-zero and draws nothing. If a
particular measurement is missing, the panel shows an explicit "no data" slot
rather than a bar — a gap stays visible instead of being filled with something
plausible.

It also emits a LaTeX macro file next to the figure containing the exact numbers
plotted, so the prose in main.tex cites the measurements rather than a
transcription of them.

Usage:
    python eval/runner/plot_fig5.py --run latest
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker as ticker  # noqa: E402
import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

import paper_values  # noqa: E402
import provenance  # noqa: E402
from score import MODALITY_ORDER, RCA_METHODS  # noqa: E402

EVAL_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = EVAL_ROOT / "results"

# RQ1's three configurations are ordered (each adds a pillar), so magnitude is
# encoded with a single-hue sequential ramp, light to dark.
SEQ_BLUE = ["#9ECAE1", "#4292C6", "#08519C"]
# RQ2's three methods are unordered identities, so a categorical palette.
# Validated: all five checks pass on a light surface, worst adjacent CVD dE 11.0.
CAT = ["#0072B2", "#D55E00", "#009E73"]
LINE = "#0072B2"
GRID = "#FFFFFF"
PANEL_BG = "#F5F5F5"
PANEL_EDGE = "#BDBDBD"
REF_GREY = "#757575"
NO_DATA_GREY = "#9E9E9E"

MODALITY_LABELS = {
    "metrics_only": "M only",
    "metrics_logs": "M+L",
    "all_three": "All 3",
}
RCA_LABELS = {
    "threshold": "Threshold",
    "trace": "Trace",
    "platform_pearson": "Pearson",
}

plt.rcParams.update({
    "font.family": "serif",
    "font.size": 8,
    "axes.titlesize": 9,
    "axes.titleweight": "bold",
    "axes.labelsize": 8,
    "xtick.labelsize": 7,
    "ytick.labelsize": 7,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "figure.dpi": 150,
    "savefig.dpi": 300,
    "savefig.bbox": "tight",
    "text.usetex": False,
})


def load_scored(run: str) -> tuple[dict[str, Any], Path]:
    scored_dir = RESULTS_DIR / "scored"
    if run == "latest":
        files = sorted(scored_dir.glob("*.json"))
        if not files:
            raise SystemExit(
                f"No scored results in {scored_dir}.\n"
                "There is nothing to plot. Run, in order:\n"
                "  python eval/runner/run_experiment.py\n"
                "  python eval/runner/score.py\n"
                "This script will not invent data to draw."
            )
        path = files[-1]
    else:
        path = scored_dir / f"{run}.json"
        if not path.exists():
            raise SystemExit(
                f"No scored results at {path}.\n"
                "This script will not invent data to draw."
            )
    return provenance.read_stamped(path), path


def _err(ci: dict[str, Any]) -> tuple[float, float] | None:
    """Asymmetric error bar from a bootstrap CI, or None if there isn't one."""
    if ci.get("mean") is None or ci.get("lo") is None or ci.get("hi") is None:
        return None
    return (max(0.0, ci["mean"] - ci["lo"]), max(0.0, ci["hi"] - ci["mean"]))


def _style_panel(ax) -> None:
    ax.set_facecolor(PANEL_BG)
    for sp in ax.spines.values():
        sp.set_edgecolor(PANEL_EDGE)
    ax.grid(axis="y", color=GRID, linewidth=1.0, zorder=1)


def _bar_panel(ax, cis: list[dict[str, Any]], labels: list[str],
               colors: list[str], title: str, xlabel: str, ylabel: str) -> None:
    _style_panel(ax)
    x = np.arange(len(labels))

    for i, ci in enumerate(cis):
        if ci.get("mean") is None:
            # A measurement that does not exist is drawn as absent, not as zero.
            ax.text(i, 0.5, "no\ndata", ha="center", va="center", fontsize=6,
                    color=NO_DATA_GREY, style="italic", zorder=3)
            continue
        err = _err(ci)
        ax.bar(i, ci["mean"], color=colors[i], edgecolor="#37474F",
               linewidth=0.6, width=0.5, zorder=3)
        if err:
            ax.errorbar(i, ci["mean"], yerr=[[err[0]], [err[1]]], fmt="none",
                        ecolor="#37474F", elinewidth=0.9, capsize=2.5,
                        capthick=0.9, zorder=4)
        top = ci["mean"] + (err[1] if err else 0.0)
        ax.text(i, top + 0.03, f"{ci['mean']:.2f}", ha="center", va="bottom",
                fontsize=6, fontweight="bold", zorder=4)
        ax.text(i, 0.04, f"n={ci['n']}", ha="center", va="bottom", fontsize=5,
                color="#455A64", zorder=4)

    ax.axhline(1.0, color=REF_GREY, linestyle="--", linewidth=0.9, zorder=2)
    ax.set_ylim(0, 1.22)
    ax.set_xlim(-0.65, len(labels) - 0.35)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=6.5)
    ax.set_xlabel(xlabel, fontsize=7, labelpad=2)
    ax.set_ylabel(ylabel, fontsize=7)
    ax.set_title(title, pad=4)
    ax.yaxis.set_major_locator(ticker.MultipleLocator(0.2))
    ax.tick_params(axis="y", labelsize=6.5)


def _rq3_panel(ax, rq3: dict[str, Any] | None, slo_ms: float) -> None:
    _style_panel(ax)
    ax.set_title("RQ3: Trace Overhead", pad=4)
    ax.set_xlabel("Sampling rate (%)", fontsize=7, labelpad=2)
    ax.set_ylabel("p95 (ms)", fontsize=7)

    if not rq3 or not rq3.get("points"):
        ax.text(0.5, 0.5, "no data\n(RQ3 sweep not run)", ha="center", va="center",
                transform=ax.transAxes, fontsize=6.5, color=NO_DATA_GREY,
                style="italic")
        ax.set_xticks([])
        ax.set_yticks([])
        return

    pts = [p for p in rq3["points"] if p["p95_ms"].get("mean") is not None]
    if not pts:
        ax.text(0.5, 0.5, "no data", ha="center", va="center",
                transform=ax.transAxes, fontsize=6.5, color=NO_DATA_GREY,
                style="italic")
        return

    rates = [p["rate_pct"] for p in pts]
    means = [p["p95_ms"]["mean"] for p in pts]
    lo = [p["p95_ms"]["mean"] - (p["p95_ms"]["lo"] or p["p95_ms"]["mean"]) for p in pts]
    hi = [(p["p95_ms"]["hi"] or p["p95_ms"]["mean"]) - p["p95_ms"]["mean"] for p in pts]

    ax.errorbar(rates, means, yerr=[lo, hi], color=LINE, linewidth=1.6,
                marker="o", markersize=4.5, markerfacecolor=LINE,
                markeredgecolor="white", markeredgewidth=0.6,
                ecolor="#37474F", elinewidth=0.9, capsize=2.5, zorder=3)
    ax.axhline(slo_ms, color=REF_GREY, linestyle="--", linewidth=0.9, zorder=2)
    ax.text(2, slo_ms * 1.05, f"SLO {slo_ms:.0f} ms", ha="left", va="bottom",
            fontsize=5.5, color=REF_GREY)

    ax.set_xlim(-5, 108)
    ax.set_ylim(0, max(max(means) + max(hi), slo_ms) * 1.25)
    ax.set_xticks(rates)
    ax.tick_params(axis="both", labelsize=6.5)
    n = pts[0]["p95_ms"].get("n")
    if n:
        ax.text(0.97, 0.04, f"n={n} per rate", ha="right", va="bottom",
                transform=ax.transAxes, fontsize=5, color="#455A64")


PAPER_DIR = EVAL_ROOT.parent / "paper_journal"
MANUSCRIPT = PAPER_DIR / "sn-article.tex"
MEAS_IN_TEX = re.compile(r"\\measc?\{([A-Za-z]+)\}")


def macros_the_paper_asks_for() -> list[str]:
    """Every \\meas{} name in the manuscript, so the run can report its own gaps.

    Reading the requirement out of the paper rather than keeping a second list
    here means the two cannot fall out of step: a quantity added to the
    manuscript shows up as unproduced on the next run, which is what should
    happen.
    """
    if not MANUSCRIPT.exists():
        return []
    # Comment lines document the mechanism and name \meas in the process; they
    # are not requests for a measurement. Without this the preamble's own
    # explanation registered a macro called "macro" that no run could ever
    # produce.
    body = "\n".join(
        line for line in MANUSCRIPT.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("%")
    )
    return sorted(set(MEAS_IN_TEX.findall(body)))


def emit_latex_macros(scored: dict[str, Any], path: Path) -> list[str]:
    """Write the run's numbers as the LaTeX macros the manuscript reads.

    Returns the names the paper asks for that this run could not produce. The
    previous version wrote `??` for those, which put something in every slot and
    let the placeholder gate count them as done. They are now simply absent, so
    the manuscript keeps rendering them red.
    """
    expected = macros_the_paper_asks_for()
    text = paper_values.render(scored, expected)
    path.write_text(text, encoding="utf-8")

    # The manuscript reads its own copy: MiKTeX will not \input a path that
    # climbs above the document's directory. Both are written here, from the
    # same string, so the build input cannot be a stale or edited version of the
    # run's artefact. check_placeholders.py compares them and fails if they
    # differ, which is what stops the copy becoming a place to type a number.
    if MANUSCRIPT.exists():
        (PAPER_DIR / "fig5_values.tex").write_text(text, encoding="utf-8")

    produced = set(paper_values.build(scored))
    return [name for name in expected if name not in produced]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", default="latest")
    ap.add_argument("--outdir", type=Path, default=RESULTS_DIR / "figures")
    ap.add_argument("--withdraw", action="store_true",
                    help="Rewrite the values files with no macros at all, for "
                         "when the run behind the current numbers has been "
                         "withdrawn. The manuscript then renders every quantity "
                         "as a placeholder again, which is what it should show "
                         "when nothing valid has been measured. No figure is "
                         "drawn and no scored run is read.")
    args = ap.parse_args()

    if args.withdraw:
        # Deleting the values file is not an option: the manuscript \inputs it
        # and the build would fail rather than show placeholders. Hand-editing
        # it is the one thing this whole arrangement exists to prevent. So the
        # harness writes it, empty, and the count goes back to what it was.
        expected = macros_the_paper_asks_for()
        missing = emit_latex_macros({}, args.outdir / "fig5_values.tex")
        print(f"Withdrawn. {len(missing)} of {len(expected)} quantities now "
              f"render as placeholders again.")
        print(f"  {args.outdir / 'fig5_values.tex'}")
        print(f"  {PAPER_DIR / 'fig5_values.tex'}")
        return 0

    scored, src = load_scored(args.run)
    args.outdir.mkdir(parents=True, exist_ok=True)

    fig, axes = plt.subplots(1, 3, figsize=(7.5, 3.0), layout="constrained")

    _bar_panel(
        axes[0],
        [scored["rq1_detection_f1"]["overall"][m] for m in MODALITY_ORDER],
        [MODALITY_LABELS[m] for m in MODALITY_ORDER],
        SEQ_BLUE, "RQ1: Detection F1", "Modality", "F1 score",
    )
    _bar_panel(
        axes[1],
        [scored["rq2_rca_accuracy"]["overall"][m]["top1"] for m in RCA_METHODS],
        [RCA_LABELS[m] for m in RCA_METHODS],
        CAT, "RQ2: RCA Accuracy", "Method", "Top-1 accuracy",
    )
    _rq3_panel(axes[2], scored.get("rq3_trace_overhead"),
               slo_ms=scored.get("slo_ms", 500))

    fig.suptitle("", fontsize=1)  # keep constrained_layout from clipping titles

    pdf = args.outdir / "fig5_eval.pdf"
    png = args.outdir / "fig5_eval.png"
    fig.savefig(pdf, format="pdf")
    fig.savefig(png, format="png", dpi=300)

    tex = args.outdir / "fig5_values.tex"
    unproduced = emit_latex_macros(scored, tex)

    print(f"Source     : {src}")
    print(f"Trials     : {scored['trials_scored']} scored "
          f"of {scored['trials_total']}")
    print(f"Failures   : {len(scored['failure_cases'])} cases recorded")
    print(f"Figure     : {pdf}")
    print(f"           : {png}")
    print(f"LaTeX vals : {tex}")
    if not scored.get("rq3_trace_overhead"):
        print("\nNote: RQ3 panel drawn as 'no data' — the sampling-rate sweep has "
              "not been run. Run eval/runner/run_rq3.py to populate it.")

    if unproduced:
        print(f"\n{len(unproduced)} quantity(ies) the manuscript asks for that "
              f"this run did not produce. Each stays a red placeholder in the "
              f"paper until it does:")
        for name in unproduced:
            print(f"    \\{name}    {_why_missing(name)}")
        print("  eval/MEASUREMENT_MAP.md says which stage fills each one.")
    return 0


def _why_missing(name: str) -> str:
    """Point at the stage that would have produced this macro."""
    if name.startswith("rqThree"):
        return "run_rq3.py, then merge_rq3.py"
    if name in ("narrationLatency", "schemaConformanceBefore",
                "schemaConformanceAfter", "schemaConformanceN"):
        return "narration.py"
    if name.startswith("egress"):
        return "egress.py"
    if name in ("promSampleRate", "lokiIngestRate", "tempoSpanRate",
                "achievedRequestRate"):
        return "run_experiment.py (collect_pipeline_rates)"
    if name == "detectionToActionLatency":
        return "run_experiment.py (collect_remediations)"
    if name == "rqTwoCascadeReachability":
        return "run_experiment.py (collect_service_graph) + causal-cascade trials"
    return "run_experiment.py, then score.py"


if __name__ == "__main__":
    raise SystemExit(main())
