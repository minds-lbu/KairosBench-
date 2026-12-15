"""The labelled-dataset generator: the oracle turned into training data for C2."""
from collections import Counter

import pytest
from scenarios import ScenarioSpec, generate

BASE = dict(seed=1, shelves=3, duration_s=900.0, randomize=False)


def run(**kw):
    return list(generate(ScenarioSpec(**{**BASE, **kw})))


def test_the_same_spec_produces_the_same_samples():
    assert run() == run()


def test_a_different_seed_produces_different_samples():
    assert run(seed=1) != run(seed=2)


def test_samples_are_raised_only_beyond_the_detection_floor():
    """Mirrors iot-ingest DetectDiscrepancy: below the floor no decision is raised, so
    C2 must never be trained on a case it will never be asked about."""
    for s in run():
        assert abs(s.observed_units - s.believed_units) > 0.4


def test_labels_come_from_the_oracle_by_episode_kind():
    samples = run(discrepancy_rate=0.02, pick_rate=0.03, bump_rate=0.01, drift_event_rate=0.004,
                  max_shrink_units=4, duration_s=3600.0)
    kinds = Counter((s.kind, s.label) for s in samples)
    assert {k for (k, _) in kinds} >= {"shrinkage", "pick", "drift"}
    for (kind, label), _ in kinds.items():
        if kind == "shrinkage":
            assert label in ("ADJUST", "FLAG_FOR_COUNT")
        else:
            assert label == "IGNORE"


def test_large_shrinkage_is_labelled_for_a_physical_count():
    samples = run(discrepancy_rate=0.05, pick_rate=0.0, max_shrink_units=4, duration_s=1800.0)
    labels = {s.label for s in samples if s.kind == "shrinkage"}
    assert labels == {"ADJUST", "FLAG_FOR_COUNT"}


def test_history_is_bounded_and_ends_at_the_current_frame():
    for s in run(history=8):
        assert 1 <= len(s.frames) <= 8
        assert s.frames[-1]["t"] == s.t


def test_weight_only_frames_carry_only_weight():
    s = run(modalities="weight", discrepancy_rate=0.05)[0]
    assert set(s.frames[-1]) == {"t", "weight"}


def test_multimodal_frames_carry_every_enabled_stream():
    s = run(modalities="weight,tof,imu,temp", discrepancy_rate=0.05)[0]
    assert set(s.frames[-1]) == {"t", "weight", "tof_mm", "imu_rms_g", "imu_peak_g", "gyro_rms_dps", "temp_c"}


def test_shrinkage_episodes_end_when_the_book_is_corrected():
    """The generator closes the loop the way a correct decider would, so no episode runs
    forever and every label stays tied to a discrete episode."""
    samples = run(discrepancy_rate=0.05, pick_rate=0.0, resolve_after_s=10.0, duration_s=1800.0)
    assert samples
    assert max(s.persisted_s for s in samples if s.kind == "shrinkage") <= 10.0 + 1e-9


def test_persistence_grows_within_an_episode_and_restarts_after_it():
    samples = [s for s in run(discrepancy_rate=0.05, pick_rate=0.0) if s.sku == "SKU-900"]
    restarts = sum(1 for a, b in zip(samples, samples[1:]) if b.persisted_s < a.persisted_s)
    assert restarts >= 1
    assert samples[0].persisted_s == 0.0


def test_every_pick_in_flight_reaches_the_gate_within_the_scan_delay():
    """Measured per pick, not per divergence: a new pick can start the moment the last one
    scans, so the divergence never closes and ``persisted_s`` keeps counting — exactly what
    live iot-ingest sees, and deliberately not 'fixed'. Each pick still settles on time,
    which shows as the ledger stepping down within the scan delay."""
    samples = run(discrepancy_rate=0.0, pick_rate=0.05, abandon_prob=0.0, scan_delay_s=4.0)
    spans: dict[tuple[str, int], list[float]] = {}
    for s in samples:
        if s.kind == "pick":
            spans.setdefault((s.sku, s.believed_units), []).append(s.t)
    assert spans
    assert max(max(ts) - min(ts) for ts in spans.values()) < 4.0


def test_sample_round_trips_through_a_dict():
    s = run(discrepancy_rate=0.05)[0]
    d = s.to_dict()
    assert d["label"] == s.label and d["frames"] == s.frames


@pytest.mark.parametrize("field,value", [("dt_s", 0.0), ("history", 0), ("shelves", 0)])
def test_invalid_specs_are_rejected(field, value):
    with pytest.raises(ValueError):
        ScenarioSpec(**{**BASE, field: value})


def test_a_random_correction_delay_breaks_the_persistence_give_away():
    """With a fixed delay, 'open longer than the delay' would identify drift perfectly."""
    samples = run(discrepancy_rate=0.02, pick_rate=0.0, resolve_after_s=10.0, resolve_after_max_s=90.0,
                  duration_s=3600.0)
    longest = max(s.persisted_s for s in samples if s.kind == "shrinkage")
    assert 30.0 < longest <= 90.0


def test_drift_excursions_can_vary_in_duration():
    samples = run(drift_event_rate=0.01, discrepancy_rate=0.0, pick_rate=0.0, drift_event_s=(60.0, 600.0),
                  duration_s=3600.0)
    assert any(s.kind == "drift" for s in samples)
