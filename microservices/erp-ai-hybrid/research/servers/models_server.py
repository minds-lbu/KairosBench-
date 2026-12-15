"""
models-mcp — model cards, budgets, evaluation, export and publishing (research plane).
Used by the *trainer* subagent.

``publish`` is the one step that changes what the system serves (it copies a run's
weights into ai/perception-service/model/), so it requires ``confirm=True`` and reports
what it would do otherwise.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from servers.common import REPO, runs_dir, safe_name

from mcp.server.mcpserver import MCPServer  # noqa: E402

from ml import budget as budget_mod  # noqa: E402
from ml import dataset, evaluate  # noqa: E402
from perception.model import ShelfFusionModel  # noqa: E402

SERVED = REPO / "ai" / "perception-service" / "model"


def _run_dir(run: str) -> Path:
    if run == "served":
        return SERVED
    d = runs_dir() / safe_name(run)
    if not (d / "model.npz").exists():
        raise ValueError(f"no model in run {run}")
    return d


def card(run: str) -> dict:
    c = json.loads((_run_dir(run) / "model_card.json").read_text())
    return {"config": c["config"], "metrics": c["metrics"], "budget": c["budget"],
            "data": c["data"], "provenance": c.get("provenance")}


def evaluate_run(run: str, seeds: list[int] | None = None, overrides: dict | None = None) -> dict:
    model = ShelfFusionModel.load(_run_dir(run) / "model.npz")
    scen = {**dataset.TRAIN_SCENARIO, **(overrides or {})}
    data = dataset.build_many([{**scen, "seed": s} for s in (seeds or [201, 202])],
                              model.config["history"], model.config["persist_scale_s"])
    return {"run": run, "version": model.config["version"], "seeds": seeds or [201, 202],
            **evaluate.report(model, data)}


def publish(run: str, confirm: bool = False) -> dict:
    src = _run_dir(run)
    current = json.loads((SERVED / "model_card.json").read_text())["config"]["version"] \
        if (SERVED / "model_card.json").exists() else None
    new = json.loads((src / "model_card.json").read_text())["config"]["version"]
    plan = {"from": str(src), "to": str(SERVED), "current_version": current, "new_version": new}
    if not confirm:
        return {"published": False, "would": plan,
                "note": "changes what perception-service serves; rebuild its image and re-run C2/C3 arms"}
    SERVED.mkdir(exist_ok=True)
    for f in ("model.npz", "model_card.json"):
        shutil.copy2(src / f, SERVED / f)
    return {"published": True, **plan}


def build() -> MCPServer:
    mcp = MCPServer("erp-models", instructions=(
        "Inspect, evaluate, size and publish C2 models, and export the on-device IMU model. "
        "Use run='served' for the model perception-service currently ships."))

    @mcp.tool()
    def model_card(run: str) -> dict:
        """Config, validation metrics, data summary, budget and provenance of a run."""
        return card(run)

    @mcp.tool()
    def budget(run: str | None = None, config: dict | None = None) -> dict:
        """Params, int8 bytes, MACs and fit against the ESP32-S3/C3 planning envelopes."""
        cfg = config if config else ShelfFusionModel.load(_run_dir(run or "served") / "model.npz").config
        return budget_mod.of_config(cfg)

    @mcp.tool()
    def evaluate_model(run: str, seeds: list[int] | None = None, overrides: dict | None = None) -> dict:
        """Accuracy, macro-F1, C0 on the same samples, per-kind, dead-sensor and escalation curves
        on held-out seeds (default 201, 202)."""
        return evaluate_run(run, seeds, overrides)

    @mcp.tool()
    def publish_model(run: str, confirm: bool = False) -> dict:
        """Copy a run's model into perception-service. Dry run unless confirm=true."""
        return publish(run, confirm)

    @mcp.tool()
    def export_imu_tflite(name: str, epochs: int = 8) -> dict:
        """Train the on-device IMU event classifier (Keras) and export full-int8 TFLite + C header."""
        from ml import imu_tf
        return imu_tf.build_and_export(runs_dir() / "imu" / safe_name(name), epochs=epochs)

    return mcp


if __name__ == "__main__":
    build().run()
