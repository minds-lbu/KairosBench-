"""Provenance stamping.

Every artifact this harness writes carries a stamp saying which commit, which
config, and which cluster produced it. A results file without a stamp is not a
result; `score.py` refuses to read one.

This exists because the repository previously contained figures whose origin
could not be determined from the repository itself.
"""
from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]

STAMP_KEY = "_provenance"


def _run(cmd: list[str], cwd: Path | None = None) -> str | None:
    """Run a command, returning stripped stdout or None if it fails."""
    try:
        out = subprocess.run(
            cmd,
            cwd=cwd or REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        return out.stdout.strip()
    except (subprocess.SubprocessError, OSError, FileNotFoundError):
        return None


def git_state() -> dict[str, Any]:
    """Commit SHA and whether the tree was dirty when this ran.

    A dirty tree is recorded, not rejected — but it means the artifact cannot be
    reproduced from the SHA alone, and score.py surfaces that in its output.
    """
    sha = _run(["git", "rev-parse", "HEAD"])
    status = _run(["git", "status", "--porcelain"])
    return {
        "commit": sha,
        "dirty": bool(status),
        "dirty_files": status.splitlines()[:20] if status else [],
        "branch": _run(["git", "rev-parse", "--abbrev-ref", "HEAD"]),
    }


def cluster_state(context: str | None = None) -> dict[str, Any]:
    """Node count, kubelet versions, and runtime, read from the live cluster."""
    args = ["kubectl", "get", "nodes", "-o", "json"]
    if context:
        args += ["--context", context]
    raw = _run(args)
    if not raw:
        return {"available": False}
    try:
        nodes = json.loads(raw).get("items", [])
    except json.JSONDecodeError:
        return {"available": False}

    return {
        "available": True,
        "node_count": len(nodes),
        "nodes": [
            {
                "name": n["metadata"]["name"],
                "kubelet": n["status"]["nodeInfo"]["kubeletVersion"],
                "runtime": n["status"]["nodeInfo"]["containerRuntimeVersion"],
                "os": n["status"]["nodeInfo"]["osImage"],
                "capacity_cpu": n["status"]["capacity"].get("cpu"),
                "capacity_memory": n["status"]["capacity"].get("memory"),
            }
            for n in nodes
        ],
    }


def config_hash(config: dict[str, Any]) -> str:
    """Stable hash of the experiment configuration."""
    blob = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def library_versions() -> dict[str, str]:
    versions = {"python": sys.version.split()[0], "platform": platform.platform()}
    for mod in ("numpy", "sklearn", "scipy", "matplotlib"):
        try:
            versions[mod] = __import__(mod).__version__
        except Exception:  # noqa: BLE001 - absence is itself the datum
            versions[mod] = "absent"
    return versions


def stamp(config: dict[str, Any], context: str | None = None) -> dict[str, Any]:
    """Build the provenance block embedded in every artifact."""
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git": git_state(),
        "cluster": cluster_state(context),
        "config_hash": config_hash(config),
        "libraries": library_versions(),
        "harness_version": "1.0.0",
    }


def write_stamped(path: Path, payload: dict[str, Any], provenance: dict[str, Any]) -> None:
    """Write a JSON artifact with its provenance attached."""
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = dict(payload)
    doc[STAMP_KEY] = provenance
    path.write_text(json.dumps(doc, indent=2, default=str), encoding="utf-8")


def read_stamped(path: Path) -> dict[str, Any]:
    """Read a JSON artifact, refusing anything without a provenance stamp."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    if STAMP_KEY not in doc:
        raise ValueError(
            f"{path} has no {STAMP_KEY} block. Every input to scoring must record "
            f"where it came from. Refusing to score an unattributed file."
        )
    return doc
