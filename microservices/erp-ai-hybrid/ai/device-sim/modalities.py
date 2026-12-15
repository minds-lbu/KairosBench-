"""
Extra sensing modalities for the multimodal track (stdlib-only, no MQTT/FastAPI).

The weight-only simulator poses one question: is a missing unit a pick in flight or
shrinkage? That is a *temporal* question, and no second sensor changes it. This module
adds the confounders that a second and third modality CAN resolve, matching the Tier-2
sensors in docs/iot/hardware.md:

  * ``tof``  — VL53L0X fill level: a second, independent estimate of the same quantity
    as the load cell. It does not drift with temperature, but it is coarse and a hand in
    the bin occludes it.
  * ``imu``  — MPU6050 on the shelf: whether anything was *handled*. Reported as three
    per-envelope features (RMS and peak dynamic acceleration, RMS rotation rate) — what
    the node computes from its 100 Hz stream before publishing.
  * ``temp`` — ambient temperature, coupled to the load cell's thermal coefficient.

and two events that move the weight without moving the stock:

  * **bump**  — a forklift or a leaning person shakes the shelf: a transient load-cell
    offset plus vibration on the IMU (low crest factor, little rotation).
  * **drift excursion** — a slow, large load-cell excursion. Most are thermal (the
    temperature shows it); a fraction are mechanical creep (it does not).

The oracle needs no change: neither event touches ``physical_units`` or the ledger, so
``expected_action`` is IGNORE throughout — exactly the case a weight-only threshold
gets wrong once the excursion crosses the tolerance band.

**Paired-comparison property.** The suite owns its own RNG and never draws from the
fleet's. Enabling modalities therefore leaves the shrinkage/pick episode stream of a
seeded run untouched, so a weight-only run and a multimodal run stay paired.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from enum import Enum

from simulator import NoiseModel, Shelf

#: Load-cell thermal coefficient. Used to express a thermal excursion in °C.
THERMAL_G_PER_C = 2.0
AMBIENT_C = 20.0


class Modality(str, Enum):
    WEIGHT = "weight"
    TOF = "tof"
    IMU = "imu"
    TEMP = "temp"

    @classmethod
    def parse(cls, csv: str) -> frozenset["Modality"]:
        """``"tof,imu"`` → {WEIGHT, TOF, IMU}. Weight is always present: it is the stream
        the ERP's discrepancy detector reads, so it cannot be switched off."""
        names = {n.strip().lower() for n in (csv or "").split(",") if n.strip()}
        try:
            return frozenset({cls.WEIGHT, *(cls(n) for n in names)})
        except ValueError as e:
            raise ValueError(f"unknown modality in {csv!r}; expected some of "
                             f"{[m.value for m in cls]}") from e


class Disturbance(str, Enum):
    """What the shelf-mounted IMU feels during one envelope interval."""

    NONE = "none"
    HANDLING = "handling"
    VIBRATION = "vibration"


@dataclass(frozen=True)
class TofSpec:
    """Calibration of the fill-level sensor (the simulated twin of a registry entry)."""

    empty_mm: float = 300.0
    unit_height_mm: float = 12.0
    sd_mm: float = 4.0
    #: How long a hand stays in the bin when stock is lifted or put back.
    occlusion_s: float = 1.5

    def units_from_mm(self, mm: float) -> float:
        return (self.empty_mm - mm) / self.unit_height_mm

    def mm_for_units(self, units: float) -> float:
        return self.empty_mm - units * self.unit_height_mm


@dataclass(frozen=True)
class ImuSpec:
    still_rms_g: float = 0.004
    handling_rms_g: float = 0.12
    vibration_rms_g: float = 0.05
    still_gyro_dps: float = 0.3
    handling_gyro_dps: float = 8.0
    vibration_gyro_dps: float = 1.0
    #: How long a handling burst lasts after stock is lifted or placed.
    handling_s: float = 1.5


