"""
devicesim-mcp — labelled data from the simulator + oracle (research plane).

Used by the *data* subagent. Wraps ai/device-sim/scenarios.py (the generator) and
research/ml/dataset.py (featurisation). Nothing here touches a running stack.
"""
from __future__ import annotations

import numpy as np

from servers.common import runs_dir, safe_name

from mcp.server.mcpserver import MCPServer  # noqa: E402

from ml import dataset  # noqa: E402
from scenarios import ScenarioSpec, generate  # noqa: E402

PRESETS = {
    # The training distribution: all confounders, all modalities, randomised noise.
    "train": dict(dataset.TRAIN_SCENARIO),
    # Weight-only — the dead-sensor ablation as a dataset.
    "weight_only": {**dataset.TRAIN_SCENARIO, "modalities": "weight"},
    # Harder: more and longer drift excursions, more bumps.
    "hard_confounders": {**dataset.TRAIN_SCENARIO, "bump_rate": 0.01, "drift_event_rate": 0.002,
                         "drift_event_s": [120.0, 900.0]},
    # Episode mix only (no drift/bump) — what the live device-sim emits by default.
    "live_default": {**dataset.TRAIN_SCENARIO, "bump_rate": 0.0, "drift_event_rate": 0.0,
                     "modalities": "weight"},
}


def resolve(preset: str | None, overrides: dict | None) -> dict:
    if preset and preset not in PRESETS:
        raise ValueError(f"unknown preset {preset}; choose from {sorted(PRESETS)}")
    return {**(PRESETS[preset] if preset else PRESETS["train"]), **(overrides or {})}


def sample_decisions(preset: str = "train", seed: int = 1, n: int = 5, overrides: dict | None = None) -> dict:
    spec = ScenarioSpec(**{**resolve(preset, overrides), "seed": seed, "duration_s": 1800.0})
    out = []
    for s in generate(spec):
        d = s.to_dict()
        d["frames"] = d["frames"][-3:]
        out.append(d)
        if len(out) >= n:
            break
    return {"preset": preset, "seed": seed, "samples": out}


def generate_dataset(name: str, preset: str = "train", seeds: list[int] | None = None, history: int = 16,
                     overrides: dict | None = None) -> dict:
    scen = resolve(preset, overrides)
    seeds = seeds or [1, 2]
    data = dataset.build_many([{**scen, "seed": s} for s in seeds], history)
    path = runs_dir() / "datasets" / f"{safe_name(name)}.npz"
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, **data)
    return {"path": str(path), "seeds": seeds, "scenario": scen, **dataset.summary(data)}


def build() -> MCPServer:
    mcp = MCPServer("erp-devicesim", instructions=(
        "Generate labelled decision data from the device simulator and its ground-truth oracle. "
        "Labels are what the live scorer uses; samples are raised exactly when iot-ingest would."))

    @mcp.tool()
    def list_scenarios() -> dict:
        """The named scenario presets and their parameters."""
        return {"presets": PRESETS}

    @mcp.tool()
    def sample(preset: str = "train", seed: int = 1, n: int = 5, overrides: dict | None = None) -> dict:
        """A few raw decision samples (last 3 frames each) — to inspect what a scenario produces."""
        return sample_decisions(preset, seed, n, overrides)

    @mcp.tool()
    def make_dataset(name: str, preset: str = "train", seeds: list[int] | None = None, history: int = 16,
                     overrides: dict | None = None) -> dict:
        """Featurise a scenario over the given seeds and save it under research/runs/datasets."""
        return generate_dataset(name, preset, seeds, history, overrides)

    return mcp


if __name__ == "__main__":
    build().run()
