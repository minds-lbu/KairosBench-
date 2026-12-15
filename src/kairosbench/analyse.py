"""Turning runs into matrix cells: `kb analyse <campaign>`.

One cell of the detection matrix is a claim about an indicator family under one
fault: did any member of the family breach its objective during injection, and
if so how long after injection began. This module computes that claim from the
samples and refuses to state it in three situations where it would be unsound:

* **no data** -- the series was absent for the whole injection window. Not a
  non-detection. Run 001 made exactly this mistake and reported a metric that
  was never collected as evidence that latency did not move.
* **baseline contamination** -- the family was already breaching before the
  fault was applied, so a breach during injection is not attributable to it.
* **unverified injection** -- the run does not evidence that the fault was
  applied at all, and is excluded.

For every cell that reports a non-detection, the magnitude of the change in the
underlying signal is reported in baseline standard deviations. That is the
distinction the paper's H2 rests on: a signal that did not move at all supports
the structural reading, whereas a signal that moved appreciably but stayed
inside its objective would mean the objective was merely set too loosely.
"""

from __future__ import annotations

import csv
import json
import math
import statistics
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _f(value: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("nan")


def _defined(values: list[float]) -> list[float]:
    """Finite values only. A NaN is an absent measurement and an infinity is a
    broken one; neither is evidence about the system."""
    return [v for v in values if math.isfinite(v)]


def breaches(value: float, objective: dict) -> bool:
    op, threshold = objective["operator"], float(objective["threshold"])
    if not math.isfinite(value):
        return False
    if op == "<":
        return not (value < threshold)
    if op == "<=":
        return not (value <= threshold)
    if op == ">=":
        return not (value >= threshold)
    if op == ">":
        return not (value > threshold)
    if op == "==":
        return value != threshold
    raise ValueError(f"unknown operator {op!r}")


def rolling_ratio(rows: list[dict], numerator: str, denominator: str,
                  window_s: float) -> list[float]:
    """Ratio of two cumulative counters over a trailing window.

    A per-tick ratio between an obligation opened now and one discharged thirty
    seconds from now is noise, and a 0/0 tick is not a completeness failure.
    The window must exceed the obligation window for the ratio to mean
    anything, and it is left undefined until the trailing window is full.
    """
    out: list[float] = []
    for i, row in enumerate(rows):
        t = _f(row["t"])
        j = None
        for k in range(i, -1, -1):
            if t - _f(rows[k]["t"]) >= window_s:
                j = k
                break
        if j is None:
            out.append(float("nan"))
            continue
        d_num = _f(row[numerator]) - _f(rows[j][numerator])
        d_den = _f(row[denominator]) - _f(rows[j][denominator])
        out.append(d_num / d_den if d_den > 0 else float("nan"))
    return out


def series(rows: list[dict], family: str, spec: dict) -> list[float]:
    """The column a family is evaluated on, per sample."""
    source = spec["source"]
    if source == "completeness_ratio":
        return rolling_ratio(rows, "aml_obligations_discharged_total",
                             "aml_obligations_opened_total",
                             float(spec.get("window_s", 60)))
    if source == "obligations_overdue":
        return [_f(r.get("aml_obligations_overdue", "nan")) for r in rows]
    return [_f(r.get(source, "nan")) for r in rows]


def evaluate_run(run_dir: Path, families: dict) -> dict:
    record = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    with (run_dir / "samples.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    inject_t = float(record["injection"].get("injection_start_t", float("nan")))
    out = {
        "run_id": record["run_id"],
        "fault": record["fault_id"],
        "variant": record.get("variant", ""),
        "target": record["target"],
        "repetition": record["repetition"],
        "valid": record.get("valid", True),
        "invalid_reason": record.get("invalid_reason", ""),
        "injection_verified": record["injection"].get("verified", False),
        "families": {},
    }

    idx_base = [i for i, r in enumerate(rows) if r["phase"] == "baseline"]
    idx_inj = [i for i, r in enumerate(rows) if r["phase"] == "injection"]
    idx_rec = [i for i, r in enumerate(rows) if r["phase"] == "recovery"]
    out["diagnostics"] = diagnostics(rows, idx_base, idx_inj)

    for name, spec in families.items():
        values = series(rows, name, spec)
        base = _defined([values[i] for i in idx_base])
        inj = _defined([values[i] for i in idx_inj])

        # An indicator carried for context rather than for alerting --
        # throughput in the interactive profile -- has no objective and
        # therefore cannot breach. Recording that as "did not detect"
        # would credit it with a judgement it never makes.
        objective = spec.get("objective")
        first_breach_t = None
        baseline_breached = False
        if objective is not None:
            for i in idx_inj:
                if breaches(values[i], objective):
                    first_breach_t = float(rows[i]["t"])
                    break
            baseline_breached = any(breaches(values[i], objective)
                                    for i in idx_base)

        sd = statistics.stdev(base) if len(base) > 1 else float("nan")
        mean_b = statistics.fmean(base) if base else float("nan")
        mean_i = statistics.fmean(inj) if inj else float("nan")
        delta = mean_i - mean_b
        out["families"][name] = {
            "no_data": not inj,
            "no_objective": objective is None,
            "breached": first_breach_t is not None,
            "ttd_s": (round(first_breach_t - inject_t, 1)
                      if first_breach_t is not None and inject_t == inject_t else None),
            "baseline_breached": baseline_breached,
            "baseline_mean": round(mean_b, 4) if base else None,
            "baseline_sd": round(sd, 4) if sd == sd else None,
            "baseline_n": len(base),
            "injection_mean": round(mean_i, 4) if inj else None,
            "injection_sd": (round(statistics.stdev(inj), 4)
                             if len(inj) > 1 else None),
            "injection_n": len(inj),
            "delta": round(delta, 4) if delta == delta else None,
            "delta_baseline_sd": (round(delta / sd, 3)
                                  if sd == sd and sd > 0 and delta == delta else None),
            "context_specific": bool(spec.get("context_specific")),
            # What the family did once the fault was removed. Never a
            # detection -- by then there is nothing to detect -- but the
            # difference between "never moved" and "moved as soon as the
            # backlog drained" is the difference between an indicator that
            # cannot see a fault and one that sees it too late to matter.
            "recovery_breached": (
                objective is not None
                and any(breaches(values[i], objective) for i in idx_rec)),
            "recovery_max": (round(max(_defined([values[i] for i in idx_rec])), 4)
                             if _defined([values[i] for i in idx_rec]) else None),
            # Samples that are neither a number nor absent-by-design. A
            # percentile that comes back infinite means the estimator was fed
            # inconsistent inputs, and the run has to be re-run rather than
            # interpreted. Counted here so it cannot pass unnoticed into a cell.
            "nonfinite_samples": sum(
                1 for i in idx_base + idx_inj
                if not math.isfinite(values[i]) and not math.isnan(values[i])),
        }
    return out


def diagnostics(rows: list[dict], idx_base: list[int], idx_inj: list[int]) -> dict:
    """What the load generator saw, independently of any indicator.

    A family can report nothing for two very different reasons: the fault did
    not disturb the system, or it disturbed it so completely that no request
    finished and therefore no server-side metric was produced. The client's own
    view separates the two, and a server-side profile cannot.

    Which application columns exist depends on what the application publishes,
    so every one of them is optional. The client-side view is not: it is
    produced by the harness and is the one reading that is always available.
    """
    # (reported name, column, how to reduce it) for columns that may be absent.
    SPANS = [
        ("requests_completed", "requests"),
        ("obligations_opened", "aml_obligations_opened_total"),
        ("obligations_discharged", "aml_obligations_discharged_total"),
        ("deadline_missed", "aml_obligations_deadline_missed_total"),
    ]
    PEAKS = [("peak_overdue", "aml_obligations_overdue")]
    MEANS = [("throughput_rps", "throughput"), ("p99_s", "tail-latency")]

    def present(col: str) -> bool:
        return bool(rows) and col in rows[0]

    def span(idx: list[int], col: str) -> float:
        vals = _defined([_f(rows[i][col]) for i in idx])
        return (vals[-1] - vals[0]) if len(vals) > 1 else float("nan")

    def peak(idx: list[int], col: str) -> float:
        vals = _defined([_f(rows[i][col]) for i in idx])
        return max(vals) if vals else float("nan")

    def mean(idx: list[int], col: str) -> float:
        vals = _defined([_f(rows[i][col]) for i in idx])
        return statistics.fmean(vals) if vals else float("nan")

    def client(idx: list[int]) -> float:
        ok = sum(_f(rows[i]["client_ok"]) for i in idx)
        bad = sum(_f(rows[i]["client_failed"]) for i in idx)
        return bad / (ok + bad) if (ok + bad) > 0 else float("nan")

    out: dict[str, dict] = {}
    for label, idx in (("baseline", idx_base), ("injection", idx_inj)):
        row: dict[str, float] = {"client_failure_ratio": round(client(idx), 4)}
        for name, col in SPANS:
            if present(col):
                row[name] = span(idx, col)
        for name, col in PEAKS:
            if present(col):
                row[name] = peak(idx, col)
        for name, col in MEANS:
            if present(col):
                row[name] = round(mean(idx, col), 4)
        out[label] = row
    return out


def aggregate(evaluations: list[dict], families: dict) -> dict:
    """Collapse repetitions of one configuration into one row of the matrix."""
    cells: dict[str, dict] = {}
    for ev in evaluations:
        key = ev["fault"] + ("/" + ev["variant"] if ev["variant"] else "")
        cell = cells.setdefault(key, {
            "fault": ev["fault"], "variant": ev["variant"],
            "target": ev["target"], "runs": [], "excluded": [],
        })
        if not ev["valid"] or not ev["injection_verified"]:
            cell["excluded"].append({"run_id": ev["run_id"],
                                     "reason": ev["invalid_reason"] or
                                     "injection not verified"})
            continue
        cell["runs"].append(ev)

    for key, cell in cells.items():
        n = len(cell["runs"])
        cell["repetitions"] = n
        cell["diagnostics"] = {
            phase: {
                key: _median_of([r["diagnostics"][phase].get(key)
                                 for r in cell["runs"]])
                for key in sorted({k for r in cell["runs"]
                                   for k in r["diagnostics"][phase]})
            }
            for phase in ("baseline", "injection")
        } if cell["runs"] else {}
        cell["families"] = {}
        for name in families:
            per = [r["families"][name] for r in cell["runs"]]
            detecting = [p for p in per if p["breached"] and not p["baseline_breached"]]
            contaminated = [p for p in per if p["baseline_breached"]]
            no_data = [p for p in per if p["no_data"]]
            ttds = [p["ttd_s"] for p in detecting if p["ttd_s"] is not None]
            effects = [p["delta_baseline_sd"] for p in per
                       if p["delta_baseline_sd"] is not None]

            if n == 0:
                status = "no runs"
            elif all(p.get("no_objective") for p in per):
                status = "no objective"
            elif len(no_data) == n:
                status = "no data"
            elif len(detecting) == n:
                status = "detected"
            elif detecting:
                status = f"partial {len(detecting)}/{n}"
            else:
                status = "not detected"

            late = [p for p in per
                    if p.get("recovery_breached") and not p["breached"]]
            cell["families"][name] = {
                "status": status,
                "breached_only_in_recovery": len(late),
                "detected_in": len(detecting),
                "of": n,
                "ttd_median_s": round(statistics.median(ttds), 1) if ttds else None,
                "ttd_all_s": ttds,
                "baseline_contaminated_in": len(contaminated),
                "effect_median_baseline_sd": (round(statistics.median(effects), 3)
                                              if effects else None),
                "baseline_mean_median": _median_of([p["baseline_mean"] for p in per]),
                "injection_mean_median": _median_of([p["injection_mean"] for p in per]),
            }
    return cells


def _median_of(values: list) -> float | None:
    vals = [v for v in values if v is not None and v == v]
    return round(statistics.median(vals), 4) if vals else None


def _cell_text(fam: dict) -> str:
    status = fam["status"]
    if status == "detected":
        ttd = fam["ttd_median_s"]
        return f"yes ({ttd:.0f} s)" if ttd is not None else "yes"
    if status.startswith("partial"):
        ttd = fam["ttd_median_s"]
        return f"{status} ({ttd:.0f} s)" if ttd is not None else status
    if status == "no data":
        return "no data"
    if status == "no objective":
        return "-- (no obj.)"
    return "no"


def _families(mapping: dict) -> dict:
    """The same families the runner evaluated, derived the same way.

    Deriving them twice from two different places is how an analysis quietly
    stops describing the run it is reading.
    """
    from .campaign import _families_from_profile
    from .probe import profile_indicators

    entry = mapping["entry"]
    if entry.get("source", "exposition") != "prometheus":
        return mapping["families"]
    profile = yaml.safe_load(
        (ROOT / "slis" / f"{entry['profile']}.yaml").read_text(encoding="utf-8"))
    indicators, _skipped = profile_indicators(
        profile, entry["entry_service"],
        query_rewrites=entry.get("query_rewrites"))
    return _families_from_profile(indicators, entry["profile"])


def report(campaign_id: str, run_dir: Path | None = None) -> int:
    spec = yaml.safe_load(
        (ROOT / "campaigns" / f"{campaign_id}.yaml").read_text(encoding="utf-8"))
    mapping = yaml.safe_load(
        (ROOT / "faults" / "mappings" / f"{spec['app']}.yaml").read_text(encoding="utf-8"))
    families = _families(mapping)

    base = ROOT / "results" / campaign_id
    if run_dir is None:
        candidates = sorted(p for p in base.iterdir() if p.is_dir())
        if not candidates:
            print(f"no results under {base}")
            return 1
        run_dir = candidates[-1]

    evaluations = [evaluate_run(d, families)
                   for d in sorted(run_dir.iterdir())
                   if (d / "run.json").exists() and ".superseded" not in d.name]
    if not evaluations:
        print(f"no runs in {run_dir}")
        return 1
    cells = aggregate(evaluations, families)

    broken = [(ev["run_id"], name, fam["nonfinite_samples"])
              for ev in evaluations for name, fam in ev["families"].items()
              if fam.get("nonfinite_samples")]
    if broken:
        print("\n!! non-finite samples -- these runs must be re-run, not read:")
        for run_id, name, n in broken:
            print(f"   {run_id:<20}{name:<16}{n} sample(s)")

    width = max(len(k) for k in cells) + 2
    print(f"\n{campaign_id}  ({spec['context']} context, {spec['app']})")
    print(f"{run_dir}\n")
    header = f"{'configuration':<{width}}{'target':<22}"
    for name in families:
        header += f"{name:<20}"
    print(header)
    print("-" * len(header))
    for key, cell in cells.items():
        line = f"{key:<{width}}{cell['target']:<22}"
        for name in families:
            line += f"{_cell_text(cell['families'][name]):<20}"
        print(line)
        if cell["excluded"]:
            for x in cell["excluded"]:
                print(f"    excluded: {x['run_id']} -- {x['reason']}")

    columns = sorted({k for cell in cells.values()
                      for k in cell.get("diagnostics", {}).get("injection", {})})
    if columns:
        print("\nwhat the load generator saw during injection "
              "(medians; a family reporting nothing is read against this):")
        header = f"  {'configuration':<{width}}" + "".join(
            f"{c.replace('_', ' ')[:16]:>18}" for c in columns)
        print(header)
        for key, cell in cells.items():
            d = cell.get("diagnostics", {}).get("injection", {})
            if not d:
                continue
            print(f"  {key:<{width}}" + "".join(
                f"{str(d.get(c, '-')):>18}" for c in columns))

    print("\nnon-detections, change in the underlying signal (baseline SDs):")
    for key, cell in cells.items():
        for name, fam in cell["families"].items():
            if fam["status"] in ("not detected", "no data") or \
                    fam["status"].startswith("partial"):
                eff = fam["effect_median_baseline_sd"]
                b, i = fam["baseline_mean_median"], fam["injection_mean_median"]
                print(f"  {key:<{width}}{name:<16}"
                      f"baseline {b!s:<10} injection {i!s:<10} "
                      f"{'' if eff is None else f'{eff:+.2f} SD'}")

    payload = {"campaign": campaign_id, "app": spec["app"],
               "context": spec["context"], "results_dir": str(run_dir),
               "runs": evaluations, "cells": cells}
    (run_dir / "matrix.json").write_text(json.dumps(payload, indent=2),
                                         encoding="utf-8")
    print(f"\nwritten: {run_dir / 'matrix.json'}")
    return 0
