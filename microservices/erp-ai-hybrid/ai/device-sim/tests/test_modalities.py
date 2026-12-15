"""Unit tests for the extra sensing modalities (ToF, IMU, temperature) and the confounder
events that give multimodal fusion something to resolve. Pure domain — no MQTT/Kafka."""
import random

import pytest
from modalities import Disturbance, EventSpec, ImuSpec, Modality, SensorSuite, TofSpec
from simulator import NoiseModel, Shelf, ShelfSpec, default_fleet, envelope

SPEC = ShelfSpec(sku="SKU-900", device_id="shelf-a1", unit_mass_g=48.0, tare_g=120.0, unit_mass_sd_g=0.0)
ALL = "weight,tof,imu,temp"


def suite(modalities: str = ALL, seed: int = 7, **kw) -> SensorSuite:
    return SensorSuite(modalities=Modality.parse(modalities), rng=random.Random(seed), **kw)


def by_stream(readings: list[dict]) -> dict:
    return {r["stream"]: r["value"] for r in readings}


# ---------------------------------------------------------------- configuration

def test_parse_accepts_a_csv_and_always_includes_weight():
    assert Modality.parse("tof, imu") == {Modality.WEIGHT, Modality.TOF, Modality.IMU}
    assert Modality.parse("") == {Modality.WEIGHT}


def test_parse_rejects_an_unknown_modality():
    with pytest.raises(ValueError):
        Modality.parse("weight,lidar")


def test_weight_only_suite_adds_no_readings():
    """The default configuration must leave the protocol-v1 envelope byte-identical, or
    every existing B7 baseline silently stops being comparable."""
    s = suite("weight")
    assert s.readings(Shelf.stocked(SPEC, 12), t_s=5.0, noise=NoiseModel()) == []


def test_envelope_without_extra_readings_is_unchanged():
    shelf = Shelf.stocked(SPEC, 12)
    env = envelope(shelf, 700.0, traceparent="tp")
    assert [r["stream"] for r in env["readings"]] == ["weight"]


def test_envelope_appends_extra_readings_after_weight():
    shelf = Shelf.stocked(SPEC, 12)
    extra = [{"stream": "tof_mm", "value": 156.0, "unit": "mm", "quality": "ok"}]
    env = envelope(shelf, 700.0, traceparent="tp", extra_readings=extra)
    assert [r["stream"] for r in env["readings"]] == ["weight", "tof_mm"]


def test_full_suite_emits_one_reading_per_stream_in_protocol_shape():
    readings = suite().readings(Shelf.stocked(SPEC, 12), t_s=5.0, noise=NoiseModel())
    assert [r["stream"] for r in readings] == ["tof_mm", "imu_rms_g", "imu_peak_g", "gyro_rms_dps", "temp_c"]
    assert all({"stream", "value", "unit", "quality"} <= r.keys() for r in readings)


# ---------------------------------------------------------------- ToF: a second estimate of the same quantity

def test_tof_tracks_physical_stock_not_the_ledger():
    s = suite("weight,tof", tof=TofSpec(sd_mm=0.0))
    shelf = Shelf.stocked(SPEC, 12)
    shelf.pick(2, scanned=False)  # shrinkage: ledger still says 12
    mm = by_stream(s.readings(shelf, t_s=100.0, noise=NoiseModel()))["tof_mm"]
    assert s.tof.units_from_mm(mm) == pytest.approx(10.0)


def test_tof_is_occluded_by_a_hand_right_after_handling():
    s = suite("weight,tof", tof=TofSpec(sd_mm=0.0, occlusion_s=1.5))
    shelf = Shelf.stocked(SPEC, 12)
    s.handled(SPEC.sku, t_s=10.0)
    during = s.tof.units_from_mm(by_stream(s.readings(shelf, 10.5, NoiseModel()))["tof_mm"])
    after = s.tof.units_from_mm(by_stream(s.readings(shelf, 12.0, NoiseModel()))["tof_mm"])
    assert during > 12 + 5  # the hand sits far above the stock surface
    assert after == pytest.approx(12.0)


# ---------------------------------------------------------------- IMU: what was felt, not what moved

def test_imu_is_still_with_no_events():
    s = suite("weight,imu")
    assert s.disturbance(SPEC.sku, 50.0) is Disturbance.NONE
    r = by_stream(s.readings(Shelf.stocked(SPEC, 12), 50.0, NoiseModel()))
    assert r["imu_rms_g"] < 0.02
    assert r["gyro_rms_dps"] < 1.0


def test_handling_produces_a_burst_that_decays_after_the_handling_window():
    s = suite("weight,imu", imu=ImuSpec(handling_s=1.5))
    s.handled(SPEC.sku, t_s=10.0)
    assert s.disturbance(SPEC.sku, 10.5) is Disturbance.HANDLING
    assert s.disturbance(SPEC.sku, 12.0) is Disturbance.NONE
    burst = by_stream(s.readings(Shelf.stocked(SPEC, 12), 10.5, NoiseModel()))
    assert burst["imu_rms_g"] > 0.05
    assert burst["gyro_rms_dps"] > 3.0


