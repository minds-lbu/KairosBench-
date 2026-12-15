"""
Sweeps: a grid × seeds → one run config each; run locally or render as Kubernetes Jobs.

Agents orchestrate, Jobs compute: the trainer agent calls ``expand`` and ``k8s_jobs``
through experiments-mcp; the cluster does the work. Agent count never grows with the
sweep.

Measurement isolation: research Jobs run in their own namespace and carry the label
``erp.research/kind=train`` so bench-mcp can suspend them (``spec.suspend``) for the
duration of a measured campaign — otherwise a sweep contaminates the latencies it is
supposed to explain.
"""
from __future__ import annotations

import copy
import hashlib
import itertools
import json
from pathlib import Path


def _set(cfg: dict, dotted: str, value) -> None:
    node = cfg
    *parents, leaf = dotted.split(".")
    for p in parents:
        node = node.setdefault(p, {})
    node[leaf] = value


def expand(grid: dict[str, list], seeds: list[int], base: dict | None = None) -> list[dict]:
    keys = sorted(grid)
    runs = []
    for combo in itertools.product(*(grid[k] for k in keys)):
        for seed in seeds:
            cfg = copy.deepcopy(base or {})
            for k, v in zip(keys, combo):
                _set(cfg, k, v)
            cfg["seed"] = seed
            cfg["run_id"] = hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:10]
            runs.append(cfg)
    return runs


def run_local(runs: list[dict], out_root: str | Path) -> list[dict]:
    from ml.train import train  # torch import only when actually training

    results = []
    for r in runs:
        res = train({k: v for k, v in r.items() if k != "run_id"}, Path(out_root) / r["run_id"])
        results.append({"run_id": r["run_id"], **res})
    return results


def k8s_jobs(runs: list[dict], image: str, namespace: str = "research",
             pvc: str = "research-runs") -> list[dict]:
    docs = []
    for r in runs:
        body = {k: v for k, v in r.items() if k != "run_id"}
        docs.append({
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {"name": f"train-{r['run_id']}", "namespace": namespace,
                         "labels": {"erp.research/kind": "train", "erp.research/run": r["run_id"]}},
            "spec": {
                "backoffLimit": 0,
                "ttlSecondsAfterFinished": 86400,
                "template": {"spec": {
                    "restartPolicy": "Never",
                    "containers": [{
                        "name": "trainer",
                        "image": image,
                        "command": ["python", "-m", "ml.cli", "train", "--config-json", json.dumps(body),
                                    "--out", f"/runs/{r['run_id']}"],
                        "resources": {"requests": {"cpu": "500m", "memory": "512Mi"},
                                      "limits": {"cpu": "1", "memory": "1Gi"}},
                        "volumeMounts": [{"name": "runs", "mountPath": "/runs"}],
                    }],
                    "volumes": [{"name": "runs", "persistentVolumeClaim": {"claimName": pvc}}],
                }},
            },
        })
    return docs


def write_manifests(docs: list[dict], path: str | Path) -> Path:
    """JSON documents are valid YAML; joining with --- keeps kubectl apply -f happy
    without a YAML dependency."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n---\n".join(json.dumps(d, indent=2) for d in docs) + "\n")
    return p
