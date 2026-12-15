"""The belief read model and the C2 decide use case — no FastAPI, no Kafka."""
import pytest
from perception.decide import DecideRequest, DecideService, EdgeBelief
from perception.features import Calibration
from perception.model import ShelfFusionModel, random_params
from perception.policy import EscalationPolicy
from perception.store import FrameStore

CAL = Calibration()


def env(seq, units=12.0, sku="SKU-900", **streams):
    readings = [{"stream": "weight", "value": CAL.tare_g + units * CAL.unit_mass_g, "unit": "g", "quality": "ok"}]
    readings += [{"stream": k, "value": v, "unit": "", "quality": "ok"} for k, v in streams.items()]
    return {"device_id": "shelf-a1", "sku": sku, "seq": seq, "readings": readings}


def service(history=8, tau=0.0, **kw):
    params, cfg = random_params(seed=1, history=history)
    store = FrameStore(history=history)
    svc = DecideService(ShelfFusionModel(params, cfg), store,
                        EscalationPolicy(tau=tau, conflict_threshold=kw.get("thr", float("inf"))), CAL,
                        edge_belief_max_age_s=kw.get("max_age", 5.0), clock=kw.get("clock", lambda: 100.0),
                        use_edge_beliefs=kw.get("edge", True))
    return svc, store


def request(**kw):
    ctx = {"sku": "SKU-900", "believed_units": 12, "observed_units": 11.0, "persisted_ms": 2000,
           "recent_observations": [12.0, 11.0], **kw}
    return DecideRequest.from_payload({"request_class": "C2", "context": ctx, "requestId": "r1"})


# ---------------------------------------------------------------- store

def test_store_keeps_a_bounded_window_per_sku():
    store = FrameStore(history=3)
    for i in range(1, 6):
        store.ingest(env(i, units=12 - i), now_s=float(i))
    w = store.window("SKU-900")
    assert [f["seq"] for f in w] == [3, 4, 5]
    assert store.latest_seq("SKU-900") == 5


def test_store_drops_duplicates_and_reordered_envelopes():
    """A duplicate counts its modality twice in a product of experts — so dedupe is a
    correctness requirement here, not an optimisation."""
    store = FrameStore(history=4)
    assert store.ingest(env(1), 0.0)
    assert store.ingest(env(2), 1.0)
    assert not store.ingest(env(2), 2.0)
    assert not store.ingest(env(1), 3.0)
    assert len(store.window("SKU-900")) == 2
    assert store.stats()["dropped_duplicates"] == 2


def test_store_ignores_untrustworthy_streams():
    store = FrameStore(history=4)
    e = env(1, tof_mm=150.0)
    e["readings"][1]["quality"] = "fault"
    store.ingest(e, 0.0)
    assert "tof_mm" not in store.window("SKU-900")[-1]


def test_store_ignores_envelopes_without_a_sku():
    store = FrameStore(history=4)
    assert not store.ingest({"seq": 1, "readings": []}, 0.0)


# ---------------------------------------------------------------- decide

def test_request_without_context_is_rejected():
    with pytest.raises(ValueError):
        DecideRequest.from_payload({"query": "x", "request_class": "C2"})


def test_with_an_empty_read_model_c2_decides_from_the_request_history():
    svc, _ = service()
    body = svc.decide(request())
    assert body["frames_source"] == "request_history"
    assert body["present"] == ["weight"]
    assert body["answer"].startswith(body["action"])
    assert body["degraded"] is False and body["request_class"] == "C2"


def test_with_telemetry_in_the_read_model_c2_sees_every_modality():
    svc, store = service()
    for i in range(1, 5):
        store.ingest(env(i, units=11.0, tof_mm=168.0, imu_rms_g=0.004, imu_peak_g=0.01, gyro_rms_dps=0.3), float(i))
    body = svc.decide(request(seq=4))
    assert body["frames_source"] == "read_model"
    assert body["present"] == ["weight", "tof", "imu"]
    assert body["read_model_lag_frames"] == 0


def test_a_read_model_behind_the_request_is_caught_up_and_the_lag_reported():
    svc, store = service()
    store.ingest(env(1, units=12.0), 1.0)
    body = svc.decide(request(seq=4, observed_units=10.0))
    assert body["read_model_lag_frames"] == 3
    assert body["frames_source"] == "read_model"


def test_a_fresh_edge_belief_is_used_instead_of_raw_frames():
    svc, store = service(clock=lambda: 100.0)
    store.put_edge_belief(EdgeBelief(sku="SKU-900", fused_mu=[0.0] * 16, fused_logvar=[0.0] * 16,
                                     conflict_d2=1.0, share={"weight": 0.6, "tof": 0.4, "imu": 0.0},
                                     present=["weight", "tof"], now={"weight": 120 + 11 * 48, "tof_mm": 168.0},
                                     encoder_version=svc.model.config["version"], received_at=99.0))
    body = svc.decide(request())
    assert body["frames_source"] == "edge_belief"
    assert body["share"]["tof"] == pytest.approx(0.4)


def test_core_placement_ignores_even_a_fresh_edge_belief():
    svc, store = service(clock=lambda: 100.0, edge=False)
    store.put_edge_belief(EdgeBelief(sku="SKU-900", fused_mu=[0.0] * 16, fused_logvar=[0.0] * 16, conflict_d2=0.0,
                                     share={"weight": 1.0}, present=["weight"], now={"weight": 600.0},
                                     encoder_version=svc.model.config["version"], received_at=99.9))
    assert svc.decide(request())["frames_source"] == "request_history"


def test_a_stale_or_mismatched_edge_belief_is_ignored():
    svc, store = service(clock=lambda: 100.0, max_age=5.0)
    base = dict(sku="SKU-900", fused_mu=[0.0] * 16, fused_logvar=[0.0] * 16, conflict_d2=0.0,
                share={"weight": 1.0}, present=["weight"], now={"weight": 600.0})
    store.put_edge_belief(EdgeBelief(**base, encoder_version=svc.model.config["version"], received_at=90.0))
    assert svc.decide(request())["frames_source"] == "request_history"
    store.put_edge_belief(EdgeBelief(**base, encoder_version="other-run", received_at=99.5))
    body = svc.decide(request())
    assert body["frames_source"] == "request_history"
    assert body["edge_belief_rejected"] == "encoder_version_mismatch"


def test_escalate_is_reported_but_c2_still_answers():
    svc, _ = service(tau=1.01)
    body = svc.decide(request())
    assert body["escalate"] is True and body["reason"] == "low_confidence"
    assert body["action"] in ("ADJUST", "FLAG_FOR_COUNT", "IGNORE")
