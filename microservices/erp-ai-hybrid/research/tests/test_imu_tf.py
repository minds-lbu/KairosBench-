"""The TensorFlow on-device IMU classifier: synthesis, training, int8 export, C header."""
import numpy as np
import pytest

from ml.imu_tf import CLASSES, synth_dataset, synth_window


def test_windows_have_the_raw_stream_shape():
    w = synth_window("handling", np.random.default_rng(0))
    assert w.shape == (128, 6) and w.dtype == np.float32


def test_still_windows_feel_only_gravity():
    w = synth_window("still", np.random.default_rng(0))
    assert abs(np.linalg.norm(w[:, :3], axis=1).mean() - 1.0) < 0.02


def test_a_drop_contains_free_fall():
    w = synth_window("drop", np.random.default_rng(1))
    assert np.linalg.norm(w[:, :3], axis=1).min() < 0.2


def test_dataset_is_balanced_and_deterministic():
    x1, y1 = synth_dataset(10, seed=3)
    x2, y2 = synth_dataset(10, seed=3)
    np.testing.assert_array_equal(x1, x2)
    assert np.bincount(y1).tolist() == [10] * len(CLASSES)


def test_int8_export_produces_a_small_accurate_model_and_a_firmware_header(tmp_path):
    pytest.importorskip("tensorflow")
    from ml.imu_tf import build_and_export

    r = build_and_export(tmp_path, epochs=4, n_per_class=150)
    assert r["int8_accuracy"] > 0.7                      # chance is 0.25
    assert r["tflite_bytes"] < 32 * 1024
    header = (tmp_path / "imu_event_model.h").read_text()
    assert f"g_imu_event_model_len = {r['tflite_bytes']}" in header
