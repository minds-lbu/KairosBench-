#!/usr/bin/env python3
"""Run a KairosBench campaign against this application.

ERP runs on Docker Compose, so a campaign needs the stack up with the harness's
fault overlay merged in, the observability backends reachable, and a decision
recorded about the working tree. This script does those and hands over to the
harness.

    python scripts/kb_campaign.py --check          # preconditions only
    python scripts/kb_campaign.py                  # the transactional matrix
    python scripts/kb_campaign.py --analyse        # re-read existing runs
    python scripts/kb_campaign.py --down           # stop the stack afterwards

WHAT IT MEASURES, AND WHAT IT CANNOT
------------------------------------
The transactional profile inherits latency and error from the interactive one,
and both are instrumented here. Its own correctness indicators --
`erp_saga_compensated_total`, `erp_saga_committed_total`,
`erp_inventory_reserved_units` -- are not emitted by any service, so the
harness skips them and records that it did. A campaign run today fills the
latency and error columns of the transactional row group and leaves the
context-specific column unmeasured. That is the honest half of the row, and
the half that is missing is the one this application exists to provide.

THE WORKING TREE
----------------
The harness refuses to start when tracked service code is modified, because
the commit it would record no longer describes what runs. If you are mid-way
through instrumenting a service, pass a reason:

    python scripts/kb_campaign.py --allow-dirty "saga counters, in progress"

The diff is then written next to the results and its hash recorded, so the run
remains reproducible from commit plus diff. Prefer committing first.

Stdlib only, so it runs in any interpreter without installing anything.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HARNESS = Path(os.environ.get("KB_HOME", REPO.parent / "kairosbench"))
OVERLAY = HARNESS / "faults" / "docker" / "erp-ai-hybrid.override.yml"

GATEWAY = "http://localhost:8080"
PROM = "http://localhost:9090"
TOXIPROXY = "http://localhost:8474"

# Ports the campaign needs free before the stack comes up.
PORTS = [8080, 8085, 8474, 9090, 3200, 3000]


def sh(*args: str, timeout: float = 120.0, cwd: Path | None = None) -> tuple[int, str]:
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                       cwd=str(cwd) if cwd else None)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def compose(*args: str, timeout: float = 1800.0) -> tuple[int, str]:
    env = {**os.environ, "KB_FAULT_DIR": str(HARNESS / "faults" / "docker")}
    cmd = ["docker", "compose",
           "-f", str(REPO / "docker-compose.yml"),
           "-f", str(OVERLAY), *args]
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

    if not OVERLAY.exists():
        problems.append(f"harness overlay missing: {OVERLAY}; set KB_HOME")
    if not (HARNESS / "campaigns").is_dir():
        problems.append(f"harness not found at {HARNESS}; set KB_HOME")

    rc, out = sh("git", "-C", str(REPO), "status", "--porcelain",
                 "--untracked-files=no")
    modified = [line[3:] for line in out.splitlines() if "/src/" in line]
    if modified:
        problems.append(
            "service code is modified relative to HEAD, so the commit does not "
            "describe what would run: " + ", ".join(modified[:3])
            + (f" (+{len(modified) - 3} more)" if len(modified) > 3 else "")
            + " -- commit, or pass --allow-dirty '<reason>'")

    return problems


def wait_healthy(timeout_s: float = 600.0) -> bool:
    """The gateway answering is the signal that the saga path is up."""
    deadline = time.time() + timeout_s
    last = ""
    while time.time() < deadline:
        if http_ok(f"{GATEWAY}/actuator/health") and http_ok(f"{PROM}/-/ready"):
            return True
        remaining = int(deadline - time.time())
        line = f"  waiting for the stack ... {remaining}s left"
        if line != last:
            print(line, end="\r", flush=True)
            last = line
        time.sleep(5)
    print()
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--campaign", default="transactional-detection-matrix")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--analyse", action="store_true")
    ap.add_argument("--down", action="store_true",
                    help="stop the stack and exit")
    ap.add_argument("--build", action="store_true",
                    help="rebuild images first, so what runs matches the tree")
    ap.add_argument("--reps", type=int, default=None)
    ap.add_argument("--only", default="")
    ap.add_argument("--into", default="")
    ap.add_argument("--allow-dirty", default="", metavar="REASON")
    ap.add_argument("--failure-mode", choices=["fail_open", "fail_closed"],
                    default=None,
                    help="the circuit breaker in front of the model tier. It is "
                         "a campaign-level FACTOR, not a fault: setting it "
                         "recreates llm-gateway before the run and it is never "
                         "changed inside one. Run the AI-fault campaign once "
                         "per setting and report F7 from both.")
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
    print("  ok   docker, harness, overlay, working tree")
    if args.check:
        return 0

    if args.build:
        print("building images (this takes a while; what runs then matches the tree)")
        rc, out = compose("build")
        if rc != 0:
            print(out.strip()[-3000:], file=sys.stderr)
            return rc

    if args.failure_mode:
        print(f"circuit breaker: AI_FAILURE_MODE={args.failure_mode} "
              "(recreating llm-gateway)")
        os.environ["AI_FAILURE_MODE"] = args.failure_mode
        rc, out = compose("up", "-d", "--force-recreate", "llm-gateway")
        if rc != 0:
            print(out.strip()[-2000:], file=sys.stderr)
            return rc

    print("bringing the stack up with the harness overlay")
    rc, out = compose("up", "-d")
    if rc != 0:
        print(out.strip()[-3000:], file=sys.stderr)
        return rc
    if not wait_healthy():
        print("the stack did not become healthy", file=sys.stderr)
        return 1
    print("  gateway and Prometheus are up")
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
