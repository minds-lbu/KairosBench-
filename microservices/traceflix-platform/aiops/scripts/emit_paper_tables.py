#!/usr/bin/env python3
"""Emit the paper's result tables from the measured campaign.

The campaign runs for a day and its tables must be regenerated when it finishes,
so the numbers live in generated files the paper ``\\input``s rather than in the
.tex itself. Editing bare_jrnl.tex by hand once per re-run is how a stale figure
survives into a submission -- and this paper is being rewritten precisely because
one class of number turned out not to mean what it said.

Writes to paper/paper_IEEE/tables/:

    campaign_macros.tex   \\camWindows, \\camEpisodes, ... for prose
    rq1_body.tex          detection F1 by configuration
    rq3_head_body.tex     policy x configuration on the drifted stream
    rq4_body.tex          model family x configuration
    rq2_body.tex          localisation, C2 vs C3, flat vs graph-aware
    shift_body.tex        measured operating-point displacement per regime

Every file is a tabular *body* only -- rows and rules, no header, caption or
label -- so the paper keeps control of presentation and this script only ever
supplies numbers.

    python scripts/emit_paper_tables.py
    python scripts/emit_paper_tables.py --results data/results_campaign
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

# Run as `python scripts/emit_paper_tables.py`, which puts scripts/ on sys.path
# and not the package root, so the root has to be added before an aiops-level
# import.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from durability import atomic_path  # noqa: E402


CFG_NAME = {"C1": "Metrics-Only", "C2": "Metrics${+}$Logs",
            "C3": "${+}$Traces", "C4": "Full MELT"}
POLICY_NAME = {
    "static": "Static (frozen $R_0$)",
    "periodic": "Periodic refit",
    "online": "Online adaptive",
    "static_oracle_threshold": "Static ${+}$ oracle threshold",
    "reference_R0_heldout": "$R_0$ held-out reference",
}
POLICY_ORDER = ["reference_R0_heldout", "static", "static_oracle_threshold",
                "periodic", "online"]


def _f(x, nd=3):
    """Format, or an em-dash where the cell was not scorable."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return "---"
    return "---" if v != v else f"{v:.{nd}f}"


