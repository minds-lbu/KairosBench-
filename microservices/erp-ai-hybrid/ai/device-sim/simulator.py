"""
device-sim domain — the controlled telemetry source (stdlib-only, no MQTT/FastAPI).

Mirrors the role ``ai/mock-llm`` plays for the AI layer: a calibrated, deterministic
model that isolates the *architectural* effect from device-hardware noise. The physical
ESP32 rig (docs/iot/hardware.md) emits the same protocol-v1 envelopes, so nothing
downstream can distinguish simulated from real telemetry.

The model deliberately reproduces the sensing design in docs/iot/hardware.md:

  * ``ledger_units``   — authoritative RFID movement count. This is what the ERP believes.
  * ``physical_units`` — what is actually on the shelf. This is TRUTH.
  * weight             — a *noisy, drifting* estimate of ``physical_units``.

A discrepancy is injected by removing stock **without scanning it out** (shrinkage), so
ledger and physical diverge. Thermal drift is modelled and deliberately NOT filtered out:
it is what makes "is this shrinkage or is this the sensor?" a genuine judgement rather
than a comparison, and therefore what gives Class C1 something to contribute over C0.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum

SCHEMA_VERSION = 1
FW_VERSION = "sim-1.0.0"


class Action(str, Enum):
    """The three resolutions available to both C0 (rule) and C1 (AI)."""

    ADJUST = "ADJUST"
    FLAG_FOR_COUNT = "FLAG_FOR_COUNT"
    IGNORE = "IGNORE"


@dataclass(frozen=True)
class ShelfSpec:
    """Calibration constants — the simulated twin of devices/registry/calibration/*.yaml."""

    sku: str
    device_id: str
    unit_mass_g: float
    tare_g: float = 120.0
    #: Measured SD of unit mass across items. Sets the physical floor on how small a
    #: discrepancy is detectable at all; report it in the paper.
    unit_mass_sd_g: float = 0.4
    site: str = "hq"
    zone: str = "wh1"


@dataclass(frozen=True)
class NoiseModel:
    """Load-cell error: slow thermal drift (deterministic in t) plus white noise."""

    sd_g: float = 1.2
    drift_amplitude_g: float = 4.0
    drift_period_s: float = 900.0

    def drift_g(self, t_s: float) -> float:
        if self.drift_period_s <= 0:
            return 0.0
        return self.drift_amplitude_g * math.sin(2 * math.pi * t_s / self.drift_period_s)

    def sample_g(self, t_s: float, rng: random.Random) -> float:
        return self.drift_g(t_s) + rng.gauss(0.0, self.sd_g)


@dataclass
class Shelf:
    """One physical shelf: truth, ledger, and a monotonic sequence number."""

    spec: ShelfSpec
    physical_units: int
    ledger_units: int
    seq: int = 0
    #: Units lifted off the shelf but not yet passed over the RFID gate — a pick in
    #: flight. See :pyattr:`shrinkage` for why this exists.
    pending_units: int = 0
    pending_since_s: float | None = None

    @classmethod
    def stocked(cls, spec: ShelfSpec, units: int) -> "Shelf":
        """A shelf where belief and truth agree — the state every run starts from."""
        return cls(spec=spec, physical_units=units, ledger_units=units)

    def pick(self, units: int, scanned: bool = True) -> None:
        """
        Remove ``units``. ``scanned=False`` is the discrepancy-injection primitive:
        stock physically leaves but no movement is recorded, so the ERP's belief
        silently becomes wrong. On the physical rig this is literally "take an item
        off the shelf without passing it over the RFID gate".
        """
        if units <= 0:
            raise ValueError("pick units must be positive")
        self.physical_units -= units
        if scanned:
            self.ledger_units -= units

    def replenish(self, units: int, scanned: bool = True) -> None:
        if units <= 0:
            raise ValueError("replenish units must be positive")
        self.physical_units += units
        if scanned:
            self.ledger_units += units

    def begin_pick(self, units: int, t_s: float) -> None:
        """
        A picker lifts stock off the shelf. It has physically left, but the RFID gate
        has not seen it yet, so the ledger is briefly — and *correctly* — stale.

        This is the case that makes C0 unsolvable in principle. An instantaneous
        weight reading during a pick in flight is indistinguishable from shrinkage:
        both show stock missing that the ledger still counts. A fixed threshold must
        either adjust (wrong: the scan lands a second later and the correction is
        double-counted) or ignore (wrong when it really is shrinkage). Only temporal
        context — the reading history and the scan window from the policy corpus —
        separates them, which is exactly what C1 has and C0 does not.
        """
        if units <= 0:
            raise ValueError("pick units must be positive")
        self.physical_units -= units
        self.pending_units += units
        self.pending_since_s = t_s

    def complete_pick(self) -> None:
        """The gate scans the picked units; belief catches up with truth."""
        self.ledger_units -= self.pending_units
        self.pending_units = 0
        self.pending_since_s = None

    def abandon_pick(self) -> None:
        """The picker puts the stock back without scanning; nothing ever left."""
        self.physical_units += self.pending_units
        self.pending_units = 0
        self.pending_since_s = None

    @property
    def unscanned_delta(self) -> int:
        """Truth minus belief, in whole units — what any observer could in principle
        infer. Includes picks in flight, so it is NOT the ground-truth label."""
        return self.physical_units - self.ledger_units

    @property
    def shrinkage(self) -> int:
        """
        The divergence that will NOT resolve itself: raw delta minus the picks that are
        merely in flight. This is the ground-truth label the oracle scores against —
        knowable to the simulator, and to no decision path.
        """
        return self.unscanned_delta + self.pending_units

    def weight_g(self, t_s: float, noise: NoiseModel, rng: random.Random) -> float:
        """What the load cell reads right now: tare + mass + drift + noise."""
        mass = sum(
            rng.gauss(self.spec.unit_mass_g, self.spec.unit_mass_sd_g)
            for _ in range(max(self.physical_units, 0))
        )
        return self.spec.tare_g + mass + noise.sample_g(t_s, rng)

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq


def observed_units(weight_g: float, spec: ShelfSpec) -> float:
    """Invert the calibration: grams → fractional unit count. Never rounds — the
    fractional part is the signal the tolerance decision reasons about."""
    if spec.unit_mass_g <= 0:
        raise ValueError("unit_mass_g must be positive")
    return (weight_g - spec.tare_g) / spec.unit_mass_g


def envelope(
    shelf: Shelf,
    weight_g: float,
    *,
    traceparent: str,
    sent_at: datetime | None = None,
    samples: int = 9,
    temp_c: float | None = None,
    extra_readings: list[dict] | None = None,
) -> dict:
    """Build a protocol-v1 envelope (docs/iot/device-protocol.md §1).

    ``extra_readings`` carries the multimodal streams (``modalities.SensorSuite``). They
    follow the weight reading, so a consumer that only reads ``weight`` is unaffected."""
    ts = (sent_at or datetime.now(timezone.utc)).isoformat().replace("+00:00", "Z")
    readings = [
        {
            "stream": "weight",
            "value": round(weight_g, 2),
            "unit": "g",
            "quality": "ok",
            "samples": samples,
        }
    ]
    if temp_c is not None:
        readings.append(
            {"stream": "temp_c", "value": round(temp_c, 2), "unit": "C", "quality": "ok"}
        )
    if extra_readings:
        readings.extend(extra_readings)
    return {
        "schema_version": SCHEMA_VERSION,
        "device_id": shelf.spec.device_id,
        "fw_version": FW_VERSION,
        "site": shelf.spec.site,
        "zone": shelf.spec.zone,
        "sku": shelf.spec.sku,
        "seq": shelf.next_seq(),
        "sent_at": ts,
        "traceparent": traceparent,
        "readings": readings,
    }


def topic_for(shelf: Shelf, stream: str = "weight") -> str:
    s = shelf.spec
    return f"erp/{s.site}/{s.zone}/{s.device_id}/{stream}"


@dataclass
class Fleet:
    """A set of shelves plus the shared noise model and RNG. Seeded → reproducible."""

    shelves: dict[str, Shelf] = field(default_factory=dict)
    noise: NoiseModel = field(default_factory=NoiseModel)
    rng: random.Random = field(default_factory=lambda: random.Random(42))

    def add(self, shelf: Shelf) -> Shelf:
        self.shelves[shelf.spec.sku] = shelf
        return shelf

    def get(self, sku: str) -> Shelf:
        if sku not in self.shelves:
            raise KeyError(sku)
        return self.shelves[sku]

    def continue_sequences(self, previous: "Fleet") -> "Fleet":
        """
        Carry each device's ``seq`` over from ``previous`` (same SKU), keeping everything
        else fresh. The protocol makes seq strictly monotonic per device across reboots;
        a fleet rebuilt between repetitions is the same devices, so restarting at 0 would
        get every envelope dropped downstream as an already-seen duplicate.
        """
        for sku, shelf in self.shelves.items():
            if sku in previous.shelves:
                shelf.seq = max(shelf.seq, previous.shelves[sku].seq)
        return self

    def maybe_inject(self, shelf: Shelf, rate: float, max_units: int = 2) -> int:
        """
        With probability ``rate``, shrink the shelf by 1..max_units unscanned units.
        Returns the number of units removed (0 if nothing happened). Driven by the
        seeded RNG so an entire run is reproducible from ``IOT_SEED``.

        Never injects onto a shelf that is *already* diverged or mid-pick: each
        discrepancy is a discrete episode running from injection to resolution, so
        every scored decision has exactly one unambiguous ground-truth label.
        Overlapping episodes would make the label depend on arrival timing.
        """
        if shelf.shrinkage != 0 or shelf.pending_units != 0:
            return 0
        if rate <= 0 or shelf.physical_units <= 0 or self.rng.random() >= rate:
            return 0
        units = self.rng.randint(1, max(1, min(max_units, shelf.physical_units)))
        shelf.pick(units, scanned=False)
        return units

    def maybe_pick(self, shelf: Shelf, rate: float, t_s: float) -> int:
        """Start a legitimate pick with probability ``rate`` — the confounder."""
        if shelf.shrinkage != 0 or shelf.pending_units != 0:
            return 0
        if rate <= 0 or shelf.physical_units <= 0 or self.rng.random() >= rate:
            return 0
        shelf.begin_pick(1, t_s)
        return 1

    def settle_picks(self, t_s: float, scan_delay_s: float) -> int:
        """Complete any pick whose gate scan is now due. Returns how many settled."""
        settled = 0
        for shelf in self.shelves.values():
            if shelf.pending_units and shelf.pending_since_s is not None:
                if t_s - shelf.pending_since_s >= scan_delay_s:
                    shelf.complete_pick()
                    settled += 1
        return settled

    def tick(
        self,
        t_s: float,
        *,
        traceparent: str,
        discrepancy_rate: float = 0.0,
        pick_rate: float = 0.0,
        scan_delay_s: float = 4.0,
    ) -> list[dict]:
        """One sampling round across the fleet → one envelope per shelf."""
        self.settle_picks(t_s, scan_delay_s)
        out = []
        for shelf in self.shelves.values():
            if self.maybe_inject(shelf, discrepancy_rate) == 0:
                self.maybe_pick(shelf, pick_rate, t_s)
            out.append(
                envelope(shelf, shelf.weight_g(t_s, self.noise, self.rng), traceparent=traceparent)
            )
        return out


def default_fleet(seed: int = 42, shelves: int = 2, units: int = 12) -> Fleet:
    """
    The seeded default fleet. SKUs are in the 9xx partition **on purpose**: Class C
    mutates stock, and the Class-A saga must never read stock that Class C writes
    (docs/iot/README.md §6, baseline contamination).
    """
    fleet = Fleet(rng=random.Random(seed))
    for i in range(shelves):
        sku = f"SKU-9{i:02d}"
        fleet.add(
            Shelf.stocked(
                ShelfSpec(sku=sku, device_id=f"shelf-a{i + 1}", unit_mass_g=48.0), units
            )
        )
    return fleet
