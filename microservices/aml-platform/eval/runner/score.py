"""Scoring pass over raw trial files.

Reads only what run_experiment.py wrote. Takes no parameter that can move a
result: there is no contamination knob standing in for a modality, no threshold
sweep, and no separately generated data for baselines.

Three properties this file exists to guarantee:

1. **No oracle thresholding.** The detector is fit unsupervised on each trial's
   baseline cycles and then predicts on every cycle. It never sees the labels.
   Reporting the maximum F1 over all thresholds — as the retired gen_fig5.py did
   via `optimal_f1` — measures an upper bound nobody can achieve at run time.

2. **A real modality ablation.** RQ1's three configurations withhold whole
   telemetry pillars from the feature matrix. The detector is identical across
   them. The previous script varied a `contamination` argument that directly set
   the answer, which measured the argument, not the modalities.

3. **Baselines on shared data.** The threshold and trace RCA baselines are
   computed from the same collected telemetry as the platform's own ranking, so
   the comparison is between methods rather than between datasets.

Trials without verified ground truth are excluded and counted, never imputed.

Usage:
    python eval/runner/score.py --run 20260805T101500Z-ab12cd
    python eval/runner/score.py --run latest
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np
from sklearn.ensemble import IsolationForest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import inject  # noqa: E402
import provenance  # noqa: E402

EVAL_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = EVAL_ROOT / "results"

MODALITY_ORDER = ["metrics_only", "metrics_logs", "all_three"]
RCA_METHODS = ["threshold", "trace", "platform_pearson"]


# ── helpers ──────────────────────────────────────────────────────────────────

def resolve_run(run: str) -> Path:
    raw_dir = RESULTS_DIR / "raw"
    if run == "latest":
        # A fault-injection run, specifically. results/raw/ also holds RQ3 sweeps
        # (rq3-*, which have no manifest.json) and the empty directories an
        # aborted run leaves behind; both sorted after a real run by name or
        # date, so plain "newest directory" resolved to one of them and died in
        # read_stamped with a FileNotFoundError that named the wrong problem.
        runs = sorted(p for p in raw_dir.glob("*")
                      if p.is_dir() and (p / "manifest.json").is_file())
        if not runs:
            raise SystemExit(
                f"No scoreable runs under {raw_dir} (a run directory needs a "
                f"manifest.json). Run eval/runner/run_experiment.py first."
            )
        return runs[-1]
    path = raw_dir / run
    if not path.is_dir():
        raise SystemExit(f"No such run: {path}")
    return path


def bootstrap_ci(values: Sequence[float], resamples: int, level: float,
                 rng: np.random.Generator) -> dict[str, float | None]:
    """Percentile bootstrap over per-trial values."""
    arr = np.asarray([v for v in values if v is not None], dtype=float)
    if arr.size == 0:
        return {"mean": None, "lo": None, "hi": None, "n": 0, "sd": None}
    if arr.size == 1:
        return {"mean": float(arr[0]), "lo": None, "hi": None, "n": 1, "sd": None}

    idx = rng.integers(0, arr.size, size=(resamples, arr.size))
    means = arr[idx].mean(axis=1)
    alpha = (1.0 - level) / 2.0
    return {
        "mean": float(arr.mean()),
        "sd": float(arr.std(ddof=1)),
        "lo": float(np.percentile(means, 100 * alpha)),
        "hi": float(np.percentile(means, 100 * (1 - alpha))),
        "n": int(arr.size),
    }


def prf(tp: int, fp: int, fn: int) -> dict[str, float | None]:
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    if precision and recall and (precision + recall) > 0:
        f1 = 2 * precision * recall / (precision + recall)
    elif precision is not None and recall is not None:
        f1 = 0.0
    else:
        f1 = None
    return {"precision": precision, "recall": recall, "f1": f1,
            "tp": tp, "fp": fp, "fn": fn}


# ── feature assembly ─────────────────────────────────────────────────────────

def build_matrix(cycles: list[dict[str, Any]], families: list[str]
                 ) -> tuple[np.ndarray | None, list[str], str | None]:
    """Assemble the cycle x feature matrix restricted to the given families.

    Returns (matrix, feature_names, reason_if_unusable). A feature is dropped if
    any cycle lacks it; if that empties a requested family, the trial is
    unusable for this modality and says so rather than proceeding on a subset.
    """
    names: list[str] = []
    for fam in families:
        keys = set()
        for c in cycles:
            keys |= set((c["features"].get(fam) or {}).keys())
        usable = sorted(
            k for k in keys
            if all((c["features"].get(fam) or {}).get(k) is not None for c in cycles)
        )
        if not usable:
            return None, [], f"family '{fam}' has no feature present in every cycle"
        names.extend(f"{fam}::{k}" for k in usable)

    if not names:
        return None, [], "no usable features"

    rows = []
    for c in cycles:
        row = []
        for full in names:
            fam, key = full.split("::", 1)
            row.append(float(c["features"][fam][key]))
        rows.append(row)
    return np.asarray(rows, dtype=float), names, None


def score_detection(trial: dict[str, Any], families: list[str], contamination: float,
                    seed: int) -> dict[str, Any] | None:
    """Fit on this trial's baseline cycles, predict on all of them.

    The model never sees a label. Fitting on the fault-free prefix is what the
    deployed detector does; evaluating with a threshold chosen after seeing the
    answers is not.
    """
    # Cycles straddling an edge of the injection window are labelled None by
    # run_experiment.label_cycles: mostly-quiet windows that the detector cannot
    # fairly be scored on either way. They are dropped, not rejected -- if every
    # cycle is None the ground truth was never established and the trial is
    # unusable, which is a different thing and is what the second check catches.
    all_cycles = trial["cycles"]
    cycles = [c for c in all_cycles if c["is_fault"] is not None]
    if not cycles:
        return None
    n_straddling = len(all_cycles) - len(cycles)

    matrix, names, reason = build_matrix(cycles, families)
    if matrix is None:
        return {"usable": False, "reason": reason}

    labels = np.asarray([bool(c["is_fault"]) for c in cycles])
    baseline_mask = ~labels
    # Require a genuine fault-free prefix to fit on, and both classes present.
    if baseline_mask.sum() < 5 or labels.sum() == 0:
        return {"usable": False,
                "reason": f"insufficient class support "
                          f"(baseline={int(baseline_mask.sum())}, fault={int(labels.sum())})"}

    mu = matrix[baseline_mask].mean(axis=0)
    sigma = matrix[baseline_mask].std(axis=0)
    sigma[sigma == 0] = 1.0
    z = (matrix - mu) / sigma

    model = IsolationForest(
        contamination=contamination, random_state=seed, n_estimators=200
    )
    model.fit(z[baseline_mask])
    pred_anomalous = model.predict(z) == -1

    tp = int(np.sum(pred_anomalous & labels))
    fp = int(np.sum(pred_anomalous & ~labels))
    fn = int(np.sum(~pred_anomalous & labels))

    result = prf(tp, fp, fn)
    # Index of the first fault cycle this configuration actually flagged. The
    # live alerting stream is one stream for the whole platform, so it cannot
    # give a per-modality latency: the ablation is offline, over stored features,
    # and the latency has to be measured the same way. A cycle is only decidable
    # once it has closed, so the cycle's end is the earliest honest detection
    # time -- taking its start would credit the detector with seeing the future.
    flagged = np.flatnonzero(pred_anomalous & labels)
    result.update({
        "usable": True,
        "n_cycles": len(cycles),
        "n_fault_cycles": int(labels.sum()),
        "n_features": len(names),
        "features": names,
        "n_cycles_straddling_dropped": n_straddling,
        # Index into the *scored* cycles, which exclude straddling ones.
        "first_detected_cycle": int(flagged[0]) if flagged.size else None,
        "first_detected_cycle_end": (float(cycles[int(flagged[0])]["end"])
                                     if flagged.size else None),
    })
    return result


def modality_latency_s(trial: dict[str, Any], detection: dict[str, Any] | None
                       ) -> float | None:
    """Seconds from observed T0 to the first fault cycle this modality flagged."""
    if not detection or not detection.get("usable"):
        return None
    # Absolute time, not an index: `first_detected_cycle` indexes the scored
    # cycles, which exclude the straddling ones, so it no longer lines up with
    # trial["cycles"]. Using it as an index into the full list silently picked
    # the wrong cycle.
    end = detection.get("first_detected_cycle_end")
    if end is None:
        return None
    inj = trial["injection"]
    if not inject.is_verified(inj.get("ground_truth_source"), inj.get("t0")):
        return None
    from datetime import datetime

    t0 = datetime.fromisoformat(inj["t0"].replace("Z", "+00:00")).timestamp()
    return float(end) - t0


def detection_latency_s(trial: dict[str, Any]) -> float | None:
    """Seconds from observed T0 to the platform's first incident after T0.

    Deliberately *not* bounded by T1. The pipeline's end-to-end lag -- Prometheus
    scrape, collector poll, Kafka, stream windowing, detector batch -- is longer
    than the 180 s fault window, so on the 2026-08-25 smoke run the earliest
    incident arrived 376 s after T0 against a 244 s window and every trial scored
    as undetected. Cutting the search at T1 does not measure "did it detect the
    fault", it measures "did it detect the fault before the fault ended", and
    reports a platform that detects slowly as one that does not detect at all.

    The search is still bounded by the collection window, which closes at the end
    of the recovery phase, so a detection has to arrive within the trial. Report
    this alongside `fault_seconds`: a latency longer than the fault window means
    the alert lands after the incident is over, which is a real limitation and
    belongs in the write-up rather than in the measurement.
    """
    inj = trial["injection"]
    if not inject.is_verified(inj.get("ground_truth_source"), inj.get("t0")):
        return None
    from datetime import datetime

    t0 = datetime.fromisoformat(inj["t0"].replace("Z", "+00:00")).timestamp()
    incidents = trial["raw"]["detections"].get("incidents", [])
    after = [i["_epoch"] for i in incidents
             if i.get("_epoch") is not None and i["_epoch"] >= t0]
    return min(after) - t0 if after else None


def detection_to_action_s(trial: dict[str, Any]) -> float | None:
    """Seconds from observed T0 to the first autonomous remediation action.

    Separate from detection_latency_s on purpose. Detection is an incident being
    raised; this is the remediation engine having acted on one. The paper claims
    an end-to-end interval, and an end-to-end interval that stops at detection
    is not end-to-end.
    """
    inj = trial["injection"]
    if not inject.is_verified(inj.get("ground_truth_source"), inj.get("t0")):
        return None
    rem = (trial.get("raw") or {}).get("remediations") or {}
    if not rem.get("available"):
        return None
    from datetime import datetime

    t0 = datetime.fromisoformat(inj["t0"].replace("Z", "+00:00")).timestamp()
    after = [a["_epoch"] for a in rem.get("actions", [])
             if a.get("_epoch") is not None and a["_epoch"] >= t0]
    return min(after) - t0 if after else None


def aggregate_pipeline_rates(per_trial_raw: list[dict[str, Any]], resamples: int,
                             level: float, rng) -> dict[str, Any]:
    """Bootstrap each ingest rate across trials, keeping absences visible.

    A rate that no trial could retrieve stays absent from the result rather than
    aggregating to zero, so paper_values.py emits no macro and the manuscript
    keeps showing a placeholder.
    """
    names = ["prometheus_samples_per_scrape", "loki_entries_per_minute",
             "tempo_spans_per_second", "requests_per_second"]
    out: dict[str, Any] = {}
    for name in names:
        vals = []
        for raw in per_trial_raw:
            block = ((raw or {}).get("pipeline_rates") or {}).get("rates") or {}
            entry = block.get(name)
            if entry and entry.get("mean") is not None:
                vals.append(float(entry["mean"]))
        if vals:
            out[name] = bootstrap_ci(vals, resamples, level, rng)
            out[name]["trials_contributing"] = len(vals)
    out["trials_without_any_rate"] = sum(
        1 for raw in per_trial_raw
        if not ((raw or {}).get("pipeline_rates") or {}).get("rates")
    )
    return out


def read_narration(run_dir: Path, resamples: int, level: float, rng
                   ) -> dict[str, Any] | None:
    """Fold in narration.json, if narration.py has been run against this run.

    Optional on purpose: narration is measured separately from fault injection
    and either can exist without the other. Absent means the paper's conformance
    sentence keeps its placeholder, which is the correct outcome for a claim
    nothing has measured.
    """
    path = run_dir / "narration.json"
    if not path.exists():
        return None
    payload = provenance.read_stamped(path)
    report = payload.get("conformance") or {}
    before, after = report.get("before_adapter") or {}, report.get("after_adapter") or {}

    latencies = [r["latency_s"] for r in report.get("records") or []
                 if r.get("latency_s") is not None]
    return {
        "source": path.name,
        "latency_s": bootstrap_ci(latencies, resamples, level, rng),
        "schema_conformance_before": {"conforming": before.get("conforming"),
                                      "total": before.get("total")},
        "schema_conformance_after": {"conforming": after.get("conforming"),
                                     "total": after.get("total")},
        "n_outputs": (before.get("total") or 0) + (after.get("total") or 0),
        "request_failures": payload.get("request_failures"),
    }


def read_egress(run_dir: Path) -> dict[str, Any] | None:
    """Fold in egress.json, if egress.py has been run against this run."""
    path = run_dir / "egress.json"
    if not path.exists():
        return None
    payload = provenance.read_stamped(path)
    external = payload.get("external_destinations") or {}
    return {
        "source": path.name,
        "method": payload.get("method"),
        "window": payload.get("window_human"),
        "window_seconds": payload.get("window_seconds"),
        "samples_taken": payload.get("samples_taken"),
        "external_destination_count": len(external),
        "external_destinations": external,
    }


# ── RQ2: root cause ranking, three methods on one dataset ────────────────────

def _service_of(component: str) -> str:
    """RootCauseLocaliser emits '<service>.<metric>'."""
    return component.split(".", 1)[0]


def rank_threshold(trial: dict[str, Any], services: list[str]) -> tuple[list[str], bool]:
    """Baseline: rank by largest metric deviation during fault cycles.

    Deviation is a z-score against the same trial's baseline cycles, so no
    service is advantaged by units or scale.

    Returns (ranking, input_available). The second element separates "this
    method had data and failed to rank" from "this method never had data" —
    the first is a miss and scores zero, the second is excluded. Collapsing
    them is how an accuracy figure climbs to 1.00 without anyone touching a
    number: every trial the method whiffed on quietly leaves the denominator.
    """
    cycles = trial["cycles"]
    fault = [c for c in cycles if c["is_fault"]]
    base = [c for c in cycles if c["is_fault"] is False]
    if not fault or not base:
        return [], False

    scores: dict[str, float] = {}
    for svc in services:
        devs = []
        keys = [k for k in (cycles[0]["features"].get("metric") or {})
                if k.startswith(f"{svc}.")]
        for key in keys:
            b = [c["features"]["metric"].get(key) for c in base]
            f = [c["features"]["metric"].get(key) for c in fault]
            b = [v for v in b if v is not None]
            f = [v for v in f if v is not None]
            if len(b) < 2 or not f:
                continue
            sd = float(np.std(b, ddof=1)) or 1.0
            devs.append(abs(float(np.mean(f)) - float(np.mean(b))) / sd)
        if devs:
            scores[svc] = max(devs)
    # Metric features were present for at least one service, so the method had
    # its input. An empty ranking from here is a failure to rank, not a gap.
    return ([s for s, _ in sorted(scores.items(), key=lambda kv: kv[1], reverse=True)],
            True)


def rank_trace(trial: dict[str, Any], services: list[str]) -> tuple[list[str], bool]:
    """Baseline: rank by trace error ratio over the window."""
    traces = trial["raw"]["traces"]["series"]
    scores: dict[str, float] = {}
    any_input = False
    for svc in services:
        s = traces.get(svc) or {}
        total, errors = s.get("trace_count"), s.get("trace_error_count")
        if total is None or errors is None:
            continue
        any_input = True
        if total == 0:
            continue
        scores[svc] = errors / total
    return ([s for s, _ in sorted(scores.items(), key=lambda kv: kv[1], reverse=True)],
            any_input)


def rank_platform(trial: dict[str, Any],
                  services: list[str] | None = None) -> tuple[list[str], bool]:
    """The platform's own ranking, read from the incidents it emitted.

    `services` restricts the candidates to the services under test. This is not
    a convenience: the threshold and trace baselines only ever rank among the
    services in the config, so comparing them against a platform ranking drawn
    from every service that appears in an incident -- eleven here, including the
    AIOps stack's own components -- is not a comparison between methods. It is a
    comparison between candidate-set sizes, and the method with the larger set
    loses by construction. On the 2026-08-25 smoke run the unrestricted ranking
    returned `remediation-engine, feedback-service, transaction-monitoring` and
    scored 0.00 top-1 while the injected service sat third.

    Both are computed and both are reported: the restricted one in the RQ2 table,
    where the question is which localisation method is better on equal terms, and
    the unrestricted one in the failure discussion, where "the deployed system
    ranks its own components above the service that broke" is the finding.
    Reporting only the restricted one would flatter the platform; reporting only
    the unrestricted one would understate it against baselines that never had to
    consider those candidates.

    Input availability is whether the alerting service was reachable — not
    whether it happened to return incidents. A reachable service that emitted
    nothing during an injected fault is the system missing the fault, and that
    is a scored zero.
    """
    detections = trial["raw"]["detections"]
    available = bool(detections.get("available"))
    weights: dict[str, float] = {}
    for inc in detections.get("incidents", []):
        # The alerting service emits `rootCauseRanking`. The first two names here
        # were guesses and matched nothing, so every trial produced an empty
        # ranking and the platform scored 0.00 top-1 against baselines that
        # scored above it -- a wrong result that looked like a finding. Confirmed
        # against a real incident payload on 2026-08-25.
        entries = (inc.get("rootCauseRanking") or inc.get("rootCauses")
                   or inc.get("rootCause") or [])
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            comp = entry.get("component")
            if not comp:
                continue
            svc = _service_of(comp)
            if services is not None and svc not in services:
                continue
            weights[svc] = max(weights.get(svc, 0.0), float(entry.get("weight", 0.0)))
    return ([s for s, _ in sorted(weights.items(), key=lambda kv: kv[1], reverse=True)],
            available)


def candidate_call_edges(trial: dict[str, Any],
                        candidates: Iterable[str]) -> set[tuple[str, str]] | None:
    """Observed call edges *between* the candidates, or None if there is no graph.

    The distinction the caller needs is three-way, not two: no graph at all, a
    graph in which none of the candidates calls another, and a graph with edges
    the restriction can act on. Only the third lets the cascade question be
    answered; the second looks identical to it downstream unless it is named
    here. On this cluster the observed edges were `user -> service`, which is a
    real graph containing nothing the restriction can use.
    """
    graph = (trial.get("raw") or {}).get("service_graph") or {}
    if not graph.get("available"):
        return None
    cands = set(candidates)
    return {(e["client"], e["server"]) for e in graph.get("edges", [])
            if e.get("client") in cands and e.get("server") in cands
            and e["client"] != e["server"]}


def rank_platform_reachable(trial: dict[str, Any],
                            services: list[str] | None = None
                            ) -> tuple[list[str], bool]:
    """The correlation ranking, restricted by observed call direction.

    In a cascade every service downstream of the origin correlates with it, so
    correlation alone cannot separate them -- the paper's Section 3.2 restriction
    is what is supposed to. Implemented here as: a candidate that calls another
    candidate is demoted, because its symptom is already explained by the callee
    it is waiting on. The deepest callee survives.

    Demoted, not deleted. Dropping a service outright would report a top-3 that
    the method cannot actually justify, and if the call graph is wrong the truth
    would leave the ranking entirely rather than falling a place.

    `services` is passed through to `rank_platform` and must be the same
    restriction the unrestricted arm of the comparison used. It was previously
    omitted, so `rq2_cascade_reachability` compared a ranking over the three
    services under test against one over all eleven monitored services: the
    candidate-set confound `rank_platform`'s docstring exists to warn about,
    reintroduced in the one place where the difference was supposed to be the
    reachability restriction alone.
    """
    ranking, available = rank_platform(trial, services)
    edges = candidate_call_edges(trial, ranking)
    if not available or not ranking or not edges:
        # Three cases collapse here, and all three mean the same thing to the
        # caller: the restriction did not run. `had_input` False keeps them out
        # of the denominator rather than scoring an unrestricted ranking as
        # though it had been restricted.
        return ranking, False

    candidates = set(ranking)
    survivors = [s for s in ranking
                 if not any((s, other) in edges for other in candidates if other != s)]
    demoted = [s for s in ranking if s not in survivors]
    return survivors + demoted, True


def score_rca(trial: dict[str, Any], services: list[str]) -> dict[str, Any]:
    truth = trial["injection"]["target"]
    rankings = {
        "threshold": rank_threshold(trial, services),
        "trace": rank_trace(trial, services),
        # Restricted to the services under test, matching the baselines above.
        # See rank_platform's docstring for why the comparison is meaningless
        # otherwise.
        "platform_pearson": rank_platform(trial, services),
        # What the deployed system actually returns, over every service it
        # monitors. Reported alongside, never instead of.
        "platform_unrestricted": rank_platform(trial),
        # Same candidate restriction as platform_pearson above, so the only
        # difference between the two is the reachability step itself.
        "platform_reachable": rank_platform_reachable(trial, services),
    }
    out: dict[str, Any] = {}
    for method, (ranking, had_input) in rankings.items():
        if not had_input:
            # No input: genuinely unmeasurable, excluded from the denominator.
            top1 = top3 = None
        elif not ranking:
            # Had input, produced no ranking: a miss.
            top1 = top3 = False
        else:
            top1 = ranking[0] == truth
            top3 = truth in ranking[:3]
        out[method] = {
            "ranking": ranking,
            "had_input": had_input,
            "top1": top1,
            "top3": top3,
        }
    out["ground_truth"] = truth
    return out


# ── main scoring pass ────────────────────────────────────────────────────────

# Paths a commit may touch between two runs whose trials are scored together.
# Anything else -- a service, a manifest, a Dockerfile -- means the two runs
# measured different builds of the platform, and pooling them would describe a
# system that never existed (the same rule merge_rq3.py enforces for RQ3).
_HARNESS_ONLY_PREFIXES = ("eval/", "paper_", "docs/")
_HARNESS_ONLY_SUFFIXES = (".md",)


def _check_composable(primary: dict[str, Any], other: dict[str, Any]) -> list[str]:
    """Refuse to pool two runs unless they measured the same platform the same way."""
    import subprocess

    for key in ("services", "analysis", "experiment", "namespaces"):
        if primary["config"].get(key) != other["config"].get(key):
            raise SystemExit(f"Cannot include run {other['run_id']}: config '{key}' "
                             f"differs from {primary['run_id']}.")
    a = primary[provenance.STAMP_KEY]["git"]["commit"]
    b = other[provenance.STAMP_KEY]["git"]["commit"]
    if a == b:
        return []
    changed = subprocess.run(["git", "diff", "--name-only", a, b], capture_output=True,
                             text=True, check=True).stdout.split()
    platform = [p for p in changed if not p.startswith(_HARNESS_ONLY_PREFIXES)
                and not p.endswith(_HARNESS_ONLY_SUFFIXES)]
    if platform:
        raise SystemExit(f"Cannot include run {other['run_id']}: commits {a[:7]}..{b[:7]} "
                         f"change platform code: {platform}")
    return changed


def score_run(run_dir: Path, include_run: Path | None = None,
              include_faults: list[str] | None = None) -> dict[str, Any]:
    """Score one run, optionally taking some fault classes from another run.

    `include_run` / `include_faults` exist for one case: a class whose trials in
    the primary run are invalid (on 2026-11-05, every causal-cascade T0 predated
    its trial window) is re-collected in a separate run. Those classes' trials
    are then read from `include_run` and the primary run's are set aside and
    listed as replaced, never silently dropped. Both runs' provenance and the
    commit diff between them are recorded in the output.
    """
    manifest = provenance.read_stamped(run_dir / "manifest.json")
    cfg = manifest["config"]
    services = cfg["services"]
    analysis = cfg["analysis"]
    rng = np.random.default_rng(analysis["random_seed"])
    contamination = 0.05  # matches CONTAMINATION in the AIOps ConfigMap

    trial_files = sorted((run_dir / "trials").glob("*.json"))
    if not trial_files:
        raise SystemExit(f"No trial files in {run_dir / 'trials'}")

    excluded: list[dict[str, str]] = []
    composed: dict[str, Any] | None = None
    if include_run is not None:
        if not include_faults:
            raise SystemExit("--include-run needs at least one --include-fault")
        other = provenance.read_stamped(include_run / "manifest.json")
        changed = _check_composable(manifest, other)
        replaced = [p for p in trial_files
                    if any(p.name.startswith(f"{fc}-t") for fc in include_faults)]
        for p in replaced:
            excluded.append({"file": p.name,
                             "reason": f"replaced by {other['run_id']} trials"})
        added = sorted(p for p in (include_run / "trials").glob("*.json")
                       if any(p.name.startswith(f"{fc}-t") for fc in include_faults))
        if not added:
            raise SystemExit(f"{include_run.name} has no trials of {include_faults}")
        trial_files = [p for p in trial_files if p not in replaced] + added
        composed = {
            "included_run_id": other["run_id"],
            "included_fault_classes": include_faults,
            "included_run_provenance": other[provenance.STAMP_KEY],
            "files_changed_between_commits": changed,
            "replaced_trials": [p.name for p in replaced],
        }
    per_trial: list[dict[str, Any]] = []
    per_trial_raw: list[dict[str, Any]] = []

    for path in trial_files:
        trial = provenance.read_stamped(path)
        gts = trial["injection"].get("ground_truth_source")
        if not inject.is_verified(gts, trial["injection"].get("t0")):
            # Named, not lumped under "unverified": a creationTimestamp T0 means
            # the resource was created and the fault was not observed to land,
            # which points at the selector rather than at the cluster.
            excluded.append({"file": path.name,
                             "reason": f"ground truth not verified ({gts})"})
            continue
        if not trial["collection_health"]["detections_available"]:
            excluded.append({"file": path.name, "reason": "alerting service unreachable"})
            continue
        # The alerting service keeps a fixed-size ring buffer and the harness
        # reads it once, after the window closes. If its oldest surviving record
        # is newer than the start of the window, the incidents from inside the
        # fault were evicted before anyone asked for them -- and what is left
        # describes the settle period. Scoring that as "the platform detected
        # nothing" would report a buffer size as a detection result.
        trunc = ((trial.get("raw") or {}).get("detections") or {}).get("truncation") or {}
        if trunc.get("history_lost"):
            excluded.append({
                "file": path.name,
                "reason": f"incident history truncated: oldest record "
                          f"{trunc.get('oldest_record')} is inside the trial "
                          f"window, so earlier incidents were evicted",
            })
            continue

        record: dict[str, Any] = {
            "file": path.name,
            "fault_class": trial["fault_class"],
            "trial": trial["trial"],
            "detection": {},
            "rca": score_rca(trial, services),
            "latency_s": detection_latency_s(trial),
        }
        for modality in MODALITY_ORDER:
            families = cfg["modalities"][modality]["families"]
            record["detection"][modality] = score_detection(
                trial, families, contamination, analysis["random_seed"]
            )
        record["modality_latency_s"] = {
            m: modality_latency_s(trial, record["detection"][m])
            for m in MODALITY_ORDER
        }
        record["action_latency_s"] = detection_to_action_s(trial)
        # Why the reachability restriction did or did not run on this trial.
        # Recorded per trial because "no call graph" and "a call graph with no
        # edge between the services under test" are different facts about the
        # cluster, and the cascade result has to be able to say which it hit.
        cand_edges = candidate_call_edges(trial, services)
        record["service_graph"] = {
            "available": cand_edges is not None,
            "candidate_edges": (sorted(f"{c}->{srv}" for c, srv in cand_edges)
                                if cand_edges else []),
        }
        # Kept out of `record` because it is bulky and per_trial is written to
        # the scored file; the aggregate is what the paper reports.
        per_trial_raw.append(trial.get("raw") or {})
        per_trial.append(record)

    if not per_trial:
        raise SystemExit(
            "No trial survived exclusion. Nothing can be reported from this run.\n"
            f"Excluded: {json.dumps(excluded, indent=2)}"
        )

    fault_classes = sorted({r["fault_class"] for r in per_trial})
    resamples, level = analysis["bootstrap_resamples"], analysis["confidence_level"]

    # RQ1 — detection F1 by modality, overall and per fault class.
    rq1: dict[str, Any] = {"overall": {}, "by_fault_class": {}}
    for modality in MODALITY_ORDER:
        f1s = [r["detection"][modality]["f1"]
               for r in per_trial
               if r["detection"][modality] and r["detection"][modality].get("usable")]
        unusable = [
            {"file": r["file"], "reason": r["detection"][modality].get("reason")}
            for r in per_trial
            if r["detection"][modality] and not r["detection"][modality].get("usable")
        ]
        rq1["overall"][modality] = bootstrap_ci(f1s, resamples, level, rng)
        rq1["overall"][modality]["unusable_trials"] = unusable
        # Precision and recall get the same bootstrap treatment as F1. The table
        # in the paper has a column for each, and an F1 without them hides which
        # of the two a configuration is failing on -- which is the whole point of
        # the per-class discussion that follows it.
        for key in ("precision", "recall"):
            rq1["overall"][modality][key] = bootstrap_ci(
                [r["detection"][modality][key]
                 for r in per_trial
                 if r["detection"][modality] and r["detection"][modality].get("usable")
                 and r["detection"][modality].get(key) is not None],
                resamples, level, rng)
        lat = [r["modality_latency_s"][modality] for r in per_trial
               if r["modality_latency_s"].get(modality) is not None]
        rq1["overall"][modality]["latency_s"] = bootstrap_ci(
            lat, resamples, level, rng)
        rq1["overall"][modality]["latency_s"]["undetected_trials"] = sum(
            1 for r in per_trial if r["modality_latency_s"].get(modality) is None)
    for fc in fault_classes:
        rq1["by_fault_class"][fc] = {
            m: bootstrap_ci(
                [r["detection"][m]["f1"] for r in per_trial
                 if r["fault_class"] == fc and r["detection"][m]
                 and r["detection"][m].get("usable")],
                resamples, level, rng)
            for m in MODALITY_ORDER
        }

    # RQ2 — RCA accuracy by method, overall and per fault class.
    rq2: dict[str, Any] = {"overall": {}, "by_fault_class": {}}
    for method in RCA_METHODS:
        for k in ("top1", "top3"):
            vals = [1.0 if r["rca"][method][k] else 0.0
                    for r in per_trial if r["rca"][method][k] is not None]
            rq2["overall"].setdefault(method, {})[k] = bootstrap_ci(
                vals, resamples, level, rng)
            # Excluded only where the method had no input at all. Trials where it
            # had input and produced nothing are counted as zeros above.
            rq2["overall"][method][f"{k}_excluded_no_input"] = sum(
                1 for r in per_trial if r["rca"][method][k] is None)
            rq2["overall"][method][f"{k}_scored_as_miss"] = sum(
                1 for r in per_trial if r["rca"][method][k] is False)
    for fc in fault_classes:
        rq2["by_fault_class"][fc] = {
            m: {k: bootstrap_ci(
                    [1.0 if r["rca"][m][k] else 0.0 for r in per_trial
                     if r["fault_class"] == fc and r["rca"][m][k] is not None],
                    resamples, level, rng)
                for k in ("top1", "top3")}
            for m in RCA_METHODS
        }

    latencies = [r["latency_s"] for r in per_trial if r["latency_s"] is not None]
    detection_latency = bootstrap_ci(latencies, resamples, level, rng)
    detection_latency["undetected_trials"] = sum(
        1 for r in per_trial if r["latency_s"] is None)

    # Failure cases: the trials where the platform got it wrong. Reviewer A asked
    # for these specifically, and they are the first thing to disappear from a
    # write-up unless they are computed as a first-class output.
    failures = [
        {"file": r["file"], "fault_class": r["fault_class"],
         "ground_truth": r["rca"]["ground_truth"],
         "platform_ranking": r["rca"]["platform_pearson"]["ranking"],
         "f1_all_three": (r["detection"]["all_three"] or {}).get("f1"),
         "latency_s": r["latency_s"]}
        for r in per_trial
        if r["rca"]["platform_pearson"]["top1"] is not True
        or r["latency_s"] is None
        or ((r["detection"]["all_three"] or {}).get("f1") or 0) < 0.9
    ]

    # The causal cascade sub-analysis. Reported only over the cascade trials,
    # because that is the only class where the restriction is meant to do
    # anything; averaging it over all four would dilute the effect being tested
    # until the answer was "no difference" regardless of the truth.
    cascade_trials = [r for r in per_trial if r["fault_class"] == "causal-cascade"]
    graph_seen = sum(1 for r in cascade_trials if r["service_graph"]["available"])
    edges_seen = sum(1 for r in cascade_trials if r["service_graph"]["candidate_edges"])
    applied = sum(1 for r in cascade_trials
                  if r["rca"]["platform_reachable"]["had_input"])

    def _hit_rate(method: str) -> float | None:
        vals = [1.0 if r["rca"][method]["top1"] else 0.0
                for r in cascade_trials if r["rca"][method]["top1"] is not None]
        return sum(vals) / len(vals) if vals else None

    # Why the restriction did not run, when it did not. A cascade result that
    # says only "no difference" cannot be told apart from one where the
    # restriction never had an edge to act on, and the two support opposite
    # conclusions about the method.
    if not cascade_trials:
        blocked = "no causal cascade trials in this run"
    elif not graph_seen:
        blocked = ("no service call graph was available; enable Tempo's "
                   "metrics-generator service-graph processor")
    elif not edges_seen:
        blocked = ("a call graph was available but contained no edge between the "
                   "services under test, so the restriction had nothing to act on")
    elif not applied:
        blocked = "the platform emitted no ranking to restrict"
    else:
        blocked = None

    cascade = {
        "n_trials": len(cascade_trials),
        "trials_with_call_graph": graph_seen,
        "trials_with_candidate_edges": edges_seen,
        "trials_restriction_applied": applied,
        "not_applied_reason": blocked,
        "top1_unrestricted": _hit_rate("platform_pearson"),
        "top1_restricted": _hit_rate("platform_reachable") if applied else None,
    }

    # The deployed system's own ranking, unrestricted. Kept as a first-class
    # output so the gap between it and the like-for-like comparison in the RQ2
    # table is visible rather than something a reader has to reconstruct.
    unrestricted = {}
    for k in ("top1", "top3"):
        vals = [1.0 if r["rca"]["platform_unrestricted"][k] else 0.0
                for r in per_trial
                if r["rca"]["platform_unrestricted"][k] is not None]
        unrestricted[k] = bootstrap_ci(vals, resamples, level, rng)
    # What it puts first when it is wrong, counted.
    intruders: dict[str, int] = {}
    for r in per_trial:
        rank = r["rca"]["platform_unrestricted"]["ranking"]
        if rank and rank[0] != r["rca"]["ground_truth"]:
            intruders[rank[0]] = intruders.get(rank[0], 0) + 1
    unrestricted["displaced_by"] = dict(
        sorted(intruders.items(), key=lambda kv: -kv[1]))
    unrestricted["candidates_considered"] = sorted({
        s for r in per_trial for s in r["rca"]["platform_unrestricted"]["ranking"]
    })

    action_latencies = [r["action_latency_s"] for r in per_trial
                        if r["action_latency_s"] is not None]
    detection_to_action = bootstrap_ci(action_latencies, resamples, level, rng)
    detection_to_action["trials_without_action"] = sum(
        1 for r in per_trial if r["action_latency_s"] is None)

    return {
        "run_id": manifest["run_id"],
        "source_run_provenance": manifest[provenance.STAMP_KEY],
        "composed_with": composed,
        "trials_total": len(trial_files),
        "trials_scored": len(per_trial),
        "trials_excluded": excluded,
        "fault_classes": fault_classes,
        # Recorded so paper_values can tell whether top-3 is a real measure or a
        # tautology at this candidate-set size.
        "services_under_test": services,
        "contamination": contamination,
        "bootstrap": {"resamples": resamples, "confidence_level": level},
        "rq1_detection_f1": rq1,
        "rq2_rca_accuracy": rq2,
        "rq2_platform_unrestricted": unrestricted,
        "rq2_cascade_reachability": cascade,
        "detection_latency_s": detection_latency,
        "detection_to_action_s": detection_to_action,
        "pipeline_rates": aggregate_pipeline_rates(
            per_trial_raw, resamples, level, rng),
        "narration": read_narration(run_dir, resamples, level, rng),
        "egress": read_egress(run_dir),
        "failure_cases": failures,
        "per_trial": per_trial,
    }


def print_summary(scored: dict[str, Any]) -> None:
    def fmt(ci: dict[str, Any]) -> str:
        if ci.get("mean") is None:
            return "no data"
        if ci.get("lo") is None:
            return f"{ci['mean']:.3f} (n={ci['n']}, no CI)"
        return f"{ci['mean']:.3f} [{ci['lo']:.3f}, {ci['hi']:.3f}] (n={ci['n']})"

    print(f"\nRun {scored['run_id']}")
    comp = scored.get("composed_with")
    if comp:
        print(f"  with {', '.join(comp['included_fault_classes'])} trials from "
              f"{comp['included_run_id']} (commit diff: "
              f"{', '.join(comp['files_changed_between_commits']) or 'none'})")
    print(f"  scored {scored['trials_scored']} / {scored['trials_total']} trials")
    for ex in scored["trials_excluded"]:
        print(f"    excluded {ex['file']}: {ex['reason']}")

    print("\nRQ1 detection F1 by modality:")
    for m in MODALITY_ORDER:
        print(f"  {m:14} {fmt(scored['rq1_detection_f1']['overall'][m])}")

    print("\nRQ2 RCA top-1 accuracy by method"
          " (all restricted to the services under test):")
    for m in RCA_METHODS:
        print(f"  {m:18} {fmt(scored['rq2_rca_accuracy']['overall'][m]['top1'])}")

    # Printed every time, immediately under the table it qualifies. The gap
    # between these two numbers is the whole story of what the deployed system
    # does versus what the method can do, and it should not need looking up.
    un = scored.get("rq2_platform_unrestricted") or {}
    if un:
        print(f"\n  platform over all {len(un.get('candidates_considered', []))} "
              f"monitored services (not comparable to the above):")
        print(f"    top-1 {fmt(un.get('top1'))}   top-3 {fmt(un.get('top3'))}")
        if un.get("displaced_by"):
            worst = ", ".join(f"{k} x{v}" for k, v in
                              list(un["displaced_by"].items())[:3])
            print(f"    ranked first instead of the injected service: {worst}")

    print(f"\nDetection latency (s): {fmt(scored['detection_latency_s'])}")
    print(f"  undetected trials: {scored['detection_latency_s']['undetected_trials']}")
    print(f"\nFailure cases: {len(scored['failure_cases'])}")
    for f in scored["failure_cases"][:5]:
        print(f"  {f['file']}: truth={f['ground_truth']} "
              f"ranked={f['platform_ranking'][:3]} latency={f['latency_s']}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", default="latest")
    ap.add_argument("--include-run", help="run id whose trials replace the primary "
                    "run's for the --include-fault classes")
    ap.add_argument("--include-fault", action="append", dest="include_faults",
                    help="fault class to take from --include-run (repeatable)")
    args = ap.parse_args()

    run_dir = resolve_run(args.run)
    include_dir = resolve_run(args.include_run) if args.include_run else None
    scored = score_run(run_dir, include_dir, args.include_faults)

    # A composed result gets its own name, so the primary run's own scoring is
    # never overwritten and the figure says which composition it came from.
    scored_id = scored["run_id"]
    if include_dir is not None:
        scored_id += "+" + include_dir.name
    out = RESULTS_DIR / "scored" / f"{scored_id}.json"
    provenance.write_stamped(
        out, scored, provenance.stamp({"scored_from": str(run_dir),
                                       "included_from": str(include_dir)
                                       if include_dir else None})
    )
    print_summary(scored)
    print(f"\nWritten: {out}")
    print(f"Next: python eval/runner/plot_fig5.py --run {scored_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
