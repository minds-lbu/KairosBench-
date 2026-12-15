"""Fault injection experiment runner (RQ1, RQ2).

Runs `trials_per_fault` repeated trials for each fault class. Each trial:

    baseline (no fault)  ->  inject  ->  fault window  ->  revert  ->  recovery

and writes one immutable raw JSON file containing the observed ground truth, the
collected telemetry for all three pillars, and the platform's own detections.

This script computes no metrics. It only observes and records. Scoring is a
separate pass over the files it writes, so that a scoring change can never
silently alter what was measured.

Usage:
    python eval/runner/run_experiment.py                     # all fault classes
    python eval/runner/run_experiment.py --fault latency-anomaly --trials 3
    python eval/runner/run_experiment.py --dry-run           # validate setup only
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import collect as collect_mod  # noqa: E402
import inject as inject_mod  # noqa: E402
import provenance  # noqa: E402

EVAL_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = EVAL_ROOT / "results"


def load_config(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _iso_to_epoch(ts: str | None) -> float | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# A cycle must be mostly inside the injection window to count as a fault cycle.
# "Any overlap at all" labelled a cycle containing 0.1 s of fault as faulty, which
# did two bad things: it counted an undetectable cycle as a miss and inflated the
# false-negative count, and it let per-modality detection latency come out at
# 0.1 s when a cycle boundary happened to fall just after T0 -- a number about
# cycle alignment, not about how fast anything detected. Observed 2026-08-25.
FAULT_CYCLE_OVERLAP = 0.5


def label_cycles(cycles: list[collect_mod.Cycle], t0: float | None,
                 t1: float | None) -> None:
    """Mark each cycle as fault or non-fault by overlap with the injection window.

    A cycle counts as a fault cycle when at least FAULT_CYCLE_OVERLAP of its
    duration falls inside [t0, t1]. Cycles that straddle an edge with less than
    that are marked None -- neither positive nor negative -- because the detector
    cannot reasonably be scored either way on a window that is mostly quiet. If
    ground truth is unverified, labels stay None and the scorer drops the trial.
    """
    if t0 is None or t1 is None:
        return
    for c in cycles:
        span = c.end - c.start
        overlap = max(0.0, min(c.end, t1) - max(c.start, t0))
        if span <= 0:
            c.is_fault = None
        elif overlap >= FAULT_CYCLE_OVERLAP * span:
            c.is_fault = True
        elif overlap == 0:
            c.is_fault = False
        else:
            # Partly faulty, but not enough to score against.
            c.is_fault = None


def attach_detections(cycles: list[collect_mod.Cycle],
                      detections: dict[str, Any]) -> None:
    for inc in detections.get("incidents", []):
        ts = inc.get("_epoch")
        if ts is None:
            continue
        for c in cycles:
            if c.start <= ts < c.end:
                c.detections.append(inc)
                break


def run_trial(cfg: dict[str, Any], fault_class: str, spec: dict[str, Any],
              trial: int, run_dir: Path, prov: dict[str, Any]) -> dict[str, Any]:
    exp = cfg["experiment"]
    ns = cfg["namespaces"]["aml"]
    run_id = run_dir.name

    print(f"  trial {trial:>3}  baseline {exp['baseline_seconds']}s ...", flush=True)
    window_start = time.time()
    time.sleep(exp["baseline_seconds"])

    print(f"  trial {trial:>3}  injecting {fault_class} -> {spec['target']}", flush=True)
    inj = inject_mod.inject(
        fault_class, spec, trial, ns, run_id, run_dir / "manifests",
        cfg["namespaces"],
    )
    if inj.errors:
        for e in inj.errors:
            print(f"  trial {trial:>3}  WARN {e}", flush=True)

    time.sleep(exp["fault_seconds"])

    print(f"  trial {trial:>3}  reverting", flush=True)
    inj = inject_mod.revert(inj, spec)

    time.sleep(exp["recovery_seconds"])
    window_end = time.time()

    print(f"  trial {trial:>3}  collecting telemetry", flush=True)
    window = collect_mod.collect_window(cfg, window_start, window_end)

    cycles = collect_mod.build_cycles(
        window_start, window_end, exp["cycle_seconds"]
    )
    label_cycles(cycles, _iso_to_epoch(inj.t0), _iso_to_epoch(inj.t1))
    attach_detections(cycles, window["detections"])
    _populate_cycle_features(cycles, window, cfg["services"])

    n_fault = sum(1 for c in cycles if c.is_fault)
    print(f"  trial {trial:>3}  {len(cycles)} cycles, {n_fault} fault, "
          f"{len(window['detections'].get('incidents', []))} incidents, "
          f"ground truth: {inj.ground_truth_source}", flush=True)

    payload = {
        "run_id": run_id,
        "trial": trial,
        "fault_class": fault_class,
        "spec": {k: v for k, v in spec.items() if not k.startswith("_")},
        "injection": inj.as_dict(),
        "window": window["window"],
        "collection_health": {
            "metrics_unavailable": window["metrics"]["unavailable"],
            "logs_unavailable": window["logs"]["unavailable"],
            "traces_unavailable": window["traces"]["unavailable"],
            "traces_censored": window["traces"]["censored"],
            "detections_available": window["detections"].get("available", False),
        },
        "cycles": [c.to_dict() for c in cycles],
        # Everything collect_window gathered. This was an explicit four-key list,
        # so the collectors added later -- pipeline rates, remediation actions,
        # the service call graph -- ran on every trial and were then discarded
        # before the file was written. The scorer looked for them, found nothing,
        # and reported the quantities as "not produced by this run", which reads
        # as a gap in the campaign rather than a dropped field.
        "raw": {k: v for k, v in window.items() if k != "window"},
    }

    out = run_dir / "trials" / f"{fault_class}-t{trial:03d}.json"
    provenance.write_stamped(out, payload, prov)
    return payload


def _populate_cycle_features(cycles: list[collect_mod.Cycle], window: dict[str, Any],
                             services: list[str]) -> None:
    """Bin the collected series into per-cycle, per-family features.

    Families are kept separate so the RQ1 ablation can withhold whole pillars.
    Absent signals stay None; they are never zero-filled.
    """
    metrics = window["metrics"]["series"]
    logs = window["logs"]["series"]
    # Per-cycle trace aggregates, one point per cycle-length sub-window. These
    # used to be the whole-window aggregate copied into every cycle (keyed
    # `@window`), which is constant within a trial and so cannot separate its
    # cycles. A window collected before that change has no `cycle_series` and
    # gets no trace features, which build_matrix reports as an unusable family
    # rather than silently scoring the old constant.
    traces = window["traces"].get("cycle_series") or {}

    for c in cycles:
        c.features = {"metric": {}, "log": {}, "trace": {}}
        for svc in services:
            for feature, series in (metrics.get(svc) or {}).items():
                c.features["metric"][f"{svc}.{feature}"] = _mean_in(series, c.start, c.end)
            for feature, series in (logs.get(svc) or {}).items():
                c.features["log"][f"{svc}.{feature}"] = _mean_in(series, c.start, c.end)
            for feature, series in (traces.get(svc) or {}).items():
                c.features["trace"][f"{svc}.{feature}"] = _mean_in(series, c.start, c.end)


def _mean_in(series: list[tuple[float, float]] | None, start: float,
             end: float) -> float | None:
    if series is None:
        return None
    vals = [v for ts, v in series if start <= ts < end]
    return sum(vals) / len(vals) if vals else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=EVAL_ROOT / "config.yaml")
    ap.add_argument("--fault", action="append", dest="faults",
                    help="Fault class to run (repeatable). Default: all.")
    ap.add_argument("--trials", type=int, help="Override trials_per_fault.")
    ap.add_argument("--dry-run", action="store_true",
                    help="Validate config, endpoints and cluster, then exit.")
    ap.add_argument("--allow-unverified-first-trial", action="store_true",
                    help="Do not abort when a fault class's first trial fails to "
                         "produce a verified T0. Off by default: the first trial "
                         "is a 16-minute test of whether the class can be "
                         "injected at all, and continuing past a failed one "
                         "spends hours collecting telemetry from an unfaulted "
                         "system. Every such trial is excluded at scoring time "
                         "anyway.")
    args = ap.parse_args()

    cfg = load_config(args.config)
    if args.trials:
        cfg["experiment"]["trials_per_fault"] = args.trials

    print("Preflight:", flush=True)
    health = collect_mod.preflight(cfg)
    for name, ok in health.items():
        print(f"  {name:12} {'OK' if ok else 'UNREACHABLE'}")
    if not all(health.values()):
        print("\nOne or more endpoints are unreachable. Start port forwarding with:")
        print("  .\\eval\\scripts\\port-forward.ps1")
        return 1

    prov = provenance.stamp(cfg, cfg["cluster"].get("context"))
    if not prov["cluster"]["available"]:
        print("Cannot read cluster state via kubectl. Aborting.")
        return 1
    if prov["git"]["dirty"]:
        print("\nWARNING: working tree is dirty. Results will be stamped as such "
              "and cannot be reproduced from the commit SHA alone.")

    if args.dry_run:
        print("\nDry run OK. Cluster:",
              json.dumps(prov["cluster"], indent=2)[:400])
        return 0

    faults = args.faults or list(cfg["faults"].keys())
    unknown = [f for f in faults if f not in cfg["faults"]]
    if unknown:
        print(f"Unknown fault class(es): {unknown}")
        return 1

    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"
    run_dir = RESULTS_DIR / "raw" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    print(f"\nRun {run_id} -> {run_dir}")

    n_trials = cfg["experiment"]["trials_per_fault"]
    per_trial_s = (cfg["experiment"]["baseline_seconds"]
                   + cfg["experiment"]["fault_seconds"]
                   + cfg["experiment"]["recovery_seconds"]
                   + cfg["experiment"]["settle_seconds"])
    total_h = len(faults) * n_trials * per_trial_s / 3600
    print(f"{len(faults)} fault classes x {n_trials} trials "
          f"~= {total_h:.1f} h wall clock\n")

    manifest = {
        "run_id": run_id,
        "config": cfg,
        "fault_classes": faults,
        "trials_per_fault": n_trials,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "trials": [],
    }

    try:
        for fault_class in faults:
            spec = cfg["faults"][fault_class]
            print(f"\n=== {fault_class} ({spec['mechanism']}) ===")
            for trial in range(1, n_trials + 1):
                try:
                    payload = run_trial(cfg, fault_class, spec, trial, run_dir, prov)
                    verified_trial = inject_mod.is_verified(
                        payload["injection"].get("ground_truth_source"),
                        payload["injection"].get("t0"))
                    manifest["trials"].append({
                        "fault_class": fault_class,
                        "trial": trial,
                        "verified": verified_trial,
                        "file": f"trials/{fault_class}-t{trial:03d}.json",
                    })
                    # Whether a fault class can be injected at all is settled by
                    # its first trial. If it cannot, every remaining trial in the
                    # class collects telemetry from a system under no fault and
                    # is excluded at scoring time -- for 20 trials at 16 minutes
                    # each, that is five hours to learn what the first sixteen
                    # minutes already said.
                    if trial == 1 and not verified_trial and not args.allow_unverified_first_trial:
                        raise SystemExit(
                            f"\n{fault_class}: the first trial produced no verified "
                            f"T0 (ground truth: "
                            f"{payload['injection'].get('ground_truth_source')}).\n"
                            f"Nothing was observed to be injected, so the "
                            f"remaining {n_trials - 1} trials of this class would "
                            f"measure an unfaulted system.\n"
                            f"Check the rendered manifest at "
                            f"{payload['injection'].get('rendered_manifest')} "
                            f"against the target pods' actual labels, then re-run. "
                            f"--allow-unverified-first-trial overrides this."
                        )
                except Exception as exc:  # noqa: BLE001 - a failed trial is data
                    print(f"  trial {trial:>3}  FAILED: {exc}", flush=True)
                    manifest["trials"].append({
                        "fault_class": fault_class,
                        "trial": trial,
                        "verified": False,
                        "error": str(exc),
                    })
                # Checkpoint the manifest after every trial, not only at the end.
                #
                # score.py resolves a run through its stamped manifest, so a run
                # without one is unscoreable however many trials it collected. The
                # manifest used to be written once, in the finally below, which
                # covers an exception or a SystemExit but not a hard kill -- and on
                # 2026-09-09 the host memory guard killed this process five times.
                # The last of those had completed seven latency-anomaly trials over
                # nearly two hours; every one was a real, verified measurement, and
                # all seven were unusable because the file did not exist yet.
                #
                # Written through a temporary file and replaced atomically, so a
                # kill during the write leaves the previous manifest intact rather
                # than a truncated one.
                manifest["finished_at"] = datetime.now(timezone.utc).isoformat()
                manifest["complete"] = False
                tmp = run_dir / "manifest.json.tmp"
                provenance.write_stamped(tmp, manifest, prov)
                tmp.replace(run_dir / "manifest.json")

                time.sleep(cfg["experiment"]["settle_seconds"])
    finally:
        manifest["finished_at"] = datetime.now(timezone.utc).isoformat()
        manifest["complete"] = True
        provenance.write_stamped(run_dir / "manifest.json", manifest, prov)
        print(f"\nManifest written: {run_dir / 'manifest.json'}")

    verified = sum(1 for t in manifest["trials"] if t.get("verified"))
    print(f"\n{verified}/{len(manifest['trials'])} trials have verified ground truth.")
    print(f"Next: python eval/runner/score.py --run {run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
