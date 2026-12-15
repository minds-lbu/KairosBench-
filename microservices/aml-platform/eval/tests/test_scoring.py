"""Self-test for the scoring pass.

WHAT THIS FILE CONTAINS IS A SYNTHETIC TEST FIXTURE, NOT MEASUREMENTS.

It exists to prove that score.py computes what it claims on inputs whose correct
answer is known in advance. It writes only to a temporary directory and never to
eval/results/. Nothing here can reach a figure: plot_fig5.py reads
eval/results/scored/ exclusively, and this test never writes there.

The distinction that matters — and that was not maintained in the retired
ml/ml-engine/gen_fig5.py — is between fabricating an input to verify a
calculation and fabricating an input to report as a finding. The first is a unit
test. The second is what caused this harness to be written.

Run:
    python eval/tests/test_scoring.py
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runner"))

import numpy as np  # noqa: E402
import inject  # noqa: E402
import paper_values  # noqa: E402
import provenance  # noqa: E402
import score as score_mod  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
KNOWN_MACROS = paper_values.all_macros()

SERVICES = ["customer-kyc", "transaction-monitoring", "case-management"]
FIXTURE_BANNER = "SYNTHETIC TEST FIXTURE - NOT MEASUREMENTS"


def _make_trial(trial: int, fault_class: str, target: str, *,
                n_baseline: int = 12, n_fault: int = 6,
                separable: bool = True, detected: bool = True,
                rng: np.random.Generator) -> dict:
    """Build one fixture trial with a known-correct answer.

    separable=True  -> the fault is plainly visible, so a correct detector
                       should score F1 near 1.0.
    detected=True   -> the platform emits incidents naming `target`, so a
                       correct scorer should record RCA top-1 as a hit.
    """
    t0_dt = datetime(2026, 8, 5, 12, 0, tzinfo=timezone.utc)
    cycle_s = 60
    start = t0_dt.timestamp()

    cycles = []
    total = n_baseline + n_fault + n_baseline
    fault_lo, fault_hi = n_baseline, n_baseline + n_fault

    for i in range(total):
        is_fault = fault_lo <= i < fault_hi
        features = {"metric": {}, "log": {}, "trace": {}}
        for svc in SERVICES:
            # The target service shifts during the fault window; others do not.
            shift = 6.0 if (is_fault and svc == target and separable) else 0.0
            features["metric"][f"{svc}.request_rate"] = float(
                rng.normal(10.0 + shift, 0.25))
            features["metric"][f"{svc}.mean_latency_s"] = float(
                rng.normal(0.10 + shift * 0.05, 0.005))
            features["metric"][f"{svc}.cpu_cores"] = float(
                rng.normal(0.20 + shift * 0.02, 0.01))
            features["log"][f"{svc}.log_error_count"] = float(
                rng.normal(20.0 if (is_fault and svc == target and separable) else 0.5,
                           0.2))
            features["trace"][f"{svc}.trace_count@window"] = 400.0
            features["trace"][f"{svc}.trace_error_count@window"] = (
                90.0 if svc == target else 3.0)
            features["trace"][f"{svc}.trace_p95_ms@window"] = 120.0
            features["trace"][f"{svc}.trace_mean_ms@window"] = 60.0

        cycles.append({
            "index": i,
            "start": start + i * cycle_s,
            "end": start + (i + 1) * cycle_s,
            "features": features,
            "is_fault": is_fault,
            "detections": [],
        })

    fault_start_epoch = start + fault_lo * cycle_s
    fault_end_epoch = start + fault_hi * cycle_s

    incidents = []
    if detected:
        incidents.append({
            "id": f"fixture-{trial}",
            "_epoch": fault_start_epoch + 45,
            "rootCauses": [
                {"component": f"{target}.mean_latency_s", "weight": 0.93},
                {"component": f"{SERVICES[0]}.request_rate", "weight": 0.41},
            ],
        })

    return {
        "_fixture": FIXTURE_BANNER,
        "run_id": "fixture-run",
        "trial": trial,
        "fault_class": fault_class,
        "spec": {"target": target, "mechanism": "fixture"},
        "injection": {
            "trial": trial, "fault_class": fault_class, "target": target,
            "namespace": "aml", "mechanism": "fixture",
            "t0": datetime.fromtimestamp(fault_start_epoch, tz=timezone.utc).isoformat(),
            "t1": datetime.fromtimestamp(fault_end_epoch, tz=timezone.utc).isoformat(),
            # A real, scoreable source. `fixture/known` was invented here and
            # score.py used to accept anything except the literal "unverified",
            # so it passed. Now that only sources which observe the fault
            # becoming live are scoreable, a made-up one excludes every fixture
            # trial and the whole suite reports "no trial survived exclusion" --
            # which is exactly the check working. The fixture names the source a
            # Chaos Mesh injection really produces.
            "ground_truth_source": "chaos-mesh/AllInjected-condition",
            "params": {}, "errors": [],
        },
        "window": {"start": start, "end": start + total * cycle_s,
                   "step_seconds": cycle_s},
        "collection_health": {
            "metrics_unavailable": [], "logs_unavailable": [],
            "traces_unavailable": [], "traces_censored": [],
            "detections_available": True,
        },
        "cycles": cycles,
        "raw": {
            "metrics": {"series": {}}, "logs": {"series": {}},
            "traces": {"series": {
                svc: {"trace_count": 400,
                      "trace_error_count": 90 if svc == target else 3,
                      "trace_p95_ms": 120.0, "trace_mean_ms": 60.0}
                for svc in SERVICES}},
            "detections": {"available": True, "incidents": incidents},
        },
    }


def build_fixture_run(root: Path, n_trials: int = 8) -> Path:
    rng = np.random.default_rng(7)
    run_dir = root / "raw" / "fixture-run"
    (run_dir / "trials").mkdir(parents=True, exist_ok=True)
    prov = {"generated_at": "fixture", "git": {"commit": "fixture", "dirty": False},
            "cluster": {"available": True, "node_count": 1},
            "config_hash": "fixture", "libraries": {}, "harness_version": "test"}

    cfg = {
        "services": SERVICES,
        "modalities": {
            "metrics_only": {"families": ["metric"]},
            "metrics_logs": {"families": ["metric", "log"]},
            "all_three": {"families": ["metric", "log", "trace"]},
        },
        "analysis": {"bootstrap_resamples": 2000, "confidence_level": 0.95,
                     "random_seed": 1},
    }

    trials = []
    for t in range(1, n_trials + 1):
        # One trial in the set is deliberately a miss, so the test also proves
        # that failure cases are counted rather than smoothed away.
        is_miss = (t == n_trials)
        trial = _make_trial(
            t, "fixture-fault", "transaction-monitoring",
            separable=not is_miss, detected=not is_miss, rng=rng,
        )
        provenance.write_stamped(
            run_dir / "trials" / f"fixture-fault-t{t:03d}.json", trial, prov)
        trials.append({"fault_class": "fixture-fault", "trial": t, "verified": True})

    provenance.write_stamped(
        run_dir / "manifest.json",
        {"run_id": "fixture-run", "config": cfg,
         "fault_classes": ["fixture-fault"], "trials_per_fault": n_trials,
         "trials": trials, "_fixture": FIXTURE_BANNER},
        prov)
    return run_dir


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="aml-eval-test-"))
    failures: list[str] = []
    try:
        run_dir = build_fixture_run(tmp)
        original = score_mod.RESULTS_DIR
        score_mod.RESULTS_DIR = tmp
        try:
            scored = score_mod.score_run(run_dir)
        finally:
            score_mod.RESULTS_DIR = original

        def check(name: str, cond: bool, detail: str = "") -> None:
            print(f"  {'PASS' if cond else 'FAIL'}  {name}{'  ' + detail if detail else ''}")
            if not cond:
                failures.append(name)

        print("Scoring fixture run:")
        check("all 8 trials scored", scored["trials_scored"] == 8,
              f"got {scored['trials_scored']}")

        rq1 = scored["rq1_detection_f1"]["overall"]
        f1_all = rq1["all_three"]["mean"]
        check("all_three F1 is high on separable faults",
              f1_all is not None and f1_all > 0.6, f"F1={f1_all}")
        check("bootstrap CI present and ordered",
              rq1["all_three"]["lo"] is not None
              and rq1["all_three"]["lo"] <= f1_all <= rq1["all_three"]["hi"],
              f"[{rq1['all_three']['lo']}, {rq1['all_three']['hi']}]")
        check("n recorded per modality", rq1["all_three"]["n"] == 8,
              f"n={rq1['all_three']['n']}")

        rq2 = scored["rq2_rca_accuracy"]["overall"]
        pearson = rq2["platform_pearson"]["top1"]["mean"]
        check("platform RCA top-1 reflects the 7/8 hit rate",
              pearson is not None and abs(pearson - 7 / 8) < 1e-6,
              f"top1={pearson}")
        check("trace baseline scored on the same data",
              rq2["trace"]["top1"]["mean"] is not None,
              f"top1={rq2['trace']['top1']['mean']}")
        check("threshold baseline scored on the same data",
              rq2["threshold"]["top1"]["mean"] is not None,
              f"top1={rq2['threshold']['top1']['mean']}")

        lat = scored["detection_latency_s"]
        check("detection latency measured from T0",
              lat["mean"] is not None and abs(lat["mean"] - 45.0) < 1.0,
              f"{lat['mean']}s")
        check("undetected trial counted, not dropped",
              lat["undetected_trials"] == 1,
              f"{lat['undetected_trials']}")
        check("failure case surfaced", len(scored["failure_cases"]) >= 1,
              f"{len(scored['failure_cases'])} cases")

        # The most expensive regression this harness has had. Chaos Mesh records
        # a creationTimestamp whether or not it injected anything, and scoring
        # once accepted it as ground truth -- so a campaign in which the label
        # selector matched no pod produced a complete set of results describing
        # an unfaulted system. A weak source must be recorded and must not be
        # scoreable.
        check("creationTimestamp is not scoreable ground truth",
              not inject.is_verified("chaos-mesh/creationTimestamp",
                                     "2026-08-26T00:00:00Z"))
        check("AllInjected is scoreable ground truth",
              inject.is_verified("chaos-mesh/AllInjected-condition",
                                 "2026-08-26T00:00:00Z"))
        check("a verified source with no T0 is not scoreable",
              not inject.is_verified("chaos-mesh/AllInjected-condition", None))

        # ── the paper wiring ──────────────────────────────────────────────
        # Every number in sn-article.tex arrives through paper_values. These
        # checks exist because the failure mode they guard against is silent:
        # a macro that is emitted empty, or emitted with a placeholder string,
        # would put something in the manuscript that reads as a measurement.
        print("\nPaper values:")
        values = paper_values.build(scored)

        check("macros produced from the fixture run", len(values) > 10,
              f"{len(values)} macros")
        check("F1 macro carries its interval",
              "[" in values.get("rqOneFOneAllThree", ""),
              values.get("rqOneFOneAllThree"))
        check("precision and recall emitted, not just F1",
              "rqOnePrecisionAllThree" in values and "rqOneRecallAllThree" in values)
        check("per-modality detection latency emitted",
              "rqOneLatencyAllThree" in values,
              values.get("rqOneLatencyAllThree"))
        check("no macro is emitted empty",
              all(v.strip() for v in values.values()),
              str([k for k, v in values.items() if not v.strip()]))
        check("no macro contains a placeholder marker",
              not any("??" in v or "TBD" in v for v in values.values()))

        # Every RCA method must emit the same set of macros. An indentation slip
        # once left the worst-class block outside its loop, so only the last
        # method emitted and two table cells silently stayed red -- with the
        # values file reporting them as "not produced by this run", which reads
        # as a data gap rather than a bug.
        for group in ("rqTwoTopOne", "rqTwoTopThree", "rqTwoWorst"):
            present = [s for s in ("Threshold", "Trace", "Pearson")
                       if f"{group}{s}" in values]
            check(f"{group}: all three methods emitted",
                  len(present) == 3, f"got {present}")
        for group in ("rqOnePrecision", "rqOneRecall", "rqOneFOne", "rqOneLatency"):
            present = [s for s in ("MetricsOnly", "MetricsLogs", "AllThree")
                       if f"{group}{s}" in values]
            check(f"{group}: all three modalities emitted",
                  len(present) == 3, f"got {present}")

        # The fixture has no RQ3 sweep, no narration run and no egress check, so
        # those macros must be absent rather than present-and-empty. This is the
        # property that keeps an unmeasured quantity red on the page.
        for absent in ("rqThreeTailZero", "schemaConformanceBefore",
                       "egressMethod", "narrationLatency"):
            check(f"unmeasured {absent} is absent, not blank",
                  absent not in values)

        rendered = paper_values.render(scored, expected=["rqThreeTailZero"])
        check("values file records what it could not produce",
              "not produced : 1" in rendered and "rqThreeTailZero" in rendered)
        check("values file uses newcommand so a name clash is a build error",
              "\\newcommand{\\rqOneFOneAllThree}" in rendered)

        # The manuscript's \meas names and the emitter's names are one contract;
        # a typo on either side silently leaves a placeholder on the page.
        manuscript = ROOT.parent / "paper_journal" / "sn-article.tex"
        if manuscript.exists():
            # Comment lines document the mechanism and mention \meas by name;
            # they are not requests for a measurement.
            body = "\n".join(
                line for line in manuscript.read_text(encoding="utf-8").splitlines()
                if not line.lstrip().startswith("%")
            )
            asked = set(re.findall(r"\\measc?\{([A-Za-z]+)\}", body))
            known = KNOWN_MACROS
            check("every macro the paper asks for is one the emitter can produce",
                  asked <= known, f"unknown: {sorted(asked - known)}")

        print("\nRefusal checks:")
        bad = tmp / "unstamped.json"
        bad.write_text(json.dumps({"trial": 1}), encoding="utf-8")
        try:
            provenance.read_stamped(bad)
            check("unstamped input rejected", False)
        except ValueError:
            check("unstamped input rejected", True)

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED: {failures}")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
