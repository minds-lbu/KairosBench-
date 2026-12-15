"""
Scenario specs → featurised training arrays.

Every sample comes from ``ai/device-sim/scenarios.generate`` (same trigger, same label as
the live loop) and is featurised by ``perception.features.featurize`` (the same function
serving uses). Nothing here re-implements either.
"""
from __future__ import annotations

from collections import Counter

import numpy as np

from ml import paths  # noqa: F401
from perception.features import Calibration, FeatureSpec, featurize, stack
from scenarios import ScenarioSpec, generate

LABELS = {"ADJUST": 0, "FLAG_FOR_COUNT": 1, "IGNORE": 2}
INPUT_KEYS = ("weight", "tof", "imu", "temp", "temp_present", "present", "context")

#: The training distribution: every confounder on, every modality on, noise randomised.
#: Validation and test use the same rates on disjoint seeds.
TRAIN_SCENARIO = {
    "shelves": 8, "duration_s": 3600.0, "modalities": "weight,tof,imu,temp",
    "discrepancy_rate": 0.01, "pick_rate": 0.03, "abandon_prob": 0.15,
    "bump_rate": 0.004, "drift_event_rate": 0.0008, "max_shrink_units": 4,
    "scan_delay_s": 4.0, "randomize": True,
    # Randomised so neither "how long it has been open" nor "how long an excursion lasts"
    # gives the label away (see ScenarioSpec.resolve_after_max_s).
    "resolve_after_s": 10.0, "resolve_after_max_s": 120.0, "drift_event_s": [60.0, 600.0],
}


def build(scenario: dict, history: int = 16, persist_scale_s: float = 10.0,
          cal: Calibration | None = None) -> dict[str, np.ndarray]:
    cal = cal or Calibration()
    spec = ScenarioSpec(**{**scenario, "history": history})
    fspec = FeatureSpec(history=history, persist_scale_s=persist_scale_s)
    feats, y, kinds = [], [], []
    for s in generate(spec):
        feats.append(featurize(s.frames, s.believed_units, s.persisted_s, cal, fspec))
        y.append(LABELS[s.label])
        kinds.append(s.kind)
    if not feats:
        raise ValueError(f"scenario produced no decisions: {scenario}")
    out = stack(feats)
    out["y"] = np.asarray(y, dtype=np.int64)
    out["kind"] = np.asarray(kinds)
    return out


def concat(parts: list[dict[str, np.ndarray]]) -> dict[str, np.ndarray]:
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}


def build_many(scenarios: list[dict], history: int = 16, persist_scale_s: float = 10.0) -> dict:
    return concat([build(s, history, persist_scale_s) for s in scenarios])


def kind_weights(kind: np.ndarray) -> np.ndarray:
    """Inverse-frequency weights per episode kind, mean 1. A drift excursion raises a
    decision every second for minutes; a pick raises four. Unweighted, the model would
    learn drift and nothing else."""
    counts = Counter(kind.tolist())
    w = np.asarray([1.0 / counts[k] for k in kind], dtype=np.float64)
    return (w / w.mean()).astype(np.float32)


def slice_batch(data: dict[str, np.ndarray], idx) -> dict[str, np.ndarray]:
    return {k: data[k][idx] for k in INPUT_KEYS}


def summary(data: dict[str, np.ndarray]) -> dict:
    inv = {v: k for k, v in LABELS.items()}
    return {
        "samples": int(len(data["y"])),
        "labels": {inv[int(k)]: int(v) for k, v in zip(*np.unique(data["y"], return_counts=True))},
        "kinds": {str(k): int(v) for k, v in zip(*np.unique(data["kind"], return_counts=True))},
    }
