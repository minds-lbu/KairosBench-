"""Numpy inference of the exported fusion model, and the escalation policy over it.

Torch↔numpy parity is pinned in research/ml/tests (torch is not a runtime dependency).
Here a random-weight model checks shapes, probability semantics and missing modalities."""
import json

import numpy as np
import pytest
from perception.features import Calibration, FeatureSpec, featurize, stack
from perception.model import ACTIONS, ShelfFusionModel, random_params
from perception.policy import EscalationPolicy

CAL = Calibration()
SPEC = FeatureSpec(history=8)


def model(seed=0, **cfg) -> ShelfFusionModel:
    params, config = random_params(seed=seed, history=8, **cfg)
    return ShelfFusionModel(params, config)


def batch(*frames_list, believed=12, persisted=0.0):
    return stack([featurize(f, believed, persisted, CAL, SPEC) for f in frames_list])


FULL = [{"t": 0.0, "weight": 120 + 11 * 48, "tof_mm": 168.0, "imu_rms_g": 0.1, "imu_peak_g": 0.4,
         "gyro_rms_dps": 7.0, "temp_c": 21.0}]
WEIGHT_ONLY = [{"t": 0.0, "weight": 120 + 11 * 48}]


def test_forward_returns_a_distribution_over_the_three_actions():
    out = model().forward(batch(FULL, WEIGHT_ONLY))
    assert out.probs.shape == (2, 3)
    np.testing.assert_allclose(out.probs.sum(axis=1), 1.0, atol=1e-6)
    assert ACTIONS == ("ADJUST", "FLAG_FOR_COUNT", "IGNORE")


def test_per_modality_posteriors_are_exposed_for_the_conflict_test():
    out = model().forward(batch(FULL))
    assert out.mu.shape == (1, 3, 16) and out.logvar.shape == (1, 3, 16)
    assert out.present.tolist() == [[1.0, 1.0, 1.0]]


def test_an_absent_modality_has_no_effect_on_the_decision():
    """Changing an absent stream's values must not move the output — the mask, not the
    zero-fill, is what removes it."""
    m = model()
    a = batch(WEIGHT_ONLY)
    b = batch(WEIGHT_ONLY)
    b["tof"] = b["tof"] + 5.0
    b["imu"] = b["imu"] - 3.0
    np.testing.assert_allclose(m.forward(a).probs, m.forward(b).probs, atol=1e-9)


def test_inference_is_deterministic():
    m = model()
    np.testing.assert_array_equal(m.forward(batch(FULL)).probs, m.forward(batch(FULL)).probs)


def test_save_and_load_round_trip(tmp_path):
    m = model(seed=3)
    path = tmp_path / "m.npz"
    m.save(path)
    loaded = ShelfFusionModel.load(path)
    assert loaded.config == m.config
    # weights are stored as float32 — what ships to a device — so parity is to float32 precision
    np.testing.assert_allclose(loaded.forward(batch(FULL)).probs, m.forward(batch(FULL)).probs, atol=1e-6)


def test_param_count_is_small():
    assert model().param_count() < 60_000


def test_history_mismatch_is_rejected():
    m = model()
    wrong = stack([featurize(FULL, 12, 0.0, CAL, FeatureSpec(history=4))])
    with pytest.raises(ValueError):
        m.forward(wrong)


# ---------------------------------------------------------------- policy

def decide(policy, frames=FULL, seed=0):
    m = model(seed=seed)
    return policy.decide(m.forward(batch(frames)), 0, m.config["modalities"])


def test_a_zero_tau_never_escalates_on_confidence():
    d = decide(EscalationPolicy(tau=0.0, conflict_threshold=float("inf")))
    assert d.action in ACTIONS
    assert not d.escalate and d.reason is None


def test_a_tau_above_one_always_escalates_on_confidence():
    d = decide(EscalationPolicy(tau=1.01, conflict_threshold=float("inf")))
    assert d.escalate and d.reason == "low_confidence"


def test_conflict_escalates_even_when_confident():
    d = decide(EscalationPolicy(tau=0.0, conflict_threshold=0.0))
    assert d.conflicted and d.escalate and d.reason == "modality_conflict"


def test_decision_reports_share_and_probabilities_by_name():
    d = decide(EscalationPolicy(tau=0.5, conflict_threshold=50.0))
    assert set(d.probs) == set(ACTIONS)
    assert set(d.share) == {"weight", "tof", "imu"}
    assert sum(d.share.values()) == pytest.approx(1.0)
    assert d.confidence == pytest.approx(max(d.probs.values()))
    body = d.to_dict()
    json.dumps(body)
    assert body["action"] == d.action


def test_answer_text_starts_with_the_action_token():
    """iot-ingest's LlmGatewayAdvisor takes the EARLIEST action token in `answer`, so the
    rationale must never name another action before the decision."""
    d = decide(EscalationPolicy(tau=0.5, conflict_threshold=50.0))
    assert d.answer().startswith(d.action)
