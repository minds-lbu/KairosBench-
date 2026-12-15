"""Recover an interrupted RQ3 sweep's results from its own stdout log.

`run_rq3.py` writes `rq3.json` only when the whole sweep completes, so a sweep
that is still running -- or that was killed -- leaves nothing on disk even though
every finished observation was really measured and really printed. This rebuilds
the results file from those printed lines.

**This produces a second-class artefact and says so in the file.** Three things
are weaker than a completed sweep:

* It is partial. Only the observations that finished are present, so the repeats
  per rate are uneven and some rates may have n=1, which yields a mean with no
  interval rather than a bootstrap interval.
* The per-run k6 summaries are gone. The full sweep stores each run's summary
  export; the log carries only the three extracted numbers.
* Processor use was printed at two decimal places, so that column is rounded.

The stamp records all of this under `reconstructed`, and `merge_rq3.py` carries
the block through to the scored file, so a reader can tell a recovered sweep from
a completed one without reading this docstring. Re-run the proper merge when the
sweep finishes; it overwrites this with the complete, fully-stamped data.

Usage:
    python eval/runner/rq3_from_log.py --log eval/results/logs/rq3-sweep.log \
        --run rq3-20260826T074854Z-a5986c
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import provenance  # noqa: E402
from score import bootstrap_ci  # noqa: E402

EVAL_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = EVAL_ROOT / "results"

HEADER = re.compile(r"^\[(\d+)/(\d+)\]\s+rate=([\d.]+)\s+repeat=(\d+)")
RESULT = re.compile(
    r"p95 = ([\d.]+) ms, throughput = ([\d.]+) req/s, cpu = ([\d.]+) cores")


def parse(log: Path) -> tuple[list[dict[str, Any]], int]:
    """(observations, total planned). Only completed observations are returned."""
    observations: list[dict[str, Any]] = []
    pending: dict[str, Any] | None = None
    planned = 0

    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        if m := HEADER.match(line.strip()):
            planned = int(m.group(2))
            pending = {"rate": float(m.group(3)),
                       "rate_pct": float(m.group(3)) * 100,
                       "repeat": int(m.group(4)) - 1}
            continue
        if pending and (m := RESULT.search(line)):
            pending.update({
                "p95_ms": float(m.group(1)),
                "throughput_rps": float(m.group(2)),
                "cpu_cores": float(m.group(3)),
                "cpu_cores_precision": "2dp, recovered from log",
            })
            observations.append(pending)
            pending = None
    return observations, planned


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", type=Path, required=True)
    ap.add_argument("--run", required=True, help="rq3 run id to write into")
    ap.add_argument("--config", type=Path, default=EVAL_ROOT / "config.yaml")
    args = ap.parse_args()

    if not args.log.exists():
        raise SystemExit(f"No log at {args.log}")

    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    observations, planned = parse(args.log)
    if not observations:
        raise SystemExit(
            f"No completed observations in {args.log}. Nothing was measured yet, "
            f"so there is nothing to recover.")

    rng = np.random.default_rng(cfg["analysis"]["random_seed"])
    resamples = cfg["analysis"]["bootstrap_resamples"]
    level = cfg["analysis"]["confidence_level"]

    points = []
    for rate in cfg["rq3"]["sampling_rates"]:
        at_rate = [o for o in observations if abs(o["rate"] - rate) < 1e-9]
        point = {"rate": rate, "rate_pct": rate * 100, "failed_runs": 0,
                 "repeats_recovered": len(at_rate)}
        for key in ("p95_ms", "throughput_rps", "cpu_cores"):
            point[key] = bootstrap_ci([o[key] for o in at_rate], resamples,
                                      level, rng)
        points.append(point)

    out_dir = RESULTS_DIR / "raw" / args.run
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "run_id": args.run,
        "slo_ms": cfg["rq3"]["slo_ms"],
        "points": points,
        "observations": observations,
        "schedule_randomised": True,
        # The honesty block. merge_rq3.py carries this into the scored file.
        "reconstructed": {
            "from_log": str(args.log),
            "observations_recovered": len(observations),
            "observations_planned": planned,
            "complete": len(observations) == planned,
            "caveats": [
                "per-run k6 summary exports are not retained",
                "processor use rounded to 2 decimal places by the log format",
                "repeats per rate are uneven; a rate with n=1 has no interval",
            ],
        },
    }

    path = out_dir / "rq3.json"
    provenance.write_stamped(
        path, payload, provenance.stamp(cfg, cfg["cluster"].get("context")))

    print(f"Recovered {len(observations)} of {planned} observations")
    for p in points:
        n = p["repeats_recovered"]
        mean = (p["p95_ms"] or {}).get("mean")
        print(f"  rate {p['rate_pct']:5.0f}%  n={n}  "
              f"p95={'--' if mean is None else f'{mean:.0f} ms'}")
    print(f"\nWritten: {path}")
    if len(observations) != planned:
        print("\nPARTIAL. Re-run merge_rq3.py once the sweep finishes to replace "
              "this with the complete, fully-stamped results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
