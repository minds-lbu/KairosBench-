"""Narration latency and schema conformance, before and after LoRA adaptation.

The paper reports three things about narration: how long a report takes, what
fraction of reports conform to the response schema before adaptation, and what
fraction after. None of the three had any code behind it -- there was no
collector, so the numbers could only ever have been typed.

Two design points, both of which exist because the obvious implementation gives
a wrong answer that looks right:

**Conformance is read from the service, not judged from the response.** The
llm-engine fills every absent field with a default before returning, so the API
response conforms whatever the model produced. Scoring the responses here would
report 100 per cent and would be measuring the default values. The service now
records conformance where it is still visible -- against the model's own output
-- and exposes it at /v1/eval/conformance.

**The adapter state is read back, not asserted.** Which side of the comparison a
sample belongs to is taken from the service's own adapterReady flag at the time
of the call, not from the command-line flag that was meant to set it. A sweep
run against a service whose adapter did not actually load would otherwise report
an after-adaptation figure measured before adaptation.

Usage:
    python eval/runner/narration.py --n 50            # sample the current state
    python eval/runner/narration.py --n 50 --into <run-id>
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

import requests
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import provenance  # noqa: E402

EVAL_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = EVAL_ROOT / "results"
TIMEOUT = 180


def incidents_from_run(run_dir: Path, limit: int) -> list[dict[str, Any]]:
    """Real incidents the platform emitted, for narration to describe.

    Drawn from stored trials rather than invented, so the conformance figure
    describes the model's behaviour on the inputs it actually sees. A synthetic
    incident is easier to narrate than a real one and would flatter the result.
    """
    out: list[dict[str, Any]] = []
    for path in sorted((run_dir / "trials").glob("*.json")):
        trial = json.loads(path.read_text(encoding="utf-8"))
        for inc in (trial.get("raw", {}).get("detections", {}) or {}).get("incidents", []):
            out.append({
                "incidentId": str(inc.get("id") or inc.get("incidentId") or uuid.uuid4()),
                "service": inc.get("service") or trial["injection"]["target"],
                "anomalyScore": float(inc.get("anomalyScore", 0.0) or 0.0),
                "rootCause": inc.get("rootCause") if isinstance(inc.get("rootCause"), str)
                             else None,
                "breachEtaMinutes": int(inc.get("breachEtaMinutes", 999) or 999),
                "confidence": float(inc.get("confidence", 0.5) or 0.5),
            })
            if len(out) >= limit:
                return out
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=EVAL_ROOT / "config.yaml")
    ap.add_argument("--llm", default="http://localhost:8001",
                    help="llm-engine base URL (port-forward.ps1 opens 8001)")
    ap.add_argument("--n", type=int, default=50,
                    help="incidents to narrate")
    ap.add_argument("--from-run", default="latest",
                    help="run id under results/raw/ to draw incidents from")
    ap.add_argument("--into", help="run id to write narration.json into "
                                   "(default: the run incidents came from)")
    args = ap.parse_args()

    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))

    raw_dir = RESULTS_DIR / "raw"
    if args.from_run == "latest":
        runs = sorted(p for p in raw_dir.glob("*") if p.is_dir()
                      and (p / "trials").is_dir())
        if not runs:
            print(f"No fault-injection runs under {raw_dir}. "
                  f"Narration is scored on the incidents a campaign produced, "
                  f"so run run_experiment.py first.", file=sys.stderr)
            return 1
        run_dir = runs[-1]
    else:
        run_dir = raw_dir / args.from_run
        if not run_dir.is_dir():
            print(f"No such run: {run_dir}", file=sys.stderr)
            return 1

    incidents = incidents_from_run(run_dir, args.n)
    if not incidents:
        print(f"{run_dir.name} contains no incidents to narrate. Nothing to "
              f"measure; no file written.", file=sys.stderr)
        return 1

    try:
        status = requests.get(f"{args.llm}/v1/train/status", timeout=30).json()
    except (requests.RequestException, ValueError) as exc:
        print(f"llm-engine unreachable at {args.llm}: {exc}", file=sys.stderr)
        return 1

    adapter_at_start = bool(status.get("adapterReady"))
    print(f"llm-engine {args.llm}  adapterReady={adapter_at_start}")
    print(f"narrating {len(incidents)} incidents from {run_dir.name}\n")

    failures = 0
    for i, inc in enumerate(incidents, 1):
        try:
            resp = requests.post(f"{args.llm}/v1/analyze", json=inc, timeout=TIMEOUT)
            resp.raise_for_status()
        except requests.RequestException as exc:
            failures += 1
            print(f"  [{i}/{len(incidents)}] request failed: {exc}")
            continue
        if i % 10 == 0 or i == len(incidents):
            print(f"  [{i}/{len(incidents)}]")
        time.sleep(0.5)  # the model runs on the same node as the platform

    try:
        report = requests.get(f"{args.llm}/v1/eval/conformance", timeout=60).json()
    except (requests.RequestException, ValueError) as exc:
        print(f"conformance endpoint unavailable: {exc}\n"
              f"  The llm-engine image predates eval instrumentation. Rebuild it "
              f"(make image-aiops-llm) before reporting conformance.",
              file=sys.stderr)
        return 1

    adapter_at_end = bool(report.get("adapterReadyNow"))
    if adapter_at_start != adapter_at_end:
        print("\nWARNING: the adapter state changed during this sweep. The "
              "before/after split is taken per sample, so the file is still "
              "usable, but the run is not a clean single-state sample.")
    if report.get("log_saturated"):
        print("\nWARNING: the service's conformance log is at capacity, so it "
              "may have dropped the oldest samples of this sweep.")

    out_dir = raw_dir / (args.into or run_dir.name)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "llm_endpoint": args.llm,
        "incidents_source_run": run_dir.name,
        "incidents_submitted": len(incidents),
        "request_failures": failures,
        "adapter_ready_at_start": adapter_at_start,
        "adapter_ready_at_end": adapter_at_end,
        "conformance": report,
    }
    path = out_dir / "narration.json"
    provenance.write_stamped(
        path, payload, provenance.stamp(cfg, cfg["cluster"].get("context")))

    before = report.get("before_adapter", {})
    after = report.get("after_adapter", {})
    print(f"\nBefore adapter: {before.get('conforming')} of {before.get('total')} "
          f"conforming")
    print(f"After adapter : {after.get('conforming')} of {after.get('total')} "
          f"conforming")
    print(f"Written       : {path}")
    if not before.get("total") or not after.get("total"):
        print("\nOne side of the comparison has no samples. The paper's "
              "before/after conformance sentence needs both, so run this again "
              "against the other adapter state before reporting it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