def _write(out: Path, body: str) -> None:
    r"""Write a tabular body safely for \input inside an alignment.

    Two things bite here and both are invisible in the file. LaTeX reads the file
    mid-alignment, so its final newline becomes a space and, with \bottomrule
    next, that ends the alignment early -- "Misplaced \noalign" followed by a
    cascade of "Misplaced \omit". A trailing % swallows it. Separately, Python's
    text mode on Windows writes CRLF, putting a stray carriage return inside
    every row; newline="\n" keeps the file as LaTeX expects it.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    # Replaced atomically. The paper is compiled while these are being
    # regenerated, and a table caught half-written is not a stale table but
    # a broken alignment -- which fails the build rather than the row.
    with atomic_path(out) as tmp:
        with open(tmp, "w", encoding="utf8", newline="\n") as fh:
            fh.write(body.rstrip("\n") + "%\n")


def _placeholder(out: Path, ncols: int, what: str) -> None:
    """A loud row, so a table whose results are not in yet still builds.

    The paper must stay compilable at every moment of a multi-day campaign --
    a document that cannot be built is a document nobody checks. The row is
    deliberately conspicuous and carries \\pending, which is the token grepped
    for before submission.
    """
    # A complete one-column tabular, not a bare row: the paper \inputs these in
    # place of the whole table, so a body without \begin{tabular} puts every & in
    # the file outside an alignment.
    out.parent.mkdir(parents=True, exist_ok=True)
    _write(out, "\n".join([
        "\\begin{tabular}{@{}l@{}}",
        "\\toprule",
        f"\\pending{{{what}}} \\\\",
        "\\bottomrule",
        "\\end{tabular}",
    ]))
    print(f"    {out.stem}: placeholder ({what})")


def _tabular(out: Path, colspec: str, header: str, rows: list[str],
             notes: list[str] | None = None) -> None:
    """A complete tabular, ready to be \\input between paragraphs.

    Notes are set as a wrapped paragraph *below* the tabular, not as
    \\multicolumn rows inside it. A tabular is as wide as its widest row, so a
    note longer than the column made the whole table overfull -- 11 of the 13
    tables here were, by up to 103pt against a 252pt column -- and the table
    then ran into the gutter. Hand-splitting a note into shorter rows only
    postpones that until the next wording change, which is how these drifted
    back over. Set as a paragraph, the note breaks at \\columnwidth on its own
    and the tabular is sized by its data alone. Callers may still pass several
    strings; they are joined into one flowing note.
    """
    body = ["\\begin{tabular}{" + colspec + "}", "\\toprule", header + " \\\\",
            "\\midrule", *rows, "\\bottomrule", "\\end{tabular}"]
    if notes:
        body[-1] += "%"
        body.append("\\par\\addvspace{1.5pt}%")
        # \scriptsize, not \footnotesize: wrapping the notes rather than letting
        # them run off the page costs real lines, and at the table font that was
        # a whole page over the 13 tables.
        body.append("{\\scriptsize\\raggedright " + " ".join(notes) + "\\par}")
    _write(out, "\n".join(body))


def macros(res: Path, out: Path) -> None:
    s = json.loads((res / "campaign_summary.json").read_text())
    shift = json.loads((res / "regime_shift.json").read_text())
    lines = [
        "% generated by scripts/emit_paper_tables.py -- do not edit",
        f"\\newcommand{{\\camWindows}}{{{s['windows']:,}}}",
        f"\\newcommand{{\\camAnomalous}}{{{s['anomalous']:,}}}",
        f"\\newcommand{{\\camPrevalence}}{{{s['prevalence']:.3f}}}",
        f"\\newcommand{{\\camFloor}}{{{s['always_alarm_f1']:.3f}}}",
        f"\\newcommand{{\\camHours}}{{{s['hours']:.1f}}}",
    ]
    # Spelled out, because a TeX control sequence cannot contain a digit:
    # \camR0Windows defines \camR and leaves "0Windows" as body text, which
    # surfaces far away as "Missing number, treated as zero".
    WORD = {"R0": "RZero", "R1": "ROne", "R2": "RTwo", "R3": "RThree"}
    for reg in ("R0", "R1", "R2", "R3"):
        n = s["by_regime"].get(reg, 0)
        lines.append(f"\\newcommand{{\\cam{WORD[reg]}Windows}}{{{n:,}}}")
        d = shift.get(reg, {})
        if reg != "R0" and d:
            lines.append(
                f"\\newcommand{{\\cam{WORD[reg]}Shift}}{{{d['shift']:.2f}}}")
    # Figures the prose quotes. They live here for the same reason the tables do:
    # a number typed into a sentence is the one that survives a re-run and
    # contradicts the table above it.
    rq = res / "rq1_rq3_live.csv"
    if rq.exists():
        p = pd.read_csv(rq).pivot_table(index="config", columns="policy",
                                        values="f1")
        cfgs = [c for c in ("C1", "C2", "C3", "C4") if c in p.index]
        lo, hi = cfgs[0], cfgs[-1]

        def add(name, val, nd=3):
            lines.append(f"\\newcommand{{\\cam{name}}}{{{val:.{nd}f}}}")

        for pol, tag in (("reference_R0_heldout", "Ref"), ("static", "Static"),
                         ("periodic", "Periodic"), ("online", "Online"),
                         ("static_oracle_threshold", "Oracle")):
            if pol in p.columns:
                add(f"{tag}Lo", float(p.loc[lo, pol]))
                add(f"{tag}Hi", float(p.loc[hi, pol]))
        if "online" in p.columns and len(cfgs) == 4:
            o = p["online"]
            add("IncLogs", float(o["C2"] - o["C1"]))
            add("IncTraces", float(o["C3"] - o["C2"]))
            add("IncEvents", float(o["C4"] - o["C3"]))
    _write(out, "\n".join(lines) + "\n")
    print(f"    macros: {s['windows']:,} windows, prevalence {s['prevalence']:.3f}, "
          f"floor {s['always_alarm_f1']:.3f}")


def rq1(res: Path, out: Path) -> None:
    """Detection F1 by configuration: the R0 reference and the drifted stream.

    The drifted column is the *online* policy -- the detector one would actually
    deploy -- matching how the question is posed in the paper.
    """
    src = res / "rq1_rq3_live.csv"
    if not src.exists():
        return _placeholder(out, 6, "RQ1: policy sweep still running")
    df = pd.read_csv(src)
    ref = df[df.policy == "reference_R0_heldout"].set_index("config")
    drift = df[df.policy == "online"].set_index("config")
    rows, prev = [], None
    for c in ("C1", "C2", "C3", "C4"):
        if c not in ref.index or c not in drift.index:
            continue
        fd = float(drift.loc[c, "f1"])
        delta = "---" if prev is None else f"${fd - prev:+.3f}$"
        prev = fd
        rows.append(f"{c} & {CFG_NAME[c]} & {int(ref.loc[c, 'n_feat'])} & "
                    f"{_f(ref.loc[c, 'f1'], 4)} & {_f(fd, 4)} & {delta} \\\\")
    _tabular(out, "@{}llcccc@{}",
             "Config & Name & Feat. & F1 ref. & F1 drift & $\\Delta$", rows,
             ["$\\Delta$: increment over the previous row. Reference is the held-out $R_0$ "
              "slice; drift is the online policy."])
    print(f"    rq1: {len(rows)} configurations")


def rq3_head(res: Path, out: Path) -> None:
    """Configuration per row, policy per column, each cell F1 with its spread.

    The spread is a moving-block bootstrap over the scored stream, merged into
    this table rather than repeated in one of its own: the two carried identical
    cells. It is sampling variability, not run-to-run variability -- a measured
    campaign cannot be re-seeded; see the sampling-spread subsection.
    """
    src = res / "rq1_rq3_live.csv"
    if not src.exists():
        return _placeholder(out, 4, "RQ3: policy sweep still running")
    df = pd.read_csv(src)
    piv = df.pivot_table(index="config", columns="policy", values="f1")
    sd = {}
    sp = res / "rq3_spread_live.csv"
    if sp.exists():
        s = pd.read_csv(sp)
        sd = {(r["config"], r["policy"]): r["f1_sd"] for _, r in s.iterrows()}
    rows = []
    for c in ("C1", "C2", "C3", "C4"):
        if c not in piv.index:
            continue
        cells = []
        for pol in ("static", "periodic", "online"):
            v = piv.loc[c].get(pol)
            if pd.isna(v):
                cells.append("---")
            elif (c, pol) in sd:
                cells.append(f"${v:.3f} \\pm {sd[(c, pol)]:.3f}$")
            else:
                cells.append(f"${v:.3f}$")
        rows.append(f"{c} {CFG_NAME[c]} & " + " & ".join(cells) + " \\\\")
    _tabular(out, "@{}lccc@{}", "Config & static & periodic & online", rows,
             ["F1 on the $R_1$--$R_3$ stream, mean $\\pm$ sd over 200 moving-block "
              "resamples.",
              "This is \\emph{sampling} variability; run-to-run variability would "
              "need repeated campaigns."])
    print(f"    rq3: {len(rows)} configurations (with spread)")


def rq3_prf(res: Path, out: Path) -> None:
    """Precision, recall and AUC per policy, which F1 alone hides.

    The stale-normal signature lives in this table: a boundary fitted to an
    operating point the stream has left misclassifies the *new normal*, so it is
    precision that collapses while recall stays high -- the detector keeps firing,
    increasingly on healthy windows.
    """
    src = res / "rq1_rq3_live.csv"
    if not src.exists():
        return _placeholder(out, 5, "RQ3 precision/recall: sweep still running")
    df = pd.read_csv(src)
    rows = []
    for c in ("C1", "C2", "C3", "C4"):
        sub = df[df.config == c].set_index("policy")
        first = True
        for pol in ("static", "periodic", "online"):
            if pol not in sub.index:
                continue
            r = sub.loc[pol]
            head = f"{c} & " if first else " & "
            first = False
            rows.append(f"{head}{pol} & {_f(r['precision'])} & {_f(r['recall'])} "
                        f"& {_f(r['auc_roc'])} \\\\")
    _tabular(out, "@{}llccc@{}",
             "Config & Policy & Precision & Recall & AUC-ROC", rows,
             ["A policy losing precision and recall together has a boundary of the wrong "
              "shape, not one merely displaced."])
    print(f"    rq3-prf: {len(rows)} rows")


def rq3_recal(res: Path, out: Path) -> None:
    """The two controls: a trivial floor, and an oracle threshold from future labels.

    Together they answer the objection that a stale detector merely needs
    re-tuning. If a threshold chosen with knowledge of the test labels cannot
    recover the frozen model, no threshold available in production could.
    """
    src = res / "rq1_rq3_live.csv"
    summ = res / "campaign_summary.json"
    if not (src.exists() and summ.exists()):
        return _placeholder(out, 5, "RQ3 controls: sweep still running")
    df = pd.read_csv(src)
    floor = json.loads(summ.read_text())["always_alarm_f1"]
    piv = df.pivot_table(index="config", columns="policy", values="f1")
    cfgs = [c for c in ("C1", "C2", "C3", "C4") if c in piv.index]
    rows = [
        "Always-alarm (trivial floor) & "
        + " & ".join(f"{floor:.3f}" for _ in cfgs) + " \\\\",
    ]
    for pol, label in (("static", "Static (frozen $R_0$)"),
                       ("static_oracle_threshold", "Static ${+}$ oracle threshold"),
                       ("periodic", "Periodic refit"),
                       ("periodic_regime_aware",
                        "Periodic refit, current regime only"),
                       ("online", "Online adaptive")):
        if pol not in piv.columns:
            continue
        rows.append(f"{label} & "
                    + " & ".join(_f(piv.loc[c, pol]) for c in cfgs) + " \\\\")
    _tabular(out, "@{}l" + "c" * len(cfgs) + "@{}",
             "Detector & " + " & ".join(cfgs), rows,
             ["The oracle threshold is chosen with knowledge of the test labels: an upper "
              "bound on any recalibration."])
    print(f"    rq3-recal: {len(rows)} rows")


def rq3_regime(res: Path, out: Path) -> None:
    """F1 per operating point, which the R1--R3 aggregate averages away.

    The three regimes are not equidistant from R0 and not equally hard, so a
    policy that survives one and fails another is invisible in a single figure.
    """
    src = res / "rq3_regime_live.csv"
    if not src.exists():
        return _placeholder(out, 5, "RQ3 per-regime: sweep still running")
    df = pd.read_csv(src)
    piv = df.pivot_table(index=["config", "policy"], columns="regime", values="f1")
    regs = [r for r in ("R1", "R2", "R3") if r in piv.columns]
    rows = []
    for cfg in ("C1", "C2", "C3", "C4"):
        first = True
        for pol in ("static", "periodic", "online"):
            if (cfg, pol) not in piv.index:
                continue
            head = f"{cfg} & " if first else " & "
            first = False
            rows.append(f"{head}{pol} & "
                        + " & ".join(_f(piv.loc[(cfg, pol), r]) for r in regs)
                        + " \\\\")
    _tabular(out, "@{}ll" + "c" * len(regs) + "@{}",
             "Config & Policy & " + " & ".join(regs), rows,
             ["Regimes are ordered by index, not by displacement; "
              "Table~\\ref{tab:rq3-sweep} gives the latter."])
    print(f"    rq3-regime: {len(rows)} rows")


def rq3_spread(res: Path, out: Path) -> None:
    """Mean F1 and a bootstrap interval, replacing the generated study's seeds.

    One measured campaign cannot be re-seeded, so this is sampling variability
    rather than run-to-run variability, and the caption says so.
    """
    src = res / "rq3_spread_live.csv"
    if not src.exists():
        return _placeholder(out, 4, "RQ3 spread: sweep still running")
    df = pd.read_csv(src).set_index(["config", "policy"])
    rows = []
    for cfg in ("C1", "C2", "C3", "C4"):
        cells = []
        for pol in ("static", "periodic", "online"):
            if (cfg, pol) in df.index:
                r = df.loc[(cfg, pol)]
                cells.append(f"${r['f1_mean']:.3f} \\pm {r['f1_sd']:.3f}$")
            else:
                cells.append("---")
        rows.append(f"{cfg} {CFG_NAME[cfg]} & " + " & ".join(cells) + " \\\\")
    _tabular(out, "@{}lccc@{}", "Config & static & periodic & online", rows,
             ["Mean $\\pm$ sd over 200 moving-block resamples. This is \\emph{sampling} "
              "variability;",
              "run-to-run variability would require repeated campaigns and is not "
              "claimed."])
    print(f"    rq3-spread: {len(rows)} rows")


def rq3_cost(res: Path, out: Path) -> None:
    """What each policy costs to operate.

    The structural columns follow from the policy and reproduce exactly; the
    wall-clock column is a property of one machine and one pass, and the argument
    rests on the former plus the order of magnitude of the latter.
    """
    src = res / "rq3_cost_live.csv"
    if not src.exists():
        return _placeholder(out, 5, "RQ3 cost: sweep still running")
    df = pd.read_csv(src)
    agg = df.groupby("policy").agg(
        refits=("refits", "max"), retained=("retained_windows", "max"),
        kb=("footprint_kb", "mean"), ms=("score_ms_per_window", "mean"))
    rows = []
    for pol in ("static", "periodic", "online"):
        if pol not in agg.index:
            continue
        r = agg.loc[pol]
        kb = "---" if r["kb"] != r["kb"] else f"{r['kb']:,.0f}"
        rows.append(f"{pol} & {int(r['refits'])} & {int(r['retained']):,} & "
                    f"{kb} & {r['ms']:.3f} \\\\")
    _tabular(out, "@{}lcccc@{}",
             "Policy & Refits & Retained windows & Footprint (kB) & ms/window",
             rows,
             ["Refits, retained windows and footprint follow from the policy. The "
              "per-window time is",
              "one machine and one pass, quoted as an order of magnitude only."])
    print(f"    rq3-cost: {len(rows)} rows")


def policy_grid(res: Path, out: Path) -> None:
    """Family x policy, every family under every policy it can support.

    The cell a batch learner cannot occupy is printed as such rather than left
    blank: that a Random Forest has no online column is the reason the earlier
    comparison was confounded, and it should be visible in the table that
    replaces it.
    """
    src = res / "policy_grid.csv"
    if not src.exists():
        return _placeholder(out, 4, "policy grid: still running")
    df = pd.read_csv(src)
    sup = df[df["supported"] == True]  # noqa: E712
    piv = sup.pivot_table(index="family", columns="policy", values="f1")
    unsup = set(df[df["supported"] == False]["family"])  # noqa: E712
    order = [f for f in ("Adaptive Random Forest", "Hoeffding Adaptive Tree",
                         "Gaussian Naive Bayes", "Linear SGD",
                         "Random Forest (batch)",
                         "Isolation Forest (unsupervised)") if f in piv.index]
    rows = []
    for fam in order:
        cells = []
        for pol in ("static", "periodic", "online"):
            v = piv.loc[fam].get(pol)
            if pd.isna(v):
                cells.append("n/a" if fam in unsup else "---")
            else:
                cells.append(f"{v:.3f}")
        rows.append(f"{fam} & " + " & ".join(cells) + " \\\\")
    _tabular(out, "@{}lccc@{}", "Family & static & periodic & online", rows,
             ["Mean F1 over C1--C4 on the $R_1$--$R_3$ stream. Along a row only the moment "
              "the model may",
              "learn differs. `n/a': the learner cannot be updated per window."])
    print(f"    policy-grid: {len(rows)} families")


def delay(res: Path, out: Path) -> None:
    """Detection delay and miss rate -- whether an alarm arrives during the fault."""
    src = res / "policy_grid.csv"
    if not src.exists():
        return _placeholder(out, 5, "detection delay: grid still running")
    df = pd.read_csv(src)
    sup = df[(df["supported"] == True) & (df["config"] == "C4")]  # noqa: E712
    rows = []
    for _, r in sup.sort_values("f1", ascending=False).iterrows():
        dw = r.get("delay_windows_median")
        ds = r.get("delay_seconds_median")
        rows.append(
            f"{r['family']} & {r['policy']} & {_f(r['f1'])} & "
            f"{'---' if pd.isna(dw) else f'{dw:.0f}'} & "
            f"{'---' if pd.isna(ds) else f'{ds:.0f}'} & "
            f"{_f(r.get('miss_rate'), 2)} \\\\")
    _tabular(out, "@{}llcccc@{}",
             # Two-level header: spelling "Delay" out in both columns made them
             # header-driven and the table 35pt wider than the column.
             " &  &  & \\multicolumn{2}{c}{Delay} &  \\\\ \\cmidrule(lr){4-5}"
             " Family & Policy & F1 & win. & s & Miss rate", rows,
             ["Median from a fault entering a service to the first alarm on it, at C4. "
              "Never-flagged episodes",
              "count in the miss rate, not the median. Windows are sampled every "
              "15\\,s (\\S\\ref{sec:dgp})."])
    print(f"    delay: {len(rows)} rows")


def decision(res: Path, out: Path) -> None:
    """What to deploy, given the telemetry you have and how fast labels arrive.

    The two axes are the constraints an operator actually faces. Telemetry
    completeness is a budget decision made before any detector exists; label
    latency decides which policies are even available, since online learning
    presumes a label arrives while the window is still current and periodic
    retraining only presumes one arrives eventually. Where no labels arrive at
    all, the only admissible detector is unsupervised.
    """
    src = res / "policy_grid.csv"
    if not src.exists():
        return _placeholder(out, 4, "decision table: grid still running")
    df = pd.read_csv(src)
    sup = df[df["supported"] == True]  # noqa: E712
    unsup_fams = {"Isolation Forest (unsupervised)"}
    rows = []
    for cfg in ("C1", "C2", "C3", "C4"):
        cells = []
        for policies, fams in (
                (("online",), None),                       # labels within a window
                (("periodic",), None),                     # labels arrive late
                (("static", "periodic"), unsup_fams)):     # no labels at all
            sel = sup[(sup.config == cfg) & (sup.policy.isin(policies))]
            if fams is not None:
                sel = sel[sel.family.isin(fams)]
            else:
                sel = sel[~sel.family.isin(unsup_fams)]
            if not len(sel):
                cells.append("---")
                continue
            best = sel.loc[sel["f1"].idxmax()]
            short = (best["family"].replace(" (batch)", "")
                     .replace(" (unsupervised)", "")
                     .replace("Adaptive Random Forest", "ARF")
                     .replace("Hoeffding Adaptive Tree", "HAT")
                     .replace("Gaussian Naive Bayes", "NB")
                     .replace("Isolation Forest", "iForest")
                     .replace("Linear SGD", "SGD")
                     .replace("Random Forest", "RF"))
            cells.append(f"{short} ({best['f1']:.2f})")
        rows.append(f"{cfg} {CFG_NAME[cfg]} & " + " & ".join(cells) + " \\\\")
    _tabular(out, "@{}lccc@{}",
             # Two-level header: repeating "Labels" in three headings made the
             # header the widest row and the table 16pt wider than the column.
             " & \\multicolumn{3}{c}{Label latency} \\\\ \\cmidrule(lr){2-4}"
             " Telemetry available & within a window & late & never", rows,
             ["Best measured family per cell, with its F1. The label column decides which "
              "policies are",
              "admissible: online presumes a label while the window is current, "
              "periodic only eventually."])
    print(f"    decision: {len(rows)} rows")


def rq4(res: Path, out: Path) -> None:
    """Family x configuration. The generated study ran this at C4 alone and then
    used its winner across the whole completeness axis; measuring it at every
    configuration is what removes that extrapolation."""
    p = res / "rq4_live.csv"
    if not p.exists():
        return _placeholder(out, 5, "RQ4: not yet scored")
    df = pd.read_csv(p)
    piv = df.pivot_table(index="family", columns="config", values="f1")
    order = [f for f in ("Gradient Boosting A", "Random Forest",
                         "Gradient Boosting B", "LSTM (temporal)",
                         "Late fusion", "LLM (Qwen2.5-3B)") if f in piv.index]
    rows = []
    for fam in order:
        cells = " & ".join(_f(piv.loc[fam].get(c), 3) for c in ("C1", "C2", "C3", "C4"))
        rows.append(f"{fam} & {cells} \\\\")
    _tabular(out, "@{}lcccc@{}", "Model family & C1 & C2 & C3 & C4", rows,
             ["F1 on the held-out $R_0$ reference. No significance test is run "
              "(\\S\\ref{sec:threats})."])
    print(f"    rq4: {len(rows)} families x {piv.shape[1]} configurations")


def rq2(res: Path, out: Path) -> None:
    p = res / "rq2_live.csv"
    if not p.exists():
        return _placeholder(out, 4, "RQ2: not yet scored")
    df = pd.read_csv(p)
    rows = []
    for ranker, label in (("flat", "Flat ranking"), ("graph", "Graph-aware root")):
        sub = df[df.ranker == ranker].set_index("config")
        cells = " & ".join(_f(sub.loc[c, "top1"], 3) if c in sub.index else "---"
                           for c in ("C2", "C3"))
        n = int(sub["episodes"].max()) if len(sub) else 0
        rows.append(f"{label} & {cells} & {n} \\\\")
    _tabular(out, "@{}lccc@{}", "Ranker & C2 & C3 & Episodes", rows,
             ["Top-1 accuracy. Services are scored by departure from their own healthy "
              "baseline."])
    print(f"    rq2: {len(rows)} rankers")


def shift(res: Path, out: Path) -> None:
    """The measured displacement, which is the drift curve's x-axis."""
    d = json.loads((res / "regime_shift.json").read_text())
    names = {"R1": "Latency regression", "R2": "Scale-out",
             "R3": "Combined"}
    rows = []
    for reg in ("R1", "R2", "R3"):
        e = d.get(reg)
        if not e:
            continue
        mx = e.get("max_field")
        largest = (f"\\texttt{{{mx[0].split('.')[-1].replace('_', '\\_')}}} "
                   f"${mx[1]:.1f}\\times$") if mx else "---"
        rows.append(f"{reg} & {names[reg]} & ${e['shift']:.2f}\\times$ & "
                    f"${e['shift_signed']:.2f}\\times$ & "
                    f"{e['n_moved']}/{e['n_fields']} & {largest} \\\\")
    _tabular(out, "@{}llcccl@{}",
             "Regime & Operation & Displ. & Net & Moved & Largest mover", rows,
             ["Displacement is the mean absolute log-ratio against the $R_0$ healthy mean "
              "(Eq.~\\ref{eq:shift});",
              "net is the same average with sign. Divergence means the operation moved "
              "signals oppositely."])
    print(f"    shift: {len(rows)} regimes")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="data/results_campaign")
    ap.add_argument("--tables",
                    default="../paper/paper_IEEE/tables")
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[1]
    res = (root / args.results).resolve()
    out = (root / args.tables).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not (res / "campaign_summary.json").exists():
        raise SystemExit(f"ABORT: no campaign summary in {res}; run "
                         "`python -m ml.experiments.live_campaign` first")
    print(f"[*] {res} -> {out}")
    macros(res, out / "campaign_macros.tex")
    rq1(res, out / "rq1_body.tex")
    rq3_head(res, out / "rq3_head_body.tex")
    rq3_prf(res, out / "rq3_prf_body.tex")
    rq3_recal(res, out / "rq3_recal_body.tex")
    rq3_regime(res, out / "rq3_regime_body.tex")
    rq3_cost(res, out / "rq3_cost_body.tex")
    policy_grid(res, out / "policy_grid_body.tex")
    delay(res, out / "delay_body.tex")
    decision(res, out / "decision_body.tex")
    rq4(res, out / "rq4_body.tex")
    rq2(res, out / "rq2_body.tex")
    shift(res, out / "shift_body.tex")
    print("[*] done -- rebuild the paper to pick them up")


if __name__ == "__main__":
    main()
