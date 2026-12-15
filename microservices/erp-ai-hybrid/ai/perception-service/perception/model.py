"""
Numpy inference for the exported ShelfFusion model (research/ml trains it in torch).

Architecture — kept deliberately small so it fits an ESP32-S3 at int8:

  per modality m ∈ {weight, tof, imu}:
      dilated 1-D conv stack (ReLU) → mean over time → Linear → (mu_m, logvar_m) ∈ R^d
  temperature FiLM on the weight channel (1×1 conv → γ, β per time step), gated by
      whether a temperature stream is present
  Gaussian product of experts over present modalities (+ N(0, I) prior)
  head: [fused mu, context] → Linear → ReLU → Linear → softmax over ACTIONS
        (context = persistence and each sensor's divergence from belief; see features.py)

Parameter names match the torch state_dict exactly, so export is a plain key copy and
torch↔numpy parity is testable (research/ml/tests/test_parity.py).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from perception.features import CONTEXT
from perception.fusion import poe

ACTIONS = ("ADJUST", "FLAG_FOR_COUNT", "IGNORE")
CHANNELS = {"weight": 1, "tof": 1, "imu": 3}
LOGVAR_CLAMP = 6.0

DEFAULT_CONFIG = {
    "d": 16, "width": 32, "kernel": 5, "dilations": [1, 2, 4], "head_hidden": 32,
    "modalities": ["weight", "tof", "imu"], "actions": list(ACTIONS), "history": 16,
    "persist_scale_s": 10.0, "context": list(CONTEXT), "conflict_threshold": 50.0, "tau": 0.8,
    "version": "untrained",
}


@dataclass(frozen=True)
class Output:
    probs: np.ndarray         # (B, A)
    mu: np.ndarray            # (B, M, d) per-modality posteriors
    logvar: np.ndarray        # (B, M, d)
    present: np.ndarray       # (B, M)
    fused_mu: np.ndarray      # (B, d)
    fused_logvar: np.ndarray  # (B, d)


def _conv1d(x: np.ndarray, w: np.ndarray, b: np.ndarray, dilation: int) -> np.ndarray:
    """'same' dilated conv: x (B, C, T), w (O, C, K) → (B, O, T)."""
    k = w.shape[2]
    pad = dilation * (k - 1) // 2
    xp = np.pad(x, ((0, 0), (0, 0), (pad, pad)))
    t = x.shape[2]
    out = np.zeros((x.shape[0], w.shape[0], t), dtype=np.float64)
    for i in range(k):
        out += np.einsum("oc,bct->bot", w[:, :, i], xp[:, :, i * dilation: i * dilation + t])
    return out + b[None, :, None]


def _relu(x: np.ndarray) -> np.ndarray:
    return np.maximum(x, 0.0)


def _softmax(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - x.max(axis=1, keepdims=True))
    return e / e.sum(axis=1, keepdims=True)


class ShelfFusionModel:
    def __init__(self, params: dict[str, np.ndarray], config: dict):
        self.params = {k: np.asarray(v, dtype=np.float64) for k, v in params.items()}
        self.config = dict(config)

    # ------------------------------------------------------------ persistence

    @classmethod
    def load(cls, path: str | Path) -> "ShelfFusionModel":
        with np.load(path, allow_pickle=False) as z:
            config = json.loads(str(z["__config__"]))
            params = {k: z[k] for k in z.files if k != "__config__"}
        return cls(params, config)

    def save(self, path: str | Path) -> None:
        np.savez(path, __config__=np.asarray(json.dumps(self.config)),
                 **{k: v.astype(np.float32) for k, v in self.params.items()})

    def param_count(self) -> int:
        return int(sum(v.size for v in self.params.values()))

    # ------------------------------------------------------------ inference

    def _encode(self, m: str, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        p, h = self.params, x
        for i, dil in enumerate(self.config["dilations"]):
            idx = 2 * i
            h = _relu(_conv1d(h, p[f"enc.{m}.convs.{idx}.weight"], p[f"enc.{m}.convs.{idx}.bias"], dil))
        h = h.mean(axis=2)
        out = h @ p[f"enc.{m}.out.weight"].T + p[f"enc.{m}.out.bias"]
        d = self.config["d"]
        return out[:, :d], np.clip(out[:, d:], -LOGVAR_CLAMP, LOGVAR_CLAMP)

    def encode(self, batch: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
        """Belief-free half: per-modality posteriors (B, M, d). This is what a modality
        agent can run on its own node — it needs no ledger (features.encoder_inputs)."""
        p, cfg = self.params, self.config
        if batch["weight"].shape[-1] != cfg["history"]:
            raise ValueError(f"model expects history {cfg['history']}, got {batch['weight'].shape[-1]}")
        weight = batch["weight"].astype(np.float64)
        gb = _conv1d(batch["temp"].astype(np.float64), p["film.weight"], p["film.bias"], 1)
        gate = np.asarray(batch["temp_present"], dtype=np.float64).reshape(-1, 1, 1)
        weight = weight + gate * (weight * gb[:, 0:1] + gb[:, 1:2])
        inputs = {"weight": weight, "tof": batch["tof"], "imu": batch["imu"]}
        mus, lvs = zip(*(self._encode(m, inputs[m].astype(np.float64)) for m in cfg["modalities"]))
        return np.stack(mus, axis=1), np.stack(lvs, axis=1)

    def head(self, fused_mu: np.ndarray, context: np.ndarray) -> np.ndarray:
        """The decision: fused code + belief context → action probabilities (B, A)."""
        p = self.params
        h = np.concatenate([fused_mu, np.asarray(context, dtype=np.float64)], axis=1)
        h = _relu(h @ p["head.0.weight"].T + p["head.0.bias"])
        return _softmax(h @ p["head.2.weight"].T + p["head.2.bias"])

    def classify(self, mu: np.ndarray, logvar: np.ndarray, present: np.ndarray,
                 context: np.ndarray) -> Output:
        """Core-side half: fuse per-modality posteriors (from anywhere) and decide."""
        present = np.asarray(present, dtype=np.float64)
        fused_mu, fused_lv = poe(mu, logvar, present)
        return Output(self.head(fused_mu, context), mu, logvar, present, fused_mu, fused_lv)

    def forward(self, batch: dict[str, np.ndarray]) -> Output:
        mu, lv = self.encode(batch)
        return self.classify(mu, lv, batch["present"], batch["context"])


def random_params(seed: int = 0, **overrides) -> tuple[dict[str, np.ndarray], dict]:
    """A randomly initialised parameter set with the exported layout — for tests and for
    the untrained placeholder. Shapes mirror research/ml's torch module."""
    cfg = {**DEFAULT_CONFIG, **overrides}
    rng = np.random.default_rng(seed)
    d, w, k, hh = cfg["d"], cfg["width"], cfg["kernel"], cfg["head_hidden"]
    params: dict[str, np.ndarray] = {}
    for m in cfg["modalities"]:
        c = CHANNELS[m]
        for i, _ in enumerate(cfg["dilations"]):
            params[f"enc.{m}.convs.{2 * i}.weight"] = rng.normal(0, 0.3, (w, c, k))
            params[f"enc.{m}.convs.{2 * i}.bias"] = rng.normal(0, 0.1, (w,))
            c = w
        params[f"enc.{m}.out.weight"] = rng.normal(0, 0.2, (2 * d, w))
        params[f"enc.{m}.out.bias"] = rng.normal(0, 0.1, (2 * d,))
    params["film.weight"] = rng.normal(0, 0.1, (2, 1, 1))
    params["film.bias"] = rng.normal(0, 0.1, (2,))
    params["head.0.weight"] = rng.normal(0, 0.3, (hh, d + len(cfg["context"])))
    params["head.0.bias"] = rng.normal(0, 0.1, (hh,))
    params["head.2.weight"] = rng.normal(0, 0.3, (len(cfg["actions"]), hh))
    params["head.2.bias"] = rng.normal(0, 0.1, (len(cfg["actions"]),))
    return params, cfg
