"""Turn a scored run into the LaTeX macros the manuscript reads.

This module is the only place where a quantity reported in the paper is defined.
`paper_journal/sn-article.tex` contains no typed numbers at all: every one is a
`\\meas{macro}{description}` that resolves against the file written here, and
renders as a red placeholder when the macro is absent. So the set of macros this
module emits *is* the set of results the paper can state.

Two rules follow from that, and both are load-bearing:

**A macro with no data is not emitted.** It is tempting to write `??` or `n/a`
into the values file so every cell is filled. That would make the manuscript
compile with something in the slot, and `check_placeholders.py` would count the
item as done. Instead the name stays undefined, `\\meas` falls through to `\\TBD`,
the cell renders red, and the gate keeps counting it. Missing has to look
missing all the way to the page.

**Every derived quantity is derived here, not in prose.** The DISC submission's
figure and body text disagreed because both were typed by hand from the same
half-remembered run. A difference in percentage points, a "worst class", a
statement about interval overlap -- each is computed from the scored file and
emitted as its own macro, so the sentence in the paper cannot drift from the
table above it.

The names are the contract with the manuscript. eval/MEASUREMENT_MAP.md lists
every one, what it means, and which part of the harness has to run to fill it.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable

MODALITY_SUFFIX = {
    "metrics_only": "MetricsOnly",
    "metrics_logs": "MetricsLogs",
    "all_three": "AllThree",
}
RCA_SUFFIX = {
    "threshold": "Threshold",
    "trace": "Trace",
    "platform_pearson": "Pearson",
}
RATE_SUFFIX = {
    0.0: "Zero",
    0.1: "Ten",
    0.5: "Fifty",
    0.75: "SeventyFive",
    1.0: "Hundred",
}


# ── rendering ────────────────────────────────────────────────────────────────

def _tex_escape(text: str) -> str:
    return text.replace("%", r"\%").replace("_", r"\_").replace("&", r"\&")


def fmt_ci(ci: dict[str, Any] | None, digits: int = 2, unit: str = "",
           scale: float = 1.0) -> str | None:
    """`0.82 [0.76--0.88]`, or the bare mean when n is too small for an interval.

    Returns None when there is no mean, which keeps the macro out of the values
    file entirely rather than emitting a placeholder that looks like a result.
    """
    if not ci or ci.get("mean") is None:
        return None
    f = f"{{:.{digits}f}}"
    out = f.format(ci["mean"] * scale)
    if ci.get("lo") is not None and ci.get("hi") is not None:
        out += f" [{f.format(ci['lo'] * scale)}--{f.format(ci['hi'] * scale)}]"
    return out + unit


def _emit(values: dict[str, str], name: str, rendered: str | None) -> None:
    """Record a macro, but only when it has a value. See the module docstring."""
    if rendered is not None and rendered != "":
        values[name] = rendered


def _pretty_class(name: str) -> str:
    """`causal-cascade` -> `causal cascade`, for prose. Hyphens are fine in tables."""
    return name.replace("-", " ")


_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}


def _number_word(n: int) -> str:
    """Small counts read better spelled out in a caption."""
    return _WORDS.get(n, str(n))


def _join(items: Iterable[str]) -> str:
    items = list(items)
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


# ── RQ1 ──────────────────────────────────────────────────────────────────────

def _rq1(scored: dict[str, Any], values: dict[str, str]) -> None:
    rq1 = scored.get("rq1_detection_f1") or {}
    overall = rq1.get("overall") or {}
    by_class = rq1.get("by_fault_class") or {}

    for modality, suffix in MODALITY_SUFFIX.items():
        cell = overall.get(modality) or {}
        _emit(values, f"rqOnePrecision{suffix}", fmt_ci(cell.get("precision")))
        _emit(values, f"rqOneRecall{suffix}", fmt_ci(cell.get("recall")))
        _emit(values, f"rqOneFOne{suffix}", fmt_ci(cell))
        _emit(values, f"rqOneLatency{suffix}", fmt_ci(cell.get("latency_s"), digits=1))

    # Per-class F1, as a prose list: "0.91 [..] for latency anomaly, ...".
    for modality, suffix in MODALITY_SUFFIX.items():
        parts = []
        for fc in sorted(by_class):
            rendered = fmt_ci((by_class[fc] or {}).get(modality))
            if rendered:
                parts.append(f"{rendered} for {_pretty_class(fc)}")
        if parts:
            _emit(values, f"rqOneFOneByClass{suffix}", _join(parts))

    # The gain, in percentage points, computed rather than typed.
    best = (overall.get("all_three") or {}).get("mean")
    worst = (overall.get("metrics_only") or {}).get("mean")
    if best is not None and worst is not None:
        _emit(values, "rqOneFOneGainPP", f"{(best - worst) * 100:.1f}")

    # Where metrics alone are weakest, and whether it is a recall or a precision
    # failure. Naming the class without naming the failure mode is the kind of
    # claim that reads as analysis and contains none.
    scores = {fc: (by_class[fc] or {}).get("metrics_only", {}).get("mean")
              for fc in by_class}
    scores = {k: v for k, v in scores.items() if v is not None}
    if scores:
        floor = min(scores.values())
        weakest = [fc for fc, v in scores.items() if v <= floor + 1e-9]
        cell = overall.get("metrics_only") or {}
        p = (cell.get("precision") or {}).get("mean")
        r = (cell.get("recall") or {}).get("mean")
        mode = ""
        if p is not None and r is not None:
            mode = (", a recall failure" if r < p else
                    ", a precision failure" if p < r else
                    ", with precision and recall failing equally")
        _emit(values, "rqOneWeakestClasses",
              f"{_join(_pretty_class(fc) for fc in sorted(weakest))} "
              f"at F1 {floor:.2f}{mode}")

    # Interval overlap between adjacent configurations. If the intervals overlap,
    # the ordering in the table is not separated by this experiment, and the
    # paper has to say so.
    order = ["metrics_only", "metrics_logs", "all_three"]
    labels = {"metrics_only": "metrics only", "metrics_logs": "metrics and logs",
              "all_three": "all three signals"}
    statements = []
    for lo_key, hi_key in zip(order, order[1:]):
        a, b = overall.get(lo_key) or {}, overall.get(hi_key) or {}
        if None in (a.get("lo"), a.get("hi"), b.get("lo"), b.get("hi")):
            continue
        overlaps = a["hi"] >= b["lo"] and b["hi"] >= a["lo"]
        statements.append(
            f"the {labels[lo_key]} and {labels[hi_key]} intervals "
            f"{'overlap' if overlaps else 'do not overlap'}")
    if statements:
        _emit(values, "rqOneIntervalOverlap", _join(statements))


# ── RQ2 ──────────────────────────────────────────────────────────────────────

def _rq2(scored: dict[str, Any], values: dict[str, str]) -> None:
    rq2 = scored.get("rq2_rca_accuracy") or {}
    overall = rq2.get("overall") or {}
    by_class = rq2.get("by_fault_class") or {}

    # Top-3 over a candidate set of three is 1.00 for any method that ranks all
    # of them: it is arithmetic, not accuracy. Reporting "top-3 100 per cent"
    # from a three-service testbed would be the same species of claim as the
    # oracle-thresholded F1 this harness was built to replace, so the number is
    # emitted with the reason it cannot be read as a result.
    n_candidates = len(scored.get("services_under_test")
                       or (scored.get("rq2_platform_unrestricted") or {})
                       .get("candidates_considered") or [])
    degenerate = 0 < n_candidates <= 3

    for method, suffix in RCA_SUFFIX.items():
        cell = overall.get(method) or {}
        _emit(values, f"rqTwoTopOne{suffix}", fmt_ci(cell.get("top1")))
        top3 = fmt_ci(cell.get("top3"))
        if top3 and degenerate:
            top3 = f"{top3}\\textsuperscript{{$\\dagger$}}"
        _emit(values, f"rqTwoTopThree{suffix}", top3)

        # Worst fault class for this method, with the value, so the column is a
        # measurement and not a label.
        per_class = {
            fc: ((by_class[fc] or {}).get(method) or {}).get("top1", {}).get("mean")
            for fc in by_class
        }
        per_class = {k: v for k, v in per_class.items() if v is not None}
        # Every class at the minimum is named: picking one of a tie silently
        # turns "worst on two classes" into "worst on this one".
        if per_class:
            low = min(per_class.values())
            tied = sorted(k for k, v in per_class.items() if abs(v - low) < 1e-9)
            _emit(values, f"rqTwoWorst{suffix}",
                  f"{' and '.join(tied)} ({low:.2f})")

    if degenerate:
        _emit(values, "rqTwoTopThreeCaveat",
              f"$\\dagger$~Top-3 is not informative here: only {n_candidates} "
              f"services are under test, so any method that ranks all of them "
              f"scores 1.00 by construction. Top-1 is the discriminating column")

    parts = []
    for fc in sorted(by_class):
        rendered = fmt_ci(((by_class[fc] or {}).get("platform_pearson") or {}).get("top1"))
        if rendered:
            parts.append(f"{rendered} for {_pretty_class(fc)}")
    if parts:
        _emit(values, "rqTwoTopOneByClassPearson", _join(parts))

    # What the ranker returned instead of the injected service, counted. A
    # failure case stated as "the ranker sometimes fails" is not a finding.
    wrong: dict[str, int] = {}
    for case in scored.get("failure_cases") or []:
        truth = case.get("ground_truth")
        ranking = case.get("platform_ranking") or []
        if not ranking:
            wrong["no ranking produced"] = wrong.get("no ranking produced", 0) + 1
            continue
        if ranking[0] != truth:
            wrong[ranking[0]] = wrong.get(ranking[0], 0) + 1
    if wrong:
        parts = [f"{svc} in {n} trial{'s' if n != 1 else ''}"
                 for svc, n in sorted(wrong.items(), key=lambda kv: -kv[1])]
        _emit(values, "rqTwoFailureCases", _join(parts))
    elif scored.get("trials_scored"):
        _emit(values, "rqTwoFailureCases",
              "absent: the ranking placed the injected service first in every "
              "scored trial")

    # What the deployed system returns when it is not restricted to the services
    # under test. The RQ2 table compares methods on equal terms; this is the
    # other half of the truth, and omitting it would report a like-for-like
    # comparison as though it described the running system.
    un = scored.get("rq2_platform_unrestricted") or {}
    if un and (un.get("top1") or {}).get("mean") is not None:
        n = len(un.get("candidates_considered") or [])
        parts = [f"top-1 {fmt_ci(un['top1'])} and top-3 {fmt_ci(un['top3'])} "
                 f"when ranking over all {n} monitored services rather than the "
                 f"{len(scored.get('services_under_test') or []) or 'three'} "
                 f"under test"]
        if un.get("displaced_by"):
            named = _join(f"{_tex_escape(k)} in {v} trial{'s' if v != 1 else ''}"
                          for k, v in list(un["displaced_by"].items())[:3])
            parts.append(f"the service ranked first instead was {named}")
        _emit(values, "rqTwoUnrestricted", "; ".join(parts))

    # The reachability restriction on the causal cascade class. Emitted only when
    # score.py has actually run the restricted ranker.
    cascade = scored.get("rq2_cascade_reachability")
    if cascade and cascade.get("n_trials"):
        base = cascade.get("top1_unrestricted")
        restricted = cascade.get("top1_restricted")
        n = cascade["n_trials"]
        if base is not None and restricted is not None:
            verdict = ("resolves the tie" if restricted > base else
                       "leaves it unresolved" if restricted == base else
                       "makes it worse")
            _emit(values, "rqTwoCascadeReachability",
                  f"top-1 moving from {base:.2f} to {restricted:.2f} over the "
                  f"{n} causal cascade trial{'s' if n != 1 else ''} in which the "
                  f"restriction applied, which {verdict}")
        elif cascade.get("not_applied_reason"):
            # The restriction not running is an observation about this cluster,
            # not a missing measurement, and it is reported as one. Reporting a
            # verdict here instead would describe a method that never ran; going
            # on saying nothing would leave the reader unable to tell the two
            # apart. The trials happened -- what they show is that the input the
            # restriction needs was not there.
            _emit(values, "rqTwoCascadeReachability",
                  f"not evaluable on this testbed: over {n} causal cascade "
                  f"trial{'s' if n != 1 else ''}, "
                  f"{_tex_escape(cascade['not_applied_reason'])}")


# ── RQ3 ──────────────────────────────────────────────────────────────────────

def _rq3(scored: dict[str, Any], values: dict[str, str]) -> None:
    rq3 = scored.get("rq3_trace_overhead") or {}
    points = rq3.get("points") or []
    if not points:
        return
    # merge_rq3.py writes slo_ms at the top level of the scored file, not inside
    # rq3_trace_overhead. Reading only the nested key silently skipped the whole
    # SLO block, so `rqThreeHighestRateWithinSLO` was reported as "not produced
    # by this run" when the data to compute it was sitting right there.
    slo = rq3.get("slo_ms") or scored.get("slo_ms")

    by_rate = {round(float(p["rate"]), 4): p for p in points}

    # Repeats per rate, from the data. The caption said "five repeats per rate"
    # as a typed literal; a recovered or shortened sweep has fewer, and a caption
    # that keeps claiming five over a table built from one is the same drift the
    # \meas mechanism exists to prevent.
    counts = sorted({(p.get("p95_ms") or {}).get("n") or 0 for p in points})
    counts = [c for c in counts if c]
    if counts:
        _emit(values, "rqThreeRepeats",
              f"{counts[0]}" if len(counts) == 1
              else f"{counts[0]}--{counts[-1]}, unevenly")

    # How the sweep was obtained. Emitted whenever there is a sweep at all, not
    # only when it went wrong: the macro was previously conditional on recovery,
    # so a sweep that completed cleanly left the caption showing a red [TBD]
    # forever, with no run able to clear it. A provenance note whose absence
    # means "fine" and whose absence also means "not measured" distinguishes
    # nothing. The two cases now read differently and both are stated.
    rec = rq3.get("reconstructed") or {}
    sweep = rq3.get("sweep") or {}
    if rec and not rec.get("complete"):
        _emit(values, "rqThreeProvenance",
              f"Recovered from an interrupted sweep: "
              f"{rec.get('observations_recovered')} of "
              f"{rec.get('observations_planned')} planned observations, without "
              f"the per-run load-generator summaries, and with processor use "
              f"rounded by the log format")
    elif sweep.get("observations_recorded"):
        recorded = sweep["observations_recorded"]
        planned = sweep.get("observations_planned") or recorded
        head = (f"Sweep completed as planned: {recorded} of {planned} observations "
                f"across {sweep.get('rates', len(points))} sampling rates, each a "
                f"separate load-generator run")
        if rq3.get("schedule_randomised"):
            head += (", visited in randomised order so that warm-up and thermal "
                     "drift do not align with sampling rate")
        failed, retried = sweep.get("failed_runs") or 0, sweep.get("k6_retries") or 0
        if failed or retried:
            # A retry is a property of the harness's load path, not of the
            # platform under test, which is the whole reason the count is kept
            # per observation rather than folded into the failure count.
            tail = (f"{failed} run{'s' if failed != 1 else ''} produced no result, "
                    f"and {retried} further load-generator attempt"
                    f"{'s were' if retried != 1 else ' was'} discarded and repeated "
                    f"before one succeeded")
        else:
            tail = "no run failed and none had to be repeated"
        _emit(values, "rqThreeProvenance", f"{head}; {tail}")
    for rate, suffix in RATE_SUFFIX.items():
        p = by_rate.get(round(rate, 4))
        if not p:
            continue
        _emit(values, f"rqThreeTail{suffix}", fmt_ci(p.get("p95_ms"), digits=0))
        _emit(values, f"rqThreeThroughput{suffix}",
              fmt_ci(p.get("throughput_rps"), digits=1))
        _emit(values, f"rqThreeCpu{suffix}",
              fmt_ci(p.get("cpu_cores"), digits=2, unit=" cores"))

    zero, full = by_rate.get(0.0), by_rate.get(1.0)

    def mean_of(point: dict[str, Any] | None, key: str) -> float | None:
        return ((point or {}).get(key) or {}).get("mean")

    p95_zero, p95_full = mean_of(zero, "p95_ms"), mean_of(full, "p95_ms")
    if p95_zero is not None and p95_full is not None and p95_zero > 0:
        delta = p95_full - p95_zero
        _emit(values, "rqThreeTailInflation",
              f"{delta:+.0f}\\,ms ({delta / p95_zero * 100:+.0f} per cent)")

    tp_zero, tp_full = mean_of(zero, "throughput_rps"), mean_of(full, "throughput_rps")
    if tp_zero is not None and tp_full is not None and tp_zero > 0:
        delta = tp_full - tp_zero
        _emit(values, "rqThreeThroughputReduction",
              f"{delta:+.1f}\\,req/s ({delta / tp_zero * 100:+.0f} per cent)")

    # The highest rate whose interval stays under the objective. The upper bound
    # is used, not the mean: a rate whose mean clears the objective but whose
    # interval does not has not been shown to meet it.
    if slo:
        within = []
        for rate, p in sorted(by_rate.items()):
            ci = p.get("p95_ms") or {}
            bound = ci.get("hi") if ci.get("hi") is not None else ci.get("mean")
            if bound is not None and bound <= slo:
                within.append(rate)
        # "The highest rate that met the objective" only means something if the
        # rates that met it form a prefix -- that is, if the objective fails
        # monotonically as sampling rises. When a lower rate fails while a higher
        # one passes, the maximum is the largest number in a scattered set, not a
        # threshold, and quoting it as one would invent a clean operating point
        # the measurement does not show.
        ordered = sorted(by_rate)
        prefix = []
        for rate in ordered:
            if rate in within:
                prefix.append(rate)
            else:
                break
        monotone = set(prefix) == set(within)

        if not within:
            _emit(values, "rqThreeHighestRateWithinSLO",
                  "no rate in the sweep, including zero per cent")
        elif monotone:
            _emit(values, "rqThreeHighestRateWithinSLO",
                  f"{max(within) * 100:.0f} per cent")
        else:
            failed = [r for r in ordered if r not in within]
            _emit(values, "rqThreeHighestRateWithinSLO",
                  f"not determined by this sweep --- the objective is met at "
                  f"{_join(f'{r * 100:.0f}' for r in within)} per cent but missed "
                  f"at {_join(f'{r * 100:.0f}' for r in failed)} per cent, so the "
                  f"rates meeting it do not form a threshold")

    _emit(values, "rqThreeShape", _linearity(by_rate))


def _linearity(by_rate: dict[float, dict[str, Any]]) -> str | None:
    """Least-squares fit of p95 on sampling rate, reported with its residual.

    The paper says a straight line through five points is the result a reader
    should be most sceptical of. Emitting the coefficient of determination and
    the largest residual is how that scepticism gets something to act on; the
    retired gen_fig5.py drew this line by construction and reported no fit.
    """
    pairs = [(r, ((p.get("p95_ms") or {}).get("mean"))) for r, p in by_rate.items()]
    pairs = [(r, v) for r, v in pairs if v is not None]
    if len(pairs) < 3:
        return None
    import numpy as np

    x = np.asarray([r for r, _ in pairs], dtype=float)
    y = np.asarray([v for _, v in pairs], dtype=float)
    slope, intercept = np.polyfit(x, y, 1)
    pred = slope * x + intercept
    ss_res = float(((y - pred) ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum())
    if ss_tot == 0:
        return "flat: tail latency does not vary with sampling rate over this range"
    r2 = 1 - ss_res / ss_tot
    worst = float(np.max(np.abs(y - pred)))
    verdict = "consistent with linear" if r2 >= 0.95 else "not well described by a line"
    return (f"{verdict} over the five rates "
            f"($R^2 = {r2:.3f}$, largest residual {worst:.0f}\\,ms, "
            f"slope {slope:.0f}\\,ms per unit rate)")


# ── campaign-level quantities ────────────────────────────────────────────────

def _campaign(scored: dict[str, Any], values: dict[str, str]) -> None:
    # Trials replaced by a composed run's re-collection were not excluded at the
    # precondition stage; they are reported through `composed_with` instead.
    excluded = [e for e in scored.get("trials_excluded") or []
                if not e["reason"].startswith("replaced by ")]
    if scored.get("trials_scored") is not None:
        reasons: dict[str, int] = {}
        for item in excluded:
            reasons[item["reason"]] = reasons.get(item["reason"], 0) + 1
        if reasons:
            detail = _join(f"{n} for {_tex_escape(reason)}"
                           for reason, n in sorted(reasons.items(), key=lambda kv: -kv[1]))
            _emit(values, "preconditionExcluded", f"{len(excluded)} ({detail})")
        else:
            _emit(values, "preconditionExcluded", "no")

    # Table captions state the campaign's shape. If they are typed, they keep
    # saying "four fault classes at 20 trials each" over a table built from two
    # trials of one class -- which is how a smoke run comes to be presented as a
    # campaign. Driven from the scored file, the caption cannot outrun the data.
    classes = scored.get("fault_classes") or []
    if classes:
        _emit(values, "faultClassCount", _number_word(len(classes)))
        _emit(values, "faultClassList", _join(_pretty_class(c) for c in sorted(classes)))
        n = scored.get("trials_scored")
        if n:
            per = n / len(classes)
            _emit(values, "trialsPerClass",
                  f"{per:.0f}" if abs(per - round(per)) < 1e-9 else f"{per:.1f}")

    _emit(values, "trialsScored", str(scored["trials_scored"])
          if scored.get("trials_scored") is not None else None)
    _emit(values, "trialsTotal", str(scored["trials_total"])
          if scored.get("trials_total") is not None else None)
    _emit(values, "failureCases", str(len(scored.get("failure_cases") or []))
          if scored.get("failure_cases") is not None else None)
    _emit(values, "detectionLatency", fmt_ci(scored.get("detection_latency_s"), digits=1))

    # Ingest rates and achieved load, aggregated by score.py from the per-trial
    # baseline windows.
    ingest = scored.get("pipeline_rates") or {}
    _emit(values, "promSampleRate", fmt_ci(ingest.get("prometheus_samples_per_scrape"), digits=0))
    _emit(values, "lokiIngestRate", fmt_ci(ingest.get("loki_entries_per_minute"), digits=0))
    _emit(values, "tempoSpanRate", fmt_ci(ingest.get("tempo_spans_per_second"), digits=1))
    _emit(values, "achievedRequestRate", fmt_ci(ingest.get("requests_per_second"), digits=1))

    # Narration, remediation and residency.
    narration = scored.get("narration") or {}
    _emit(values, "narrationLatency", fmt_ci(narration.get("latency_s"), digits=1))
    before = narration.get("schema_conformance_before")
    after = narration.get("schema_conformance_after")
    _emit(values, "schemaConformanceBefore", _conformance(before))
    _emit(values, "schemaConformanceAfter", _conformance(after))
    n_scored = narration.get("n_outputs")
    _emit(values, "schemaConformanceN", str(n_scored) if n_scored else None)

    _emit(values, "detectionToActionLatency",
          fmt_ci(scored.get("detection_to_action_s"), digits=1))

    egress = scored.get("egress") or {}
    _emit(values, "egressMethod", _tex_escape(egress["method"])
          if egress.get("method") else None)
    _emit(values, "egressWindow", _tex_escape(egress["window"])
          if egress.get("window") else None)

    # The destinations themselves, named. A count alone ("two external
    # destinations") invites the reader to assume they were telemetry; the
    # addresses and ports are what let them judge. Emitted only when the check
    # actually ran, so a paper without an egress run says nothing here rather
    # than implying a clean result.
    if egress.get("samples_taken"):
        dests = egress.get("external_destinations") or {}
        if dests:
            named = _join(f"\\texttt{{{_tex_escape(d)}}} in {n} sample"
                          f"{'s' if n != 1 else ''}"
                          for d, n in list(dests.items())[:4])
            _emit(values, "egressDestinations", named)
        else:
            _emit(values, "egressDestinations",
                  "none --- no address outside the cluster's own ranges was "
                  "contacted during the window")


def _conformance(block: dict[str, Any] | None) -> str | None:
    """`94 per cent (47 of 50)` -- the fraction is reported alongside the rate.

    A conformance rate without its denominator cannot be checked, and this
    denominator is small enough that the difference matters.
    """
    if not block or block.get("conforming") is None or not block.get("total"):
        return None
    frac = block["conforming"] / block["total"]
    return (f"{frac * 100:.0f} per cent "
            f"({block['conforming']} of {block['total']})")


# ── entry point ──────────────────────────────────────────────────────────────

def all_macros() -> set[str]:
    """Every name this module is capable of emitting, given a complete campaign.

    Not the same as what any particular run produces -- that is `build`. This is
    the vocabulary, and it is what a manuscript's \\meas names are checked
    against: a name the paper asks for that is not in here can never be filled,
    and would sit red on the page forever with nothing to indicate why.
    """
    names = {
        "trialsScored", "trialsTotal", "failureCases", "detectionLatency",
        "preconditionExcluded", "promSampleRate", "lokiIngestRate",
        "tempoSpanRate", "achievedRequestRate", "narrationLatency",
        "schemaConformanceBefore", "schemaConformanceAfter", "schemaConformanceN",
        "detectionToActionLatency", "egressMethod", "egressWindow",
        "egressDestinations",
        "faultClassCount", "faultClassList", "trialsPerClass",
        "rqOneFOneGainPP", "rqOneWeakestClasses", "rqOneIntervalOverlap",
        "rqTwoTopOneByClassPearson", "rqTwoFailureCases",
        "rqTwoCascadeReachability", "rqTwoTopThreeCaveat",
        "rqTwoUnrestricted", "rqThreeTailInflation",
        "rqThreeThroughputReduction", "rqThreeHighestRateWithinSLO",
        "rqThreeShape", "rqThreeRepeats", "rqThreeProvenance",
    }
    for suffix in MODALITY_SUFFIX.values():
        names |= {f"rqOnePrecision{suffix}", f"rqOneRecall{suffix}",
                  f"rqOneFOne{suffix}", f"rqOneLatency{suffix}",
                  f"rqOneFOneByClass{suffix}"}
    for suffix in RCA_SUFFIX.values():
        names |= {f"rqTwoTopOne{suffix}", f"rqTwoTopThree{suffix}",
                  f"rqTwoWorst{suffix}"}
    for suffix in RATE_SUFFIX.values():
        names |= {f"rqThreeTail{suffix}", f"rqThreeThroughput{suffix}",
                  f"rqThreeCpu{suffix}"}
    return names


def build(scored: dict[str, Any]) -> dict[str, str]:
    """Macro name -> rendered LaTeX, for every quantity the run supports."""
    values: dict[str, str] = {}
    _campaign(scored, values)
    _rq1(scored, values)
    _rq2(scored, values)
    _rq3(scored, values)
    return values


def render(scored: dict[str, Any], expected: Iterable[str] | None = None) -> str:
    """The complete values file, including a header recording what is absent."""
    values = build(scored)
    prov = scored.get("source_run_provenance") or {}
    # commit and dirty live under the "git" key, as provenance.stamp() writes
    # them and as merge_rq3.py reads them. Reading them off the top level -- as
    # this did until 2026-09-09 -- makes prov.get("commit") always None, so the
    # header recorded "commit: unknown" for every run ever written, and the
    # "(DIRTY WORKING TREE)" marker could never fire because prov.get("dirty")
    # was also always None. The one line in the values file whose job is to say
    # which build produced these numbers was the line that never said it.
    git = prov.get("git") or {}

    lines = [
        "% Written by eval/runner/paper_values.py. Do not edit.",
        "%",
        "% Every number in sn-article.tex resolves through this file. A macro that",
        "% is absent here renders in the manuscript as a red [TBD: ...] marker and",
        "% is counted by check_placeholders.py, which is the intended behaviour for",
        "% a quantity no run has produced.",
        "%",
        f"% run          : {scored.get('run_id', 'unknown')}",
        f"% commit       : {git.get('commit', 'unknown')}"
        f"{'  (DIRTY WORKING TREE)' if git.get('dirty') else ''}",
        f"% trials scored: {scored.get('trials_scored', 'unknown')}"
        f" of {scored.get('trials_total', 'unknown')}",
        f"% macros       : {len(values)}",
    ]

    if expected is not None:
        missing = sorted(set(expected) - set(values))
        lines.append(f"% not produced : {len(missing)}")
        for name in missing:
            lines.append(f"%   \\{name}")

    lines.append("")
    # \newcommand, deliberately, not \providecommand. If one of these names ever
    # collides with a command the class already defines, \meas would silently
    # print that command's expansion instead of the measurement. \newcommand
    # turns that into a build error, which is the only version of it anyone
    # would notice.
    for name in sorted(values):
        lines.append(f"\\newcommand{{\\{name}}}{{{values[name]}}}")
    lines.append("")
    return "\n".join(lines)
