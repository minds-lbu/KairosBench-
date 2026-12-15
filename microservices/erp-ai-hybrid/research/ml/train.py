"""
Train one ShelfFusion configuration and export it.

Objective = kind-weighted cross-entropy on the fused posterior
          + β · KL(fused ‖ N(0, I))                 (variational information bottleneck)
          + λ · mean cross-entropy of each expert   (MVAE-style sub-sampling)

The best epoch is kept by validation macro-F1. The conflict threshold is calibrated on
validation data. The run directory receives:

  model.npz        the numpy-loadable artifact ai/perception-service serves
  model_card.json  config, data spec, metrics (val), budget, provenance
"""
from __future__ import annotations

import copy
import json
import subprocess
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

from ml import budget, dataset, evaluate
from ml.torch_model import ShelfFusion, export_params, to_torch
from perception.features import CONTEXT
from perception.model import ACTIONS, ShelfFusionModel

DEFAULT_MODEL = {
    "d": 16, "width": 32, "kernel": 5, "dilations": [1, 2, 4], "head_hidden": 32,
    "modalities": ["weight", "tof", "imu"], "actions": list(ACTIONS), "history": 16,
    "persist_scale_s": 10.0, "context": list(CONTEXT), "tau": 0.8,
}

DEFAULTS = {
    "seed": 0, "epochs": 20, "batch_size": 256, "lr": 3e-3, "beta": 1e-3, "aux": 0.5,
    "p_drop": 0.3, "temp_drop": 0.2, "conflict_quantile": 0.99,
}


def _git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              cwd=Path(__file__).parent, timeout=5).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _scenarios(spec) -> list[dict]:
    if spec is None:
        return [{**dataset.TRAIN_SCENARIO, "seed": s} for s in range(1, 9)]
    return spec if isinstance(spec, list) else [spec]


def train(cfg: dict, out_dir: str | Path) -> dict:
    cfg = {**DEFAULTS, **cfg}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(cfg["seed"])
    rng = np.random.default_rng(cfg["seed"])
    model_cfg = {**DEFAULT_MODEL, **cfg.get("model", {})}
    hist, scale = model_cfg["history"], model_cfg["persist_scale_s"]

    started = time.time()
    data = dataset.build_many(_scenarios(cfg.get("data")), hist, scale)
    val_specs = cfg.get("val_data") or [{**dataset.TRAIN_SCENARIO, "seed": s} for s in (101, 102)]
    val = dataset.build_many(_scenarios(val_specs), hist, scale)
    weights = torch.from_numpy(dataset.kind_weights(data["kind"]))
    y_all = torch.from_numpy(data["y"])
    inputs = to_torch(dataset.slice_batch(data, slice(None)))

    net = ShelfFusion(model_cfg)
    opt = torch.optim.Adam(net.parameters(), lr=cfg["lr"])
    best = (-1.0, None, -1)
    history = []
    n = len(data["y"])
    for epoch in range(cfg["epochs"]):
        net.train()
        order = torch.from_numpy(rng.permutation(n))
        total = 0.0
        for i in range(0, n, cfg["batch_size"]):
            idx = order[i:i + cfg["batch_size"]]
            b = {k: v[idx] for k, v in inputs.items()}
            logits, kl, mu, lv, present = net(b, p_drop=cfg["p_drop"], temp_drop=cfg["temp_drop"])
            w, y = weights[idx], y_all[idx]
            loss = (F.cross_entropy(logits, y, reduction="none") * w).mean() + cfg["beta"] * kl.mean()
            if cfg["aux"] > 0:
                aux = [(F.cross_entropy(lg, y, reduction="none") * w * m).sum() / m.sum().clamp(min=1)
                       for lg, m in net.expert_logits(mu, lv, present, b["context"])]
                loss = loss + cfg["aux"] * torch.stack(aux).mean()
            opt.zero_grad()
            loss.backward()
            opt.step()
            total += loss.item() * len(idx)

        net.eval()
        params, config = export_params(net, model_cfg)
        val_pred = evaluate.predict(ShelfFusionModel(params, config), val).probs.argmax(axis=1)
        f1 = evaluate.macro_f1(val["y"], val_pred)
        history.append({"epoch": epoch, "loss": total / n, "val_macro_f1": f1})
        if f1 > best[0]:
            best = (f1, copy.deepcopy(net.state_dict()), epoch)

    net.load_state_dict(best[1])
    net.eval()
    params, config = export_params(net, model_cfg)
    model = ShelfFusionModel(params, config)
    config["conflict_threshold"] = evaluate.calibrate_conflict(model, val, cfg["conflict_quantile"])
    model = ShelfFusionModel(params, config)
    model.save(out / "model.npz")

    card = {
        "config": config,
        "training": {k: v for k, v in cfg.items() if k not in ("data", "val_data")},
        "data": {"train": dataset.summary(data), "val": dataset.summary(val),
                 "train_scenarios": _scenarios(cfg.get("data")), "val_scenarios": _scenarios(val_specs)},
        "best_epoch": best[2],
        "history": history,
        "metrics": {"val": evaluate.report(model, val)},
        "budget": budget.of_config(config),
        "provenance": {"git_commit": _git_commit(), "torch": torch.__version__,
                       "seconds": round(time.time() - started, 1)},
    }
    (out / "model_card.json").write_text(json.dumps(card, indent=2, default=float))
    return {"version": config["version"], "out_dir": str(out), "metrics": card["metrics"]["val"]}