@dataclass(frozen=True)
class EventSpec:
    bump_s: float = 3.0
    bump_offset_g: float = 25.0
    bump_noise_sd_g: float = 6.0
    drift_event_s: float = 240.0
    #: When set, each excursion lasts U(drift_event_s, drift_event_s_max) — otherwise a
    #: fixed duration becomes a give-away feature.
    drift_event_s_max: float | None = None
    #: Excursion amplitude range (g); the sign is drawn per event.
    drift_event_g: tuple[float, float] = (20.0, 60.0)
    #: Share of excursions that are thermal (temperature tracks them); the rest are creep.
    thermal_fraction: float = 0.7


@dataclass
class _ShelfState:
    handled_at: float | None = None
    #: (start_s, signed amplitude_g)
    bump: tuple[float, float] | None = None
    #: (start_s, signed amplitude_g, thermal?, duration_s)
    drift: tuple[float, float, bool, float] | None = None


@dataclass
class SensorSuite:
    """Per-shelf state for the extra modalities and the confounder events."""

    modalities: frozenset[Modality] = frozenset({Modality.WEIGHT})
    tof: TofSpec = field(default_factory=TofSpec)
    imu: ImuSpec = field(default_factory=ImuSpec)
    events: EventSpec = field(default_factory=EventSpec)
    rng: random.Random = field(default_factory=lambda: random.Random(43))
    _state: dict[str, _ShelfState] = field(default_factory=dict)

    def _s(self, sku: str) -> _ShelfState:
        return self._state.setdefault(sku, _ShelfState())

    # ------------------------------------------------------------ events

    def handled(self, sku: str, t_s: float) -> None:
        """Stock was lifted from, or placed on, the shelf at ``t_s``."""
        self._s(sku).handled_at = t_s

    def _event_active(self, sku: str, t_s: float) -> bool:
        return self._bump_phase(sku, t_s) is not None or self._drift_phase(sku, t_s) is not None

    def maybe_bump(self, sku: str, rate: float, t_s: float) -> bool:
        if rate <= 0 or self._event_active(sku, t_s) or self.rng.random() >= rate:
            return False
        sign = 1.0 if self.rng.random() < 0.5 else -1.0
        self._s(sku).bump = (t_s, sign * self.events.bump_offset_g)
        return True

    def maybe_drift_event(self, sku: str, rate: float, t_s: float) -> bool:
        if rate <= 0 or self._event_active(sku, t_s) or self.rng.random() >= rate:
            return False
        lo, hi = self.events.drift_event_g
        amplitude = self.rng.uniform(lo, hi) * (1.0 if self.rng.random() < 0.5 else -1.0)
        thermal = self.rng.random() < self.events.thermal_fraction
        e = self.events
        duration = e.drift_event_s if e.drift_event_s_max is None else self.rng.uniform(e.drift_event_s, e.drift_event_s_max)
        self._s(sku).drift = (t_s, amplitude, thermal, duration)
        return True

    def _bump_phase(self, sku: str, t_s: float) -> float | None:
        b = self._s(sku).bump
        if b is None or not (0.0 <= t_s - b[0] < self.events.bump_s):
            return None
        return (t_s - b[0]) / self.events.bump_s

    def _drift_phase(self, sku: str, t_s: float) -> float | None:
        d = self._s(sku).drift
        if d is None or not (0.0 <= t_s - d[0] < d[3]):
            return None
        return (t_s - d[0]) / d[3]

    def drift_g(self, sku: str, t_s: float) -> tuple[float, bool]:
        """Current excursion offset (half-sine) and whether it is thermal."""
        phase = self._drift_phase(sku, t_s)
        if phase is None:
            return 0.0, False
        _, amplitude, thermal, _ = self._s(sku).drift  # type: ignore[misc]
        return amplitude * math.sin(math.pi * phase), thermal

    def weight_offset_g(self, sku: str, t_s: float) -> float:
        """Load-cell error added on top of the base noise model: excursion + bump."""
        offset, _ = self.drift_g(sku, t_s)
        phase = self._bump_phase(sku, t_s)
        if phase is not None:
            _, amplitude = self._s(sku).bump  # type: ignore[misc]
            offset += amplitude * (1.0 - phase)
            if self.events.bump_noise_sd_g > 0:
                offset += self.rng.gauss(0.0, self.events.bump_noise_sd_g)
        return offset

    def episode(self, sku: str, t_s: float) -> str:
        """Which confounder is active — for labelling analyses, never for decisions."""
        if self._drift_phase(sku, t_s) is not None:
            return "drift"
        if self._bump_phase(sku, t_s) is not None:
            return "bump"
        return "none"

    def disturbance(self, sku: str, t_s: float) -> Disturbance:
        s = self._s(sku)
        if s.handled_at is not None and 0.0 <= t_s - s.handled_at < self.imu.handling_s:
            return Disturbance.HANDLING
        if self._bump_phase(sku, t_s) is not None:
            return Disturbance.VIBRATION
        return Disturbance.NONE

    # ------------------------------------------------------------ readings

    def _tof_mm(self, shelf: Shelf, t_s: float) -> float:
        s = self._s(shelf.spec.sku)
        if s.handled_at is not None and 0.0 <= t_s - s.handled_at < self.tof.occlusion_s:
            return self.rng.uniform(40.0, 120.0)  # the hand, not the stock surface
        mm = self.tof.mm_for_units(shelf.physical_units)
        if self.tof.sd_mm > 0:
            mm += self.rng.gauss(0.0, self.tof.sd_mm)
        return min(max(mm, 20.0), 2000.0)

    def _imu(self, sku: str, t_s: float) -> tuple[float, float, float]:
        """(rms_g, peak_g, gyro_rms_dps). Gaussian noise has a crest factor near 3,
        handling is impulsive (higher), vibration is near-sinusoidal (lower)."""
        i, r = self.imu, self.rng
        kind = self.disturbance(sku, t_s)
        if kind is Disturbance.HANDLING:
            rms = abs(r.gauss(i.handling_rms_g, 0.3 * i.handling_rms_g))
            return rms, rms * r.uniform(2.8, 4.5), abs(r.gauss(i.handling_gyro_dps, 2.0))
        if kind is Disturbance.VIBRATION:
            rms = abs(r.gauss(i.vibration_rms_g, 0.3 * i.vibration_rms_g))
            return rms, rms * r.uniform(1.4, 2.0), abs(r.gauss(i.vibration_gyro_dps, 0.3))
        rms = abs(r.gauss(i.still_rms_g, 0.25 * i.still_rms_g))
        return rms, rms * r.uniform(2.4, 2.7), abs(r.gauss(i.still_gyro_dps, 0.1))

    def _temp_c(self, sku: str, t_s: float, noise: NoiseModel) -> float:
        """The base drift model is thermal by construction; an excursion is thermal
        only when flagged so — creep moves the load cell and leaves the air alone."""
        offset, thermal = self.drift_g(sku, t_s)
        thermal_g = noise.drift_g(t_s) + (offset if thermal else 0.0)
        return AMBIENT_C + thermal_g / THERMAL_G_PER_C + self.rng.gauss(0.0, 0.1)

    def readings(self, shelf: Shelf, t_s: float, noise: NoiseModel) -> list[dict]:
        """Protocol-v1 readings for every enabled modality except weight, which the
        caller already emits. Empty for a weight-only suite."""
        sku = shelf.spec.sku
        out: list[dict] = []
        if Modality.TOF in self.modalities:
            out.append({"stream": "tof_mm", "value": round(self._tof_mm(shelf, t_s), 1),
                        "unit": "mm", "quality": "ok"})
        if Modality.IMU in self.modalities:
            rms, peak, gyro = self._imu(sku, t_s)
            out += [
                {"stream": "imu_rms_g", "value": round(rms, 5), "unit": "g", "quality": "ok"},
                {"stream": "imu_peak_g", "value": round(peak, 5), "unit": "g", "quality": "ok"},
                {"stream": "gyro_rms_dps", "value": round(gyro, 3), "unit": "dps", "quality": "ok"},
            ]
        if Modality.TEMP in self.modalities:
            out.append({"stream": "temp_c", "value": round(self._temp_c(sku, t_s, noise), 2),
                        "unit": "C", "quality": "ok"})
        return out
