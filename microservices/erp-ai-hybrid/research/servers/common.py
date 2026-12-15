"""Shared plumbing for the research-plane MCP servers: paths, provenance, the bench lock."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

RESEARCH = Path(__file__).resolve().parents[1]
REPO = RESEARCH.parent
if str(RESEARCH) not in sys.path:
    sys.path.insert(0, str(RESEARCH))

import ml.paths  # noqa: E402,F401  (simulator + perception on sys.path)


def runs_dir() -> Path:
    """research/runs, overridable for tests."""
    p = Path(os.getenv("RESEARCH_RUNS_DIR", str(RESEARCH / "runs")))
    p.mkdir(parents=True, exist_ok=True)
    return p


def lock_path() -> Path:
    return runs_dir() / ".bench.lock"


def bench_locked() -> dict | None:
    """The bench lock's contents if a measured campaign holds it. Training refuses to
    start while it is held: a sweep on the same host contaminates the latencies a
    campaign is measuring."""
    p = lock_path()
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return {"holder": "unknown"}


def git_provenance() -> dict:
    """Commit, dirtiness and a SHA-256 of the diff — the same provenance kb_campaign.py
    records, so a run is reproducible from commit plus diff."""
    def git(*args):
        r = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, timeout=30)
        return r.stdout
    try:
        commit = git("rev-parse", "HEAD").strip() or None
        status = git("status", "--porcelain")
        diff = git("diff", "HEAD")
    except (OSError, subprocess.SubprocessError):
        return {"commit": None, "dirty": None, "diff_sha256": None}
    return {"commit": commit, "dirty": bool(status.strip()),
            "changed_files": len([line for line in status.splitlines() if line.strip()]),
            "diff_sha256": hashlib.sha256(diff.encode()).hexdigest() if diff else None}


def safe_name(name: str) -> str:
    keep = "".join(c for c in name if c.isalnum() or c in "-_.")
    if not keep or keep.startswith("."):
        raise ValueError(f"invalid name {name!r}")
    return keep
