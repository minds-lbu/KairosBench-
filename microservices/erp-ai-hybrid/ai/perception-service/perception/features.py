"""
Raw protocol-v1 frames → model inputs. THE single feature definition.

Training (research/ml) and serving (this service) both call ``featurize``; there is no
second implementation to drift.

Design rule — **sensing is belief-free, belief enters at the decision.** The encoder
channels see only their own signal, relative to the start of the window, so a modality
encoder can run where the data is (on the ESP32 or the Pi) without knowing the ERP's
ledger. What the ERP believes enters only through the context vector, which the core
computes at decision time:

Encoder channels per frame:
  weight (1) : load-cell units − the window's first value   (shape of the change)
  tof    (1) : fill-level units − the window's first value, clipped
  imu    (3) : log-scaled RMS accel, peak accel, RMS rotation rate
  temp   (1) : (°C − 20) / 10 — FiLM-conditions the weight channel, not a modality

Context (5), computed against the belief:
  persisted  : how long the divergence has been open, in scan-window units (as C1 gets)
  weight_div : latest load-cell units − believed units
  tof_div    : latest fill-level units − believed units (0 when absent), clipped
  tof_present: 1 if a ToF stream is live
  temp_now   : latest normalised temperature (0 when absent)

A modality is *present* iff the latest frame carries it; earlier gaps are forward-filled
(edge triage and store-and-forward both leave holes). Absent modalities are zero-filled
AND masked — the mask is what removes them, so the fill value never matters.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

MODALITIES = ("weight", "tof", "imu")
CONTEXT = ("persisted", "weight_div", "tof_div", "tof_present", "temp_now")
IMU_STREAMS = ("imu_rms_g", "imu_peak_g", "gyro_rms_dps")
TOF_CLIP_UNITS = 8.0
PERSIST_CLIP = 6.0


@dataclass(frozen=True)
class Calibration:
    """Global calibration, mirroring iot-ingest's IOT_UNIT_MASS_G / IOT_TARE_G."""

    unit_mass_g: float = 48.0
    tare_g: float = 120.0
    tof_empty_mm: float = 300.0
    tof_unit_height_mm: float = 12.0

    def weight_units(self, grams):
        return (np.asarray(grams, dtype=np.float64) - self.tare_g) / self.unit_mass_g

    def tof_units(self, mm):
        return (self.tof_empty_mm - np.asarray(mm, dtype=np.float64)) / self.tof_unit_height_mm


@dataclass(frozen=True)
class FeatureSpec:
    history: int = 16
    #: The policy corpus's gate-scan window — persistence is expressed in these units.
    persist_scale_s: float = 10.0


@dataclass(frozen=True)
class Features:
    weight: np.ndarray        # (1, T)
    tof: np.ndarray           # (1, T)
    imu: np.ndarray           # (3, T)
    temp: np.ndarray          # (1, T)
    temp_present: float
    present: np.ndarray       # (3,) weight, tof, imu
    context: np.ndarray       # (5,) see CONTEXT


def _series(frames: list[dict], key: str) -> tuple[list[float], bool]:
    """Forward-filled values for ``key``; present iff the newest frame has it."""
    present = key in frames[-1]
    first = next((f[key] for f in frames if key in f), 0.0)
    out, last = [], first
    for f in frames:
        if key in f:
            last = f[key]
        out.append(float(last))
    return out, present


def _imu_scale(stream: str, v: float) -> float:
    if stream == "imu_rms_g":
        return float(np.log10(v + 1e-3) + 2.0)
    if stream == "imu_peak_g":
        return float(np.log10(v + 1e-3) + 1.5)
    return float(np.log10(v + 1e-2))


def window(frames: list[dict], history: int) -> list[dict]:
    """The last ``history`` frames, left-padded by repeating the oldest."""
    if not frames:
        raise ValueError("at least one frame is required")
    w = list(frames[-history:])
    return [w[0]] * (history - len(w)) + w


def encoder_inputs(frames: list[dict], cal: Calibration, history: int) -> dict[str, np.ndarray]:
    """The belief-free part: what a modality agent can compute on its own node."""
    w = window(frames, history)
    weight = cal.weight_units(_series(w, "weight")[0])
    tof_mm, tof_on = _series(w, "tof_mm")
    tof = np.clip(cal.tof_units(tof_mm) - cal.tof_units(tof_mm[0]), -TOF_CLIP_UNITS, TOF_CLIP_UNITS) \
        if tof_on else np.zeros(history)
    imu_on = all(s in w[-1] for s in IMU_STREAMS)
    imu = (np.stack([np.asarray([_imu_scale(s, v) for v in _series(w, s)[0]]) for s in IMU_STREAMS])
           if imu_on else np.zeros((3, history)))
    temps, temp_on = _series(w, "temp_c")
    temp = (np.asarray(temps) - 20.0) / 10.0 if temp_on else np.zeros(history)
    f32 = np.float32
    return {
        "weight": (weight - weight[0]).astype(f32)[None],
        "tof": tof.astype(f32)[None],
        "imu": imu.astype(f32),
        "temp": temp.astype(f32)[None],
        "temp_present": f32(temp_on),
        "present": np.asarray([1.0, float(tof_on), float(imu_on)], dtype=f32),
    }


def context(frames: list[dict], believed_units: float, persisted_s: float,
            cal: Calibration, spec: FeatureSpec) -> np.ndarray:
    """The belief-dependent part, computed at the core where the ledger lives."""
    latest = frames[-1]
    weight_div = float(cal.weight_units(latest["weight"])) - believed_units
    tof_on = "tof_mm" in latest
    tof_div = (float(np.clip(cal.tof_units(latest["tof_mm"]) - believed_units, -TOF_CLIP_UNITS, TOF_CLIP_UNITS))
               if tof_on else 0.0)
    temp_now = (latest["temp_c"] - 20.0) / 10.0 if "temp_c" in latest else 0.0
    persisted = min(max(persisted_s, 0.0) / spec.persist_scale_s, PERSIST_CLIP)
    return np.asarray([persisted, weight_div, tof_div, float(tof_on), temp_now], dtype=np.float32)


def featurize(frames: list[dict], believed_units: float, persisted_s: float,
              cal: Calibration, spec: FeatureSpec) -> Features:
    enc = encoder_inputs(frames, cal, spec.history)
    return Features(
        weight=enc["weight"], tof=enc["tof"], imu=enc["imu"], temp=enc["temp"],
        temp_present=float(enc["temp_present"]), present=enc["present"],
        context=context(frames, believed_units, persisted_s, cal, spec),
    )


def frames_from_observations(observed_units: list[float], cal: Calibration) -> list[dict]:
    """Rebuild weight-only frames from the observed-unit history iot-ingest sends with a
    decision request — the same history C1 sees. Used when the read model has nothing."""
    return [{"t": float(i), "weight": cal.tare_g + u * cal.unit_mass_g}
            for i, u in enumerate(observed_units)]


def stack(features: list[Features]) -> dict[str, np.ndarray]:
    """Batch along a new leading axis — the layout the model (numpy or torch) consumes."""
    return {
        "weight": np.stack([f.weight for f in features]),
        "tof": np.stack([f.tof for f in features]),
        "imu": np.stack([f.imu for f in features]),
        "temp": np.stack([f.temp for f in features]),
        "temp_present": np.asarray([[f.temp_present] for f in features], dtype=np.float32),
        "present": np.stack([f.present for f in features]),
        "context": np.stack([f.context for f in features]),
    }
