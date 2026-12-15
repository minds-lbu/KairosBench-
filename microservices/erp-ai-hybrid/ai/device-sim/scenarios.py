"""
Labelled-dataset generator for the multimodal track (stdlib-only).

The oracle already knows the correct resolution of every discrepancy. This module turns
that into training data for Class C2 (the small multimodal model) without a broker,
a clock or a container: it replays the live loop in simulated time and emits one
``Sample`` every time iot-ingest would raise a decision.

Faithfulness rules — each is what makes a C2 trained here comparable with C0/C1:

  * **Same trigger.** A sample is emitted exactly when ``DetectDiscrepancy`` would raise
    one: |observed − believed| above the detection floor, with ``persisted_s`` measured
    from the moment the divergence opened.
  * **Same label.** ``oracle.expected_action`` — the label the live scorer uses.
  * **Same physics.** ``simulator.Shelf`` and ``modalities.SensorSuite``, unchanged.
  * **Closed loop.** A real deployment corrects the book; so does this generator, after
    ``resolve_after_s``, the way a correct decider would. Without it an episode would
    run forever and swamp the dataset with one label.

Frames are raw readings (grams, millimetres, g, °C), not features. Feature extraction
lives in ``ai/perception-service/perception/features.py`` and is shared by training
and serving, so the two can never drift apart.
"""
from __future__ import annotations

import random
from collections import deque
from dataclasses import asdict, dataclass
from typing import Iterator

from modalities import EventSpec, Modality, SensorSuite, TofSpec
from oracle import expected_action
from simulator import NoiseModel, Shelf, ShelfSpec, observed_units


@dataclass(frozen=True)
class ScenarioSpec:
    seed: int = 0
    shelves: int = 4
    start_units: int = 12
    duration_s: float = 1800.0
    #: Envelope cadence per shelf. Match the deployment: IOT_RATE=2 over 2 shelves = 1 s.
    dt_s: float = 1.0
    #: Per-frame, per-shelf event probabilities.
    discrepancy_rate: float = 0.01
    pick_rate: float = 0.02
    abandon_prob: float = 0.15
    bump_rate: float = 0.0
    drift_event_rate: float = 0.0
    scan_delay_s: float = 4.0
    max_shrink_units: int = 2
    #: Mirrors iot-ingest IOT_DETECTION_FLOOR_UNITS.
    detection_floor_units: float = 0.4
    history: int = 16
    #: The correct decider corrects the book this long after a shrinkage episode opens.
    #: With ``resolve_after_max_s`` set it is drawn per episode from U(min, max): a FIXED
    #: delay leaks the label, because "open longer than the delay" then means "not shrinkage".
    resolve_after_s: float = 20.0
    resolve_after_max_s: float | None = None
    #: Drift-excursion duration range; None keeps modalities.EventSpec's fixed default.
    drift_event_s: tuple[float, float] | None = None
    modalities: str = "weight"
    #: Per-shelf domain randomisation of sensor noise — what makes a sim-trained model
    #: survive contact with a real load cell.
    randomize: bool = True
    unit_mass_g: float = 48.0
    tare_g: float = 120.0

    def __post_init__(self) -> None:
        if self.dt_s <= 0:
            raise ValueError("dt_s must be positive")
        if self.history < 1:
            raise ValueError("history must be at least 1")
        if self.shelves < 1:
            raise ValueError("shelves must be at least 1")
        if self.duration_s <= 0:
            raise ValueError("duration_s must be positive")


@dataclass(frozen=True)
class Sample:
    """One decision the ERP would have raised, with its ground-truth label."""

    sku: str
    t: float
    frames: list
    believed_units: int
    observed_units: float
    persisted_s: float
    label: str
    #: shrinkage | pick | drift | bump | noise — for per-case analysis, never an input.
    kind: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class _Lane:
    """One shelf and everything the generator tracks about it."""

    shelf: Shelf
    noise: NoiseModel
    suite: SensorSuite
    phase_s: float
    history: deque
    pick_abandons: bool = False
    shrink_since: float | None = None
    shrink_resolve_s: float = 0.0
    open_since: float | None = None


