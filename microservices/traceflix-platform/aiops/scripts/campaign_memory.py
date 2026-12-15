#!/usr/bin/env python3
"""Park or restore the workloads the measured campaign does not need.

The TraceFlix campaign needs `on-demand-observability` (the mesh and its
telemetry backends), `chaos-mesh` (fault injection and the ground truth read from
it) and `devops-agent` (VictoriaMetrics, which serves C4's `mem_baseline_1h`).
Everything else on this cluster belongs to other projects and competes for the
same 24 GiB WSL2 allocation.

`park` scales the named namespaces to zero; `restore` puts every workload back to
the replica count recorded in the snapshot. Scaling to zero stops pods and
nothing else -- PersistentVolumeClaims, their data, ConfigMaps, Secrets and the
manifests themselves are untouched, so a restore is exact.

    python scripts/campaign_memory.py snapshot           # record current state
    python scripts/campaign_memory.py park aiops aml     # stop them
    python scripts/campaign_memory.py restore            # put them all back
    python scripts/campaign_memory.py status
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

# Run as `python scripts/campaign_memory.py`, which puts scripts/ on sys.path and
# not the package root, so the root has to be added before an aiops-level import.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from durability import atomic_write  # noqa: E402

SNAPSHOT = Path(__file__).resolve().parents[1] / "data" / "replica_snapshot.txt"
# Namespaces the campaign genuinely depends on. Never parked, whatever is asked.
PROTECTED = {"on-demand-observability", "chaos-mesh", "devops-agent",
             "kube-system", "kube-node-lease", "kube-public",
             "local-path-storage"}


def _kubectl(args: list[str]) -> str:
    r = subprocess.run(["kubectl", *args], capture_output=True, text=True,
                       check=False)
    return r.stdout


def snapshot() -> None:
    out = _kubectl(["get", "deploy,statefulset", "-A", "-o",
                    "jsonpath={range .items[*]}{.metadata.namespace} "
                    "{.kind} {.metadata.name} {.spec.replicas}{\"\\n\"}{end}"])
    lines = [l for l in out.splitlines() if l.strip()]
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    # Atomic: this is the only record of what the cluster looked like before the
    # campaign scaled it, and `restore` reads it back. A half-written snapshot
    # would restore half the workloads and report success.
    atomic_write(SNAPSHOT, "\n".join(lines) + "\n")
    print(f"[*] {len(lines)} workloads recorded -> {SNAPSHOT}")


def _entries():
    if not SNAPSHOT.exists():
        raise SystemExit(f"ABORT: no snapshot at {SNAPSHOT}; run `snapshot` first")
    for line in SNAPSHOT.read_text(encoding="utf8").splitlines():
        parts = line.split()
        if len(parts) == 4:
            ns, kind, name, reps = parts
            yield ns, kind.lower(), name, int(reps)


def park(namespaces: list[str]) -> None:
    bad = [n for n in namespaces if n in PROTECTED]
    if bad:
        # Refusing rather than warning: parking one of these stops collection
        # silently -- the recorder keeps running and writes windows whose
        # telemetry is missing rather than anomalous.
        raise SystemExit(f"ABORT: {bad} are required by the campaign")
    if not SNAPSHOT.exists():
        snapshot()
    n = 0
    for ns, kind, name, reps in _entries():
        if ns not in namespaces or reps == 0:
            continue
        _kubectl(["-n", ns, "scale", f"{kind}/{name}", "--replicas=0"])
        print(f"    parked {ns}/{name} (was {reps})")
        n += 1
    print(f"[*] {n} workloads parked; restore with "
          f"`python scripts/campaign_memory.py restore`")


def restore(namespaces: list[str] | None = None) -> None:
    n = 0
    for ns, kind, name, reps in _entries():
        if namespaces and ns not in namespaces:
            continue
        if reps == 0:
            continue
        _kubectl(["-n", ns, "scale", f"{kind}/{name}", f"--replicas={reps}"])
        print(f"    restored {ns}/{name} -> {reps}")
        n += 1
    print(f"[*] {n} workloads restored")


def status() -> None:
    out = _kubectl(["get", "pods", "-A", "--no-headers"])
    running: dict[str, int] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) > 3 and parts[3] == "Running":
            running[parts[0]] = running.get(parts[0], 0) + 1
    for ns, c in sorted(running.items(), key=lambda kv: -kv[1]):
        tag = "  <- campaign" if ns in PROTECTED else ""
        print(f"    {ns:26} {c:3} running{tag}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    rest = sys.argv[2:]
    {"snapshot": lambda: snapshot(),
     "park": lambda: park(rest),
     "restore": lambda: restore(rest or None),
     "status": lambda: status()}.get(cmd, status)()
