"""
Resource budget of a ShelfFusion config — computed analytically from the architecture,
so it can gate a sweep before anything is trained.

Device envelopes are CONSERVATIVE PLANNING ASSUMPTIONS, not measurements. Replace them
with on-device numbers (TFLite Micro arena size, cycle counts) once the ESP32-S3 rig
exists, and say which one a reported figure is.

  esp32s3: ≤ 2 MB weights in flash, ≤ 256 KB tensor arena, ~20 MMAC/s int8 (ESP-NN)
  esp32c3: ≤ 1 MB weights in flash, ≤ 128 KB tensor arena, ~5 MMAC/s (no vector unit)
  pi4    : effectively unconstrained at this scale
"""
from __future__ import annotations

from ml import paths  # noqa: F401
from perception.model import CHANNELS

DEVICES = {
    "esp32s3": {"weights_bytes": 2 * 1024 * 1024, "arena_bytes": 256 * 1024, "macs_per_s": 20e6, "max_ms": 100},
    "esp32c3": {"weights_bytes": 1 * 1024 * 1024, "arena_bytes": 128 * 1024, "macs_per_s": 5e6, "max_ms": 100},
    "pi4": {"weights_bytes": 512 * 1024 * 1024, "arena_bytes": 256 * 1024 * 1024, "macs_per_s": 2e9, "max_ms": 100},
}


def of_config(cfg: dict) -> dict:
    d, w, k, hh, t = cfg["d"], cfg["width"], cfg["kernel"], cfg["head_hidden"], cfg["history"]
    n_actions = len(cfg["actions"])
    params = macs = 0
    peak_activation = 0
    for m in cfg["modalities"]:
        c = CHANNELS[m]
        for _ in cfg["dilations"]:
            params += w * c * k + w
            macs += t * w * c * k
            peak_activation = max(peak_activation, t * (c + w))   # input + output, int8
            c = w
        params += w * 2 * d + 2 * d
        macs += w * 2 * d
    params += 2 * 1 * 1 + 2                                        # FiLM
    macs += 2 * t
    ctx = len(cfg.get("context", [None] * 5))
    params += (d + ctx) * hh + hh + hh * n_actions + n_actions     # head
    macs += (d + ctx) * hh + hh * n_actions

    int8_bytes = params
    fits = {}
    for name, env in DEVICES.items():
        ms = macs / env["macs_per_s"] * 1000
        fits[name] = (int8_bytes <= env["weights_bytes"] and peak_activation <= env["arena_bytes"]
                      and ms <= env["max_ms"])
    return {
        "params": int(params),
        "int8_bytes": int(int8_bytes),
        "macs": int(macs),
        "peak_activation_bytes": int(peak_activation),
        "est_ms": {n: round(macs / e["macs_per_s"] * 1000, 3) for n, e in DEVICES.items()},
        "fits": fits,
        "assumptions": "conservative planning envelopes; see ml/budget.py",
    }