def _lane(i: int, spec: ScenarioSpec, rng: random.Random) -> _Lane:
    sku = f"SKU-9{i:02d}"
    shelf_spec = ShelfSpec(sku=sku, device_id=f"shelf-a{i + 1}", unit_mass_g=spec.unit_mass_g,
                           tare_g=spec.tare_g)
    if spec.randomize:
        noise = NoiseModel(sd_g=rng.uniform(0.8, 2.0), drift_amplitude_g=rng.uniform(2.0, 8.0),
                           drift_period_s=rng.uniform(600.0, 1800.0))
        tof = TofSpec(sd_mm=rng.uniform(3.0, 8.0))
        phase = rng.uniform(0.0, noise.drift_period_s)
        # Packaging tolerance: real items are not identical bolts. A wide spread is what
        # stops "the divergence is a whole number" from being a free shrinkage detector.
        shelf_spec = ShelfSpec(sku=sku, device_id=shelf_spec.device_id, unit_mass_g=spec.unit_mass_g,
                               tare_g=spec.tare_g, unit_mass_sd_g=rng.uniform(0.4, 3.0))
    else:
        noise, tof, phase = NoiseModel(), TofSpec(), 0.0
    events = EventSpec() if spec.drift_event_s is None else EventSpec(
        drift_event_s=spec.drift_event_s[0], drift_event_s_max=spec.drift_event_s[1])
    suite = SensorSuite(modalities=Modality.parse(spec.modalities), tof=tof, events=events,
                        rng=random.Random(spec.seed * 1000 + i + 1))
    return _Lane(shelf=Shelf.stocked(shelf_spec, spec.start_units), noise=noise, suite=suite,
                 phase_s=phase, history=deque(maxlen=spec.history))


def _kind(lane: _Lane, t: float) -> str:
    if lane.shelf.shrinkage != 0:
        return "shrinkage"
    if lane.shelf.pending_units:
        return "pick"
    episode = lane.suite.episode(lane.shelf.spec.sku, t)
    return episode if episode != "none" else "noise"


def _advance(lane: _Lane, spec: ScenarioSpec, rng: random.Random, t: float) -> None:
    """Settle what is due, then maybe start something new — in the live loop's order."""
    shelf, sku = lane.shelf, lane.shelf.spec.sku

    # The correct decider closes a shrinkage episode by correcting the book.
    if lane.shrink_since is not None and t - lane.shrink_since >= lane.shrink_resolve_s:
        shelf.ledger_units = shelf.physical_units + shelf.pending_units
        lane.shrink_since = None

    # A pick in flight reaches the gate — or is put back without a scan.
    if shelf.pending_units and shelf.pending_since_s is not None:
        if t - shelf.pending_since_s >= spec.scan_delay_s:
            if lane.pick_abandons:
                shelf.abandon_pick()
                lane.suite.handled(sku, t)
            else:
                shelf.complete_pick()

    idle = shelf.shrinkage == 0 and shelf.pending_units == 0 and shelf.physical_units > 0
    if idle and rng.random() < spec.discrepancy_rate:
        units = rng.randint(1, max(1, min(spec.max_shrink_units, shelf.physical_units)))
        shelf.pick(units, scanned=False)
        lane.suite.handled(sku, t)
        lane.shrink_since = t
        lane.shrink_resolve_s = (spec.resolve_after_s if spec.resolve_after_max_s is None
                                 else rng.uniform(spec.resolve_after_s, spec.resolve_after_max_s))
    elif idle and rng.random() < spec.pick_rate:
        shelf.begin_pick(1, t)
        lane.suite.handled(sku, t)
        lane.pick_abandons = rng.random() < spec.abandon_prob

    lane.suite.maybe_bump(sku, spec.bump_rate, t)
    lane.suite.maybe_drift_event(sku, spec.drift_event_rate, t)


def generate(spec: ScenarioSpec) -> Iterator[Sample]:
    """Yield every decision the ERP would raise over ``duration_s`` of simulated time."""
    rng = random.Random(spec.seed)
    lanes = [_lane(i, spec, rng) for i in range(spec.shelves)]
    steps = int(spec.duration_s / spec.dt_s)
    for step in range(steps):
        t = round(step * spec.dt_s, 6)
        for lane in lanes:
            _advance(lane, spec, rng, t)
            shelf, sku = lane.shelf, lane.shelf.spec.sku
            weight = shelf.weight_g(t + lane.phase_s, lane.noise, rng) + lane.suite.weight_offset_g(sku, t)
            frame = {"t": t, "weight": round(weight, 2)}
            for r in lane.suite.readings(shelf, t, lane.noise):
                frame[r["stream"]] = r["value"]
            lane.history.append(frame)

            observed = observed_units(weight, shelf.spec)
            if abs(observed - shelf.ledger_units) <= spec.detection_floor_units:
                lane.open_since = None
                continue
            if lane.open_since is None:
                lane.open_since = t
            yield Sample(
                sku=sku, t=t, frames=list(lane.history), believed_units=shelf.ledger_units,
                observed_units=round(observed, 4), persisted_s=round(t - lane.open_since, 6),
                label=expected_action(shelf).value, kind=_kind(lane, t),
            )
