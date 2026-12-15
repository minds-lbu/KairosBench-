"""
bench-mcp — measured benchmark campaigns (research plane). Used by the *bench* subagent.

The expensive, outward step of the research loop, so it is fenced:

  * ``start_b7`` refuses without ``confirm=true`` — Claude Code's permission prompt plus
    this flag are two separate confirmations for a multi-minute measured run;
  * a dirty tree is refused unless a reason is given, mirroring kb_campaign.py: the
    manifest then records the diff's SHA-256 so the run is reproducible from commit+diff;
  * an exclusive bench lock is held for the duration. experiments-mcp will not start
    training while it is held, and research Kubernetes Jobs are suspended (best effort,
    recorded in the manifest) — a sweep must never share a host with a measurement.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import uuid

from servers.common import REPO, bench_locked, git_provenance, lock_path, runs_dir

from mcp.server.mcpserver import MCPServer  # noqa: E402

ARMS = ("C0", "C1", "C2", "C3")
_procs: dict[str, subprocess.Popen] = {}


def _kubectl_suspend(suspend: bool) -> str:
    if shutil.which("kubectl") is None:
        return "kubectl not found — research Jobs not managed"
    patch = json.dumps({"spec": {"suspend": suspend}})
    r = subprocess.run(["kubectl", "-n", "research", "get", "jobs", "-l", "erp.research/kind=train", "-o", "name"],
                       capture_output=True, text=True, timeout=30)
    jobs = [j for j in r.stdout.split() if j]
    for j in jobs:
        subprocess.run(["kubectl", "-n", "research", "patch", j, "--type=merge", "-p", patch],
                       capture_output=True, timeout=30)
    return f"{'suspended' if suspend else 'resumed'} {len(jobs)} research job(s)"


def preflight() -> dict:
    docker = shutil.which("docker") is not None and subprocess.run(
        ["docker", "info"], capture_output=True, timeout=30).returncode == 0
    return {"git": git_provenance(), "docker_up": docker, "bench_lock": bench_locked(),
            "running": [k for k, p in _procs.items() if p.poll() is None]}


def acquire(manifest: dict) -> bool:
    try:
        fd = os.open(lock_path(), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w") as f:
        json.dump(manifest, f)
    return True


def release() -> None:
    try:
        lock_path().unlink()
    except FileNotFoundError:
        pass


def start_b7(arm: str, duration_s: int = 120, confirm: bool = False, allow_dirty_reason: str = "",
             launch: bool = True) -> dict:
    if arm not in ARMS:
        return {"started": False, "reason": f"arm must be one of {ARMS}"}
    if not confirm:
        return {"started": False, "reason": "measured campaign: pass confirm=true to start",
                "would_run": f"benchmarks/iot/b7_actuation.sh {arm} {duration_s}"}
    git = git_provenance()
    if git["dirty"] and not allow_dirty_reason:
        return {"started": False, "reason": "working tree is dirty; commit, or pass allow_dirty_reason",
                "git": git}
    run_id = f"b7-{arm}-{time.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:6]}"
    out = runs_dir() / "bench" / run_id
    manifest = {"holder": run_id, "arm": arm, "duration_s": duration_s, "git": git,
                "allow_dirty_reason": allow_dirty_reason or None, "started_at": time.time()}
    if not acquire(manifest):
        return {"started": False, "reason": "bench lock held", "lock": bench_locked()}
    out.mkdir(parents=True, exist_ok=True)
    manifest["k8s"] = _kubectl_suspend(True) if launch else "not launched"
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    if launch:
        log = open(out / "b7.log", "w")
        env = {**os.environ, "RESULTS": str(out)}
        _procs[run_id] = subprocess.Popen(["bash", "benchmarks/iot/b7_actuation.sh", arm, str(duration_s)],
                                          cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
    return {"started": True, "run": run_id, "out": str(out), "manifest": manifest}


def status(run_id: str) -> dict:
    out = runs_dir() / "bench" / run_id
    proc = _procs.get(run_id)
    if proc is not None and proc.poll() is None:
        return {"state": "running", "run": run_id}
    results = sorted(str(p) for p in out.glob("b7_*.json"))
    lock = bench_locked()
    if lock and lock.get("holder") == run_id:
        release()
        _kubectl_suspend(False)
    state = "done" if results else ("failed" if proc is not None else "unknown")
    tail = (out / "b7.log").read_text()[-1500:] if (out / "b7.log").exists() else ""
    return {"state": state, "run": run_id, "results": results, "log_tail": "" if results else tail}


def build() -> MCPServer:
    mcp = MCPServer("erp-bench", instructions=(
        "Run measured B7 campaigns (C0/C1/C2/C3) against the running stack. Every start needs "
        "confirm=true, holds an exclusive bench lock, and records commit + diff provenance. "
        "Follow docs/experiment-protocol.md: >=10 reps per arm, randomised order."))

    @mcp.tool()
    def bench_preflight() -> dict:
        """Git provenance, whether Docker is up, and whether the bench lock is held."""
        return preflight()

    @mcp.tool()
    def run_b7(arm: str, duration_s: int = 120, confirm: bool = False, allow_dirty_reason: str = "") -> dict:
        """Start one B7 repetition for an arm in the background. Refuses without confirm=true."""
        return start_b7(arm, duration_s, confirm, allow_dirty_reason)

    @mcp.tool()
    def bench_status(run: str) -> dict:
        """State of a B7 repetition; releases the bench lock when it has finished."""
        return status(run)

    return mcp


if __name__ == "__main__":
    build().run()
