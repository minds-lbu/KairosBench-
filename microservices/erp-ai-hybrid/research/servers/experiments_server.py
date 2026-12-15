"""
experiments-mcp — sweeps and training runs (research plane). Used by the *trainer*.

Agents orchestrate, processes compute: ``start_training`` launches ``python -m ml.cli
train`` as a separate process and returns at once; ``run_status`` reads its outputs.
For cluster scale, ``render_k8s_jobs`` writes one Job per run (ml/sweep.py).

Refuses to start training while a measured campaign holds the bench lock.
"""
from __future__ import annotations

import json
import subprocess
import sys

from servers.common import RESEARCH, bench_locked, runs_dir, safe_name

from mcp.server.mcpserver import MCPServer  # noqa: E402

from ml import sweep  # noqa: E402

_procs: dict[str, subprocess.Popen] = {}


def start_training(run_name: str, config: dict) -> dict:
    lock = bench_locked()
    if lock:
        return {"started": False, "reason": "a measured campaign holds the bench lock", "lock": lock}
    name = safe_name(run_name)
    out = runs_dir() / name
    if (out / "model_card.json").exists():
        return {"started": False, "reason": f"run {name} already exists"}
    out.mkdir(parents=True, exist_ok=True)
    log = open(out / "train.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "ml.cli", "train", "--config-json", json.dumps(config),
                             "--out", str(out)], cwd=RESEARCH, stdout=log, stderr=subprocess.STDOUT)
    _procs[name] = proc
    return {"started": True, "run": name, "pid": proc.pid, "out": str(out)}


def run_status(run_name: str) -> dict:
    name = safe_name(run_name)
    out = runs_dir() / name
    card = out / "model_card.json"
    if card.exists():
        c = json.loads(card.read_text())
        m = c["metrics"]["val"]
        return {"state": "done", "run": name, "version": c["config"]["version"],
                "val": {k: m[k] for k in ("accuracy", "macro_f1", "c0_accuracy", "majority_baseline")},
                "dead_sensors": m["dead_sensors"], "budget": c["budget"]}
    proc = _procs.get(name)
    if proc is not None and proc.poll() is None:
        return {"state": "running", "run": name, "pid": proc.pid}
    if out.exists():
        tail = (out / "train.log").read_text()[-1500:] if (out / "train.log").exists() else ""
        return {"state": "failed" if proc is not None else "unknown", "run": name, "log_tail": tail}
    return {"state": "missing", "run": name}


def list_runs() -> dict:
    rows = []
    for d in sorted(p for p in runs_dir().iterdir() if p.is_dir() and (p / "model_card.json").exists()):
        c = json.loads((d / "model_card.json").read_text())
        m = c["metrics"]["val"]
        rows.append({"run": d.name, "version": c["config"]["version"], "accuracy": m["accuracy"],
                     "macro_f1": m["macro_f1"], "c0_accuracy": m["c0_accuracy"], "params": c["budget"]["params"]})
    return {"runs": rows}


def render_jobs(grid: dict, seeds: list[int], base: dict | None, image: str, namespace: str = "research") -> dict:
    runs = sweep.expand(grid, seeds, base or {})
    docs = sweep.k8s_jobs(runs, image=image, namespace=namespace)
    sweep_id = sweep.expand({"_": [json.dumps([grid, seeds, base], sort_keys=True)]}, [0])[0]["run_id"]
    path = sweep.write_manifests(docs, runs_dir() / "sweeps" / sweep_id / "jobs.yaml")
    return {"runs": len(runs), "manifest": str(path), "apply": f"kubectl apply -f {path}"}


def build() -> MCPServer:
    mcp = MCPServer("erp-experiments", instructions=(
        "Expand sweeps, launch and monitor training runs of the C2 model, or render them as "
        "Kubernetes Jobs. Training never starts while a measured benchmark holds the bench lock."))

    @mcp.tool()
    def expand_sweep(grid: dict, seeds: list[int], base: dict | None = None) -> dict:
        """Grid (dotted keys → values) × seeds → one run config each, with stable run ids."""
        runs = sweep.expand(grid, seeds, base or {})
        return {"runs": runs, "count": len(runs)}

    @mcp.tool()
    def render_k8s_jobs(grid: dict, seeds: list[int], image: str, base: dict | None = None,
                        namespace: str = "research") -> dict:
        """Write one Kubernetes Job per run to research/runs/sweeps/<id>/jobs.yaml."""
        return render_jobs(grid, seeds, base, image, namespace)

    @mcp.tool()
    def train(run_name: str, config: dict) -> dict:
        """Start a local training run in the background (see ml/train.py for config keys)."""
        return start_training(run_name, config)

    @mcp.tool()
    def status(run_name: str) -> dict:
        """State of a training run; metrics and budget once it is done."""
        return run_status(run_name)

    @mcp.tool()
    def runs() -> dict:
        """Every finished run with its headline validation metrics."""
        return list_runs()

    return mcp


if __name__ == "__main__":
    build().run()
