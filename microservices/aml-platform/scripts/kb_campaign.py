#!/usr/bin/env python3
"""Run a KairosBench campaign against this application.

`rq2_obligation_demo.py` beside this file produces one fault by hand and is
what Figure 1 of the paper came from. This script is the general case: it
brings the stack up with the application's own experiment overlay and the
harness's fault overlay, then hands over to the harness, which applies the
whole fault taxonomy and writes one row group of the detection matrix.

    python scripts/kb_campaign.py --check          # preconditions only
    python scripts/kb_campaign.py                  # the regulatory matrix, ~2.6 h
    python scripts/kb_campaign.py --reps 1 --only F5
    python scripts/kb_campaign.py --analyse        # re-read existing runs
    python scripts/kb_campaign.py --down           # stop the stack afterwards

THE TWO OVERLAYS
----------------
`infrastructure/docker-compose.rq2.yml` belongs to this repository and
compresses the obligation window from 300 s to 30 s so a run takes minutes
rather than half an hour. The mechanism under test is unchanged; only the clock
is faster. Both values are recorded in every run's provenance and must be
reported with any number derived from it.

`kairosbench/faults/docker/aml-platform.override.yml` belongs to the harness.
It interposes Toxiproxy on the transaction-monitoring -> Postgres connection
and caps two services at one CPU. Both are in force in every phase of every
run, baseline included, so they are part of the measured baseline rather than
part of any fault.

WHY THE DATABASE IS THE TARGET OF F1 AND F2
-------------------------------------------
This application has no synchronous service-to-service hop on the ingestion
path: `evaluate` is one database transaction and the Kafka publication is
behind an outbox. The declared dependency on customer-kyc is never called at
runtime. A fault injected there reaches nothing, which is how the first
version of the fault mapping was found to be wrong.

Stdlib only, so it runs in any interpreter without installing anything.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HARNESS = Path(os.environ.get("KB_HOME", REPO.parent / "kairosbench"))
OVERLAY = HARNESS / "faults" / "docker" / "aml-platform.override.yml"

TM = "http://localhost:8081"
CM = "http://localhost:8080"
TOXIPROXY = "http://localhost:8474"

COMPOSE_FILES = [
    REPO / "infrastructure" / "docker-compose.yml",
    REPO / "infrastructure" / "docker-compose.rq2.yml",
]


def sh(*args: str, timeout: float = 120.0) -> tuple[int, str]:
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def compose(*args: str, timeout: float = 1800.0) -> tuple[int, str]:
    env = {**os.environ, "KB_FAULT_DIR": str(HARNESS / "faults" / "docker")}
    cmd = ["docker", "compose"]
    for f in [*COMPOSE_FILES, OVERLAY]:
        cmd += ["-f", str(f)]
    cmd += list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       cwd=str(REPO), env=env)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def http_ok(url: str, timeout: float = 5.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status < 300
    except Exception:
        return False


def preconditions() -> list[str]:
    problems: list[str] = []

    rc, _ = sh("docker", "version", "--format", "{{.Server.Version}}", timeout=30)
    if rc != 0:
        problems.append("the Docker daemon is not reachable")

    for f in COMPOSE_FILES:
        if not f.exists():
            problems.append(f"missing compose file: {f}")
    if not OVERLAY.exists():
        problems.append(f"harness overlay missing: {OVERLAY}; set KB_HOME")
    if not (HARNESS / "campaigns").is_dir():
        problems.append(f"harness not found at {HARNESS}; set KB_HOME")

    rc, out = sh("git", "-C", str(REPO), "status", "--porcelain",
                 "--untracked-files=no")
    modified = [line[3:] for line in out.splitlines() if "/src/" in line]
    if modified:
        problems.append("service code is modified relative to HEAD: "
                        + ", ".join(modified[:3])
                        + " -- commit, or pass --allow-dirty '<reason>'")
    return problems


def wait_healthy(timeout_s: float = 900.0) -> bool:
    """Both services up. The first run of the day builds three images first."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if http_ok(f"{TM}/actuator/health") and http_ok(f"{CM}/actuator/health"):
            return True
        print(f"  waiting for the stack ... {int(deadline - time.time())}s left",
              end="\r", flush=True)
        time.sleep(5)
    print()
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--campaign", default="regulatory-detection-matrix")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--analyse", action="store_true")
    ap.add_argument("--down", action="store_true", help="stop the stack and exit")
    ap.add_argument("--fresh", action="store_true",
                    help="recreate volumes first, so no obligation from an "
                         "earlier run is outstanding when the campaign starts")
    ap.add_argument("--reps", type=int, default=None)
    ap.add_argument("--only", default="")
    ap.add_argument("--into", default="")
    ap.add_argument("--allow-dirty", default="", metavar="REASON")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    kb = [sys.executable, "-m", "kairosbench.cli"]
    env = {**os.environ, "PYTHONPATH": str(HARNESS / "src")}

    if args.down:
        rc, out = compose("down")
        print(out.strip()[-400:])
        return rc

    if args.analyse:
        return subprocess.run(kb + ["analyse", args.campaign],
                              cwd=str(HARNESS), env=env).returncode

    print("preconditions")
    problems = [p for p in preconditions()
                if not (args.allow_dirty and p.startswith("service code"))]
    for p in problems:
        print(f"  FAIL {p}")
    if problems:
        print("\nnot starting.", file=sys.stderr)
        return 1
    print("  ok   docker, harness, overlays, working tree")
    if args.check:
        return 0

    if args.fresh:
        print("recreating the stack from empty volumes")
        compose("down", "-v", "--remove-orphans")

    print("bringing the stack up (first run builds three images, 10-20 min)")
    rc, out = compose("up", "-d")
    if rc != 0:
        print(out.strip()[-3000:], file=sys.stderr)
        return rc
    if not wait_healthy():
        print("the stack did not become healthy", file=sys.stderr)
        return 1
    print("  transaction-monitoring and case-management are up")
    if not http_ok(f"{TOXIPROXY}/proxies"):
        print("  ! Toxiproxy is not answering; F1 and F2 cannot be injected",
              file=sys.stderr)
        return 1

    cmd = kb + ["run", args.campaign, "--no-infra"]
    if args.reps is not None:
        cmd += ["--reps", str(args.reps)]
    if args.only:
        cmd += ["--only", args.only]
    if args.into:
        cmd += ["--into", args.into]
    if args.allow_dirty:
        cmd += ["--allow-dirty", args.allow_dirty]
    if args.dry_run:
        cmd += ["--dry-run"]
    print(f"$ {' '.join(cmd[2:])}\n")
    return subprocess.run(cmd, cwd=str(HARNESS), env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
