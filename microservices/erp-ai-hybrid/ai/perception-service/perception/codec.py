"""
The belief codec — how a fused Gaussian belief travels from the edge to the core.

``MSG_BUDGET_BYTES`` is the research knob "how many bytes does a decision need?". The
codec turns a byte budget into a quantisation depth for the 2·d values of (mu, logvar):
symmetric, per-vector scale (two fp16 scales on the wire), 2 to 16 bits per value, or
float32 when unbudgeted. research/ml/evaluate.py runs the same codec offline to trace
accuracy against bytes; the edge fusion agent runs it live.

The JSON form carries the integer codes, not floats, so what crosses the link is what
the budget allows. ``wire_bytes`` is the size of the equivalent packed binary encoding —
the number reported, independent of JSON overhead.
"""
from __future__ import annotations

import numpy as np

MIN_BITS, MAX_BITS, RAW = 2, 16, 32


def bits_for_budget(budget_bytes: int | None, values: int) -> int:
    if budget_bytes is None:
        return RAW
    return int(min(MAX_BITS, max(MIN_BITS, (budget_bytes * 8) // values)))


def wire_bytes(d: int, bits: int) -> int:
    values = 2 * d
    if bits == RAW:
        return values * 4
    return (values * bits + 7) // 8 + 4


def _quantise(x: np.ndarray, bits: int) -> tuple[list[int], float]:
    qmax = 2 ** (bits - 1) - 1
    scale = float(np.abs(x).max()) / qmax if np.abs(x).max() > 0 else 1.0
    scale = float(np.float16(scale)) or 1.0                     # what fp16 on the wire can hold
    return np.clip(np.round(x / scale), -qmax, qmax).astype(int).tolist(), scale


def encode(mu, logvar, bits: int) -> dict:
    if not (bits == RAW or MIN_BITS <= bits <= MAX_BITS):
        raise ValueError(f"bits must be {MIN_BITS}..{MAX_BITS} or {RAW}")
    mu, logvar = np.asarray(mu, dtype=np.float64), np.asarray(logvar, dtype=np.float64)
    if bits == RAW:
        return {"bits": RAW, "mu": mu.astype(np.float32).tolist(), "logvar": logvar.astype(np.float32).tolist()}
    qm, sm = _quantise(mu, bits)
    ql, sl = _quantise(logvar, bits)
    return {"bits": bits, "mu_q": qm, "mu_scale": sm, "logvar_q": ql, "logvar_scale": sl}


def decode(msg: dict) -> tuple[np.ndarray, np.ndarray]:
    if int(msg["bits"]) == RAW:
        return np.asarray(msg["mu"], dtype=np.float64), np.asarray(msg["logvar"], dtype=np.float64)
    return (np.asarray(msg["mu_q"], dtype=np.float64) * float(msg["mu_scale"]),
            np.asarray(msg["logvar_q"], dtype=np.float64) * float(msg["logvar_scale"]))