def test_vibration_is_distinguishable_from_handling_by_crest_factor_and_rotation():
    """A forklift shakes the shelf; a picker lifts and tilts stock. Both raise RMS
    acceleration, so RMS alone cannot tell them apart — crest factor and gyro can."""
    handling, vibration = [], []
    for seed in range(40):
        h = suite("weight,imu", seed=seed)
        h.handled(SPEC.sku, 0.0)
        handling.append(by_stream(h.readings(Shelf.stocked(SPEC, 12), 0.5, NoiseModel())))
        v = suite("weight,imu", seed=seed)
        assert v.maybe_bump(SPEC.sku, rate=1.0, t_s=0.0)
        assert v.disturbance(SPEC.sku, 0.5) is Disturbance.VIBRATION
        vibration.append(by_stream(v.readings(Shelf.stocked(SPEC, 12), 0.5, NoiseModel())))

    def crest(r):
        return r["imu_peak_g"] / r["imu_rms_g"]

    assert min(crest(r) for r in handling) > max(crest(r) for r in vibration)
    assert sum(r["gyro_rms_dps"] for r in handling) > 3 * sum(r["gyro_rms_dps"] for r in vibration)


# ---------------------------------------------------------------- confounders: weight moves, stock does not

def test_a_bump_moves_the_load_cell_transiently_but_not_the_stock():
    s = suite(events=EventSpec(bump_s=3.0, bump_offset_g=25.0, bump_noise_sd_g=0.0))
    assert s.maybe_bump(SPEC.sku, rate=1.0, t_s=0.0)
    assert abs(s.weight_offset_g(SPEC.sku, 1.0)) > 0.0
    assert s.weight_offset_g(SPEC.sku, 5.0) == 0.0


def test_a_drift_excursion_rises_and_returns_with_no_imu_signature():
    s = suite(events=EventSpec(drift_event_s=200.0, drift_event_g=(40.0, 40.0)))
    assert s.maybe_drift_event(SPEC.sku, rate=1.0, t_s=0.0)
    assert abs(s.weight_offset_g(SPEC.sku, 100.0)) == pytest.approx(40.0)   # half-sine peak
    assert s.weight_offset_g(SPEC.sku, 250.0) == 0.0
    assert s.disturbance(SPEC.sku, 100.0) is Disturbance.NONE


def test_thermal_drift_shows_in_temperature_and_creep_does_not():
    thermal = suite(events=EventSpec(drift_event_s=200.0, drift_event_g=(40.0, 40.0), thermal_fraction=1.0))
    creep = suite(events=EventSpec(drift_event_s=200.0, drift_event_g=(40.0, 40.0), thermal_fraction=0.0))
    quiet = NoiseModel(sd_g=0.0, drift_amplitude_g=0.0)
    for s in (thermal, creep):
        s.maybe_drift_event(SPEC.sku, rate=1.0, t_s=0.0)
    shelf = Shelf.stocked(SPEC, 12)
    t_thermal = by_stream(thermal.readings(shelf, 100.0, quiet))["temp_c"]
    t_creep = by_stream(creep.readings(shelf, 100.0, quiet))["temp_c"]
    assert abs(t_thermal - 20.0) > 5.0
    assert abs(t_creep - 20.0) < 1.0


def test_events_never_overlap_on_one_shelf():
    s = suite()
    assert s.maybe_drift_event(SPEC.sku, rate=1.0, t_s=0.0)
    assert not s.maybe_drift_event(SPEC.sku, rate=1.0, t_s=1.0)
    assert not s.maybe_bump(SPEC.sku, rate=1.0, t_s=1.0)


# ---------------------------------------------------------------- the paired-comparison property

def test_the_suite_never_draws_from_the_fleet_rng():
    """Enabling extra modalities must not perturb the shrinkage/pick episode stream, or a
    weight-only run and a multimodal run at the same seed stop being paired."""
    plain, multi = default_fleet(seed=3), default_fleet(seed=3)
    s = suite(seed=99)
    for t in range(50):
        shelf = multi.shelves["SKU-900"]
        s.handled(shelf.spec.sku, float(t))
        s.maybe_bump(shelf.spec.sku, 0.5, float(t))
        s.readings(shelf, float(t), multi.noise)
    assert plain.rng.random() == multi.rng.random()


def test_excursion_duration_is_drawn_per_event_when_a_range_is_given():
    durations = set()
    for seed in range(10):
        s = suite(seed=seed, events=EventSpec(drift_event_s=60.0, drift_event_s_max=600.0))
        s.maybe_drift_event(SPEC.sku, rate=1.0, t_s=0.0)
        durations.add(round(s._s(SPEC.sku).drift[3]))
    assert len(durations) > 5 and all(60 <= d <= 600 for d in durations)
