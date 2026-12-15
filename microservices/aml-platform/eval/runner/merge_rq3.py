"""Attach an RQ3 sweep to a scored run so the third panel can be drawn.

Kept separate from score.py because RQ1/RQ2 and RQ3 are different experiments:
the fault-injection run and the sampling sweep are collected hours apart and
either can exist without the other. plot_fig5.py draws an explicit "no data"
panel when RQ3 is absent, so merging is optional, never required.

The merge records which RQ3 run was attached and refuses to attach one collected
from a different commit unless --allow-mismatch is given: pairing panels from
different builds of the platform inside one figure would make the figure
describe a system that never existed.

Usage:
    python eval/runner/merge_rq3.py --rq3 rq3-20260805T... --into latest
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import provenance  # noqa: E402
from score import _HARNESS_ONLY_PREFIXES, _HARNESS_ONLY_SUFFIXES  # noqa: E402

EVAL_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = EVAL_ROOT / "results"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rq3", required=True, help="RQ3 run id under results/raw/")
    ap.add_argument("--into", default="latest", help="Scored run id, or 'latest'")
    ap.add_argument("--allow-mismatch", action="store_true",
                    help="Attach even if the two runs are from different commits.")
    args = ap.parse_args()

    rq3_path = RESULTS_DIR / "raw" / args.rq3 / "rq3.json"
    if not rq3_path.exists():
        raise SystemExit(f"No RQ3 results at {rq3_path}")

    scored_dir = RESULTS_DIR / "scored"
    if args.into == "latest":
        files = sorted(scored_dir.glob("*.json"))
        if not files:
            raise SystemExit(f"No scored runs in {scored_dir}. Run score.py first.")
        scored_path = files[-1]
    else:
        scored_path = scored_dir / f"{args.into}.json"
        if not scored_path.exists():
            raise SystemExit(f"No scored run at {scored_path}")

    rq3 = provenance.read_stamped(rq3_path)
    scored = provenance.read_stamped(scored_path)

    rq3_commit = rq3[provenance.STAMP_KEY]["git"]["commit"]
    scored_commit = scored["source_run_provenance"]["git"]["commit"]
    # Commits that touch only the harness (eval/, papers, docs) leave the
    # platform under test unchanged, so the two runs measured the same build.
    harness_diff = None
    if rq3_commit != scored_commit:
        changed = subprocess.run(["git", "diff", "--name-only", scored_commit, rq3_commit],
                                 capture_output=True, text=True, check=True).stdout.split()
        if not [p for p in changed if not p.startswith(_HARNESS_ONLY_PREFIXES)
                and not p.endswith(_HARNESS_ONLY_SUFFIXES)]:
            harness_diff = changed
    if rq3_commit != scored_commit and harness_diff is None and not args.allow_mismatch:
        raise SystemExit(
            f"Commit mismatch.\n"
            f"  RQ1/RQ2 run: {scored_commit}\n"
            f"  RQ3 run    : {rq3_commit}\n"
            "These measure different builds of the platform. Combining them in "
            "one figure would describe a system that never existed. Re-run one "
            "of them, or pass --allow-mismatch and disclose it in the caption."
        )

    # How the sweep went, as distinct from what it found. The caption reports
    # this, so it has to survive the merge: `points` alone cannot distinguish a
    # sweep that ran clean from one that lost runs or retried its way through
    # them, and both are things a reader is entitled to weigh.
    obs = rq3.get("observations") or []
    recorded = len(obs)
    sweep = {
        "observations_recorded": recorded,
        "observations_planned": rq3.get("planned_observations") or recorded,
        "rates": len(rq3["points"]),
        "failed_runs": sum(int(p.get("failed_runs") or 0) for p in rq3["points"]),
        "k6_retries": sum(int(o.get("k6_retries") or 0) for o in obs),
    }

    scored["rq3_trace_overhead"] = {
        "run_id": rq3["run_id"],
        "points": rq3["points"],
        "schedule_randomised": rq3.get("schedule_randomised", False),
        "commit_matches_rq1_rq2": rq3_commit == scored_commit,
        "platform_build_matches_rq1_rq2": rq3_commit == scored_commit or harness_diff is not None,
        "harness_only_diff": harness_diff,
        # Carried through, not dropped: a sweep recovered from a log rather than
        # completed is weaker evidence, and the caption has to be able to say so.
        # Without this the scored file looked identical either way.
        "reconstructed": rq3.get("reconstructed"),
        "sweep": sweep,
    }
    scored["slo_ms"] = rq3["slo_ms"]

    provenance.write_stamped(
        scored_path, scored,
        provenance.stamp({"merged_rq3": rq3["run_id"], "into": scored["run_id"]}),
    )
    print(f"Attached RQ3 run {rq3['run_id']} to {scored_path.name}")
    if rq3_commit != scored_commit and harness_diff is not None:
        print(f"Commits differ only in harness files ({len(harness_diff)}); same platform build.")
    elif rq3_commit != scored_commit:
        print("WARNING: commits differ; this must be disclosed in the caption.")
    print(f"Next: python eval/runner/plot_fig5.py --run {scored['run_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
