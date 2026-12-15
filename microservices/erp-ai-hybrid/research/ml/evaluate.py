"""
Evaluation of an exported model on a featurised dataset.

Everything is computed with the numpy model — the artifact that ships — never with the
torch module it came from.

Reported, per the metrics staged in docs/design/metrics-addendum.md:
  * accuracy and macro-F1 against the oracle label, with the majority-class baseline
  * the C0 rule on the SAME samples (paired reference)
  * per episode kind (shrinkage / pick / drift / bump / noise)
  * dead-sensor degradation: the same samples with tof, imu, or both masked
  * the escalation curve: for each τ, escalation rate ε, accuracy on what C2 keeps, and
    how often C2 would have been right on what it escalated (the value of escalating)
"""
from __future__ import annotations

import numpy as np

from ml import paths  # noqa: F401
from ml.dataset import INPUT_KEYS, slice_batch
from perception.features import CONTEXT
from perception import codec
from perception.fusion import conflict
from perception.model import Output, ShelfFusionModel

DEAD = {"none": (), "tof": (1,), "imu": (2,), "tof+imu": (1, 2)}


def predict(model: ShelfFusionModel, data: dict, batch: int = 4096) -> Output:
    n = len(data["y"])
    parts = [model.forward(slice_batch(data, np.arange(i, min(i + batch, n)))) for i in range(0, n, batch)]
    return Output(*(np.concatenate([getattr(p, f) for p in parts]) for f in Output.__dataclass_fields__))


def c0_rule(data: dict, tolerance: float = 0.75, count_threshold: float = 3.0) -> np.ndarray:
    """iot-ingest's ToleranceRule on the latest weight divergence: inside tolerance →
    IGNORE, at or beyond the count threshold → FLAG_FOR_COUNT, otherwise ADJUST."""
    delta = np.abs(data["context"][:, CONTEXT.index("weight_div")])
    out = np.full(delta.shape, 0, dtype=np.int64)
    out[delta >= count_threshold] = 1
    out[delta <= tolerance] = 2
    return out


def macro_f1(y: np.ndarray, p: np.ndarray, n: int = 3) -> float:
    f1s = []
    for c in range(n):
        tp = np.sum((p == c) & (y == c))
        fp = np.sum((p == c) & (y != c))
        fn = np.sum((p != c) & (y == c))
        if tp + fp + fn == 0:
            continue
        f1s.append(2 * tp / (2 * tp + fp + fn))
    return float(np.mean(f1s)) if f1s else 0.0


def confusion(y: np.ndarray, p: np.ndarray, n: int = 3) -> list[list[int]]:
    m = np.zeros((n, n), dtype=int)
    np.add.at(m, (y, p), 1)
    return m.tolist()


def calibrate_conflict(model: ShelfFusionModel, data: dict, q: float = 0.99) -> float:
    """Empirical null for the conflict test: the q-quantile of max pairwise d² on samples
    where every modality is present and the model is right — i.e. where the experts
    evidently agree. Replaces the χ² assumption, which needs calibrated variances."""
    out = predict(model, data)
    full = out.present.min(axis=1) > 0
    right = out.probs.argmax(axis=1) == data["y"]
    sel = full & right
    if not sel.any():
        return float("inf")
    d2, _ = conflict(out.mu[sel], out.logvar[sel], out.present[sel], threshold=float("inf"))
    return float(np.quantile(d2, q))


def _masked(data: dict, cols: tuple[int, ...]) -> dict:
    d = {k: data[k] for k in (*INPUT_KEYS, "y", "kind")}
    if cols:
        present = d["present"].copy()
        present[:, list(cols)] = 0.0
        d["present"] = present
    return d


def report(model: ShelfFusionModel, data: dict,
           taus: tuple[float, ...] = (0.0, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99)) -> dict:
    y = data["y"]
    out = predict(model, data)
    pred = out.probs.argmax(axis=1)
    c0 = c0_rule(data)
    majority = float(np.max(np.bincount(y, minlength=3)) / len(y))

    per_kind = {}
    for k in np.unique(data["kind"]):
        m = data["kind"] == k
        per_kind[str(k)] = {"n": int(m.sum()), "accuracy": float(np.mean(pred[m] == y[m])),
                            "c0_accuracy": float(np.mean(c0[m] == y[m]))}

    dead = {}
    for name, cols in DEAD.items():
        p = predict(model, _masked(data, cols)).probs.argmax(axis=1)
        dead[name] = {"accuracy": float(np.mean(p == y)), "macro_f1": macro_f1(y, p)}

    threshold = float(model.config.get("conflict_threshold", float("inf")))
    _, conflicted = conflict(out.mu, out.logvar, out.present, threshold)
    pmax = out.probs.max(axis=1)
    curve = []
    for tau in taus:
        esc = conflicted | (pmax < tau)
        kept = ~esc
        curve.append({
            "tau": tau,
            "escalation_rate": float(esc.mean()),
            "accuracy_kept": float(np.mean(pred[kept] == y[kept])) if kept.any() else None,
            "c2_accuracy_on_escalated": float(np.mean(pred[esc] == y[esc])) if esc.any() else None,
        })

    # How many bytes does a decision need? Quantise the fused belief to each depth and
    # decide from what survives — the same codec the edge fusion agent puts on the wire.
    budget_curve = []
    for bits in (2, 3, 4, 6, 8, 16, codec.RAW):
        fused = np.stack([codec.decode(codec.encode(m, lv, bits))[0]
                          for m, lv in zip(out.fused_mu, out.fused_logvar)])
        p = model.head(fused, data["context"]).argmax(axis=1)
        budget_curve.append({"bits": bits, "wire_bytes": codec.wire_bytes(model.config["d"], bits),
                             "accuracy": float(np.mean(p == y)), "macro_f1": macro_f1(y, p)})

    return {
        "message_budget_curve": budget_curve,
        "samples": int(len(y)),
        "accuracy": float(np.mean(pred == y)),
        "macro_f1": macro_f1(y, pred),
        "majority_baseline": majority,
        "c0_accuracy": float(np.mean(c0 == y)),
        "c0_macro_f1": macro_f1(y, c0),
        "confusion": confusion(y, pred),
        "per_kind": per_kind,
        "dead_sensors": dead,
        "conflict_rate": float(conflicted.mean()),
        "escalation_curve": curve,
    }
