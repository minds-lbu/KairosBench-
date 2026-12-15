"""Feature extraction — shared by training (research/ml) and serving, so it is pinned here."""
import numpy as np
import pytest
from perception.features import (CONTEXT, Calibration, FeatureSpec, context, encoder_inputs, featurize,
                                 frames_from_observations, stack)

CAL = Calibration(unit_mass_g=48.0, tare_g=120.0, tof_empty_mm=300.0, tof_unit_height_mm=12.0)
SPEC = FeatureSpec(history=4, persist_scale_s=10.0)
CTX = {name: i for i, name in enumerate(CONTEXT)}


def frame(units: float, **extra) -> dict:
    return {"t": 0.0, "weight": CAL.tare_g + units * CAL.unit_mass_g, **extra}


# ---------------------------------------------------------------- encoder channels: belief-free

def test_the_weight_channel_is_the_change_since_the_window_started():
    f = featurize([frame(12.0), frame(12.0), frame(11.0), frame(10.0)], believed_units=12,
                  persisted_s=0.0, cal=CAL, spec=SPEC)
    np.testing.assert_allclose(f.weight[0], [0.0, 0.0, -1.0, -2.0], atol=1e-5)


def test_encoder_inputs_do_not_depend_on_the_ledger():
    """The property that lets a modality encoder run on the node: it never sees belief."""
    frames = [frame(12.0, tof_mm=156.0), frame(11.0, tof_mm=168.0)]
    a = featurize(frames, believed_units=12, persisted_s=0.0, cal=CAL, spec=SPEC)
    b = featurize(frames, believed_units=40, persisted_s=0.0, cal=CAL, spec=SPEC)
    for ch in ("weight", "tof", "imu", "temp"):
        np.testing.assert_array_equal(getattr(a, ch), getattr(b, ch))
    assert not np.array_equal(a.context, b.context)


def test_short_histories_are_left_padded_by_repeating_the_oldest_frame():
    f = featurize([frame(11.0), frame(10.0)], 12, 0.0, CAL, SPEC)
    assert f.weight.shape == (1, 4)
    np.testing.assert_allclose(f.weight[0], [0.0, 0.0, 0.0, -1.0], atol=1e-5)


def test_long_histories_keep_only_the_most_recent_frames():
    frames = [frame(float(u)) for u in (12, 11, 10, 9, 8, 7)]
    f = featurize(frames, 12, 0.0, CAL, SPEC)
    np.testing.assert_allclose(f.weight[0], [0.0, -1.0, -2.0, -3.0], atol=1e-5)


def test_a_modality_is_present_only_if_the_latest_frame_carries_it():
    f = featurize([frame(12.0), frame(12.0, tof_mm=156.0)], 12, 0.0, CAL, SPEC)
    assert f.present.tolist() == [1.0, 1.0, 0.0]          # weight, tof, imu
    g = featurize([frame(12.0, tof_mm=156.0), frame(12.0)], 12, 0.0, CAL, SPEC)
    assert g.present.tolist() == [1.0, 0.0, 0.0]
    assert not g.tof.any()


def test_gaps_inside_the_window_are_forward_filled():
    frames = [frame(12.0, tof_mm=180.0), frame(12.0), frame(12.0, tof_mm=156.0)]
    f = featurize(frames, 12, 0.0, CAL, SPEC)
    np.testing.assert_allclose(f.tof[0], [0.0, 0.0, 0.0, 2.0], atol=1e-5)


def test_imu_features_are_log_scaled_and_absent_imu_is_zero():
    f = featurize([frame(12.0, imu_rms_g=0.12, imu_peak_g=0.4, gyro_rms_dps=8.0)], 12, 0.0, CAL, SPEC)
    assert f.imu.shape == (3, 4) and f.present[2] == 1.0
    assert np.all(np.isfinite(f.imu))
    g = featurize([frame(12.0)], 12, 0.0, CAL, SPEC)
    assert g.present[2] == 0.0 and not g.imu.any()


def test_occluded_tof_is_clipped():
    f = featurize([frame(12.0, tof_mm=156.0), frame(12.0, tof_mm=40.0)], 12, 0.0, CAL, SPEC)
    assert f.tof.max() <= 8.0


# ---------------------------------------------------------------- context: where belief enters

def test_context_carries_each_sensors_divergence_from_belief():
    f = featurize([frame(12.0, tof_mm=156.0), frame(10.0, tof_mm=180.0, temp_c=30.0)], 12, 25.0, CAL, SPEC)
    assert f.context[CTX["weight_div"]] == pytest.approx(-2.0, abs=1e-5)
    assert f.context[CTX["tof_div"]] == pytest.approx(-2.0, abs=1e-5)
    assert f.context[CTX["tof_present"]] == 1.0
    assert f.context[CTX["temp_now"]] == pytest.approx(1.0, abs=1e-5)
    assert f.context[CTX["persisted"]] == pytest.approx(2.5, abs=1e-5)


def test_absent_tof_contributes_nothing_to_the_context():
    c = context([frame(10.0)], 12, 0.0, CAL, SPEC)
    assert c[CTX["tof_div"]] == 0.0 and c[CTX["tof_present"]] == 0.0


def test_persistence_is_clipped_so_a_stuck_episode_cannot_dominate():
    f = featurize([frame(12.0)], 12, persisted_s=10_000.0, cal=CAL, spec=SPEC)
    assert f.context[CTX["persisted"]] == pytest.approx(6.0)


def test_observations_from_the_c1_request_rebuild_weight_frames():
    """The fallback when the read model has nothing for a SKU: C2 can still decide from
    the same history C1 receives."""
    f = featurize(frames_from_observations([11.0, 10.5], CAL), 12, 0.0, CAL, SPEC)
    np.testing.assert_allclose(f.weight[0, -2:], [0.0, -0.5], atol=1e-5)
    assert f.context[CTX["weight_div"]] == pytest.approx(-1.5, abs=1e-5)
    assert f.present.tolist() == [1.0, 0.0, 0.0]


def test_encoder_inputs_alone_match_the_full_featurisation():
    frames = [frame(12.0, tof_mm=156.0), frame(11.0, tof_mm=168.0)]
    enc = encoder_inputs(frames, CAL, 4)
    f = featurize(frames, 12, 0.0, CAL, SPEC)
    np.testing.assert_array_equal(enc["weight"], f.weight)
    np.testing.assert_array_equal(enc["present"], f.present)


def test_stack_batches_features_along_a_leading_axis():
    a = featurize([frame(12.0)], 12, 0.0, CAL, SPEC)
    b = featurize([frame(11.0, tof_mm=168.0)], 12, 3.0, CAL, SPEC)
    batch = stack([a, b])
    assert batch["weight"].shape == (2, 1, 4)
    assert batch["imu"].shape == (2, 3, 4)
    assert batch["present"].shape == (2, 3)
    assert batch["context"].shape == (2, len(CONTEXT))
    assert batch["temp_present"].shape == (2, 1)
