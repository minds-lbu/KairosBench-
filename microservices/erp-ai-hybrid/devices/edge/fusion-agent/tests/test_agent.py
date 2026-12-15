"""The edge fusion agent: belief-free fusion next to the sensors, budgeted on the wire."""
import numpy as np
import pytest
from agent import FusionAgent
from perception import codec
from perception.decide import DecideRequest, DecideService
from perception.features import Calibration
from perception.model import ShelfFusionModel, random_params
from perception.policy import EscalationPolicy
from perception.store import EdgeBelief, FrameStore

CAL = Calibration()


def model():
    params, cfg = random_params(seed=4, history=8)
    return ShelfFusionModel(params, cfg)


def env(seq, units, sku="SKU-900", **streams):
    readings = [{"stream": "weight", "value": CAL.tare_g + units * CAL.unit_mass_g, "quality": "ok"}]
    readings += [{"stream": k, "value": v, "quality": "ok"} for k, v in streams.items()]
    return {"device_id": "shelf-a1", "sku": sku, "seq": seq, "readings": readings}


def feed(agent, n=6):
    out = None
    for i in range(1, n + 1):
        out = agent.observe(env(i, 12.0 if i < 4 else 11.0, tof_mm=156.0 if i < 4 else 168.0,
                                imu_rms_g=0.004, imu_peak_g=0.01, gyro_rms_dps=0.3, temp_c=21.0), float(i))
    return out


def test_each_envelope_yields_a_belief_tagged_with_the_encoder_version():
    m = model()
    p = feed(FusionAgent(m, CAL, budget_bytes=32))
    assert p["sku"] == "SKU-900" and p["seq"] == 6
    assert p["encoder_version"] == m.config["version"]
    assert p["present"] == ["weight", "tof", "imu"]
    assert set(p["now"]) == {"weight", "tof_mm", "temp_c"}


def test_the_byte_budget_sets_the_quantisation_and_the_wire_size():
    m = model()
    p8, p4 = feed(FusionAgent(m, CAL, budget_bytes=32)), feed(FusionAgent(m, CAL, budget_bytes=16))
    assert (p8["belief"]["bits"], p4["belief"]["bits"]) == (8, 4)
    assert p8["wire_bytes"] == codec.wire_bytes(16, 8) and p4["wire_bytes"] < p8["wire_bytes"]


def test_duplicates_and_sku_less_envelopes_produce_nothing():
    agent = FusionAgent(model(), CAL, budget_bytes=32)
    assert agent.observe(env(1, 12.0), 0.0) is not None
    assert agent.observe(env(1, 12.0), 1.0) is None
    assert agent.observe({"seq": 2, "readings": []}, 2.0) is None
    assert agent.stats()["dropped"] == 2


def test_placement_changes_where_fusion_runs_not_what_it_decides():
    """Unbudgeted, a decision from the edge-fused belief equals the decision the core makes
    from the same frames: FUSION_PLACEMENT is an architectural factor, not a model change."""
    m = model()
    agent = FusionAgent(m, CAL, budget_bytes=None)
    payload = feed(agent)

    core_store = FrameStore(history=8)
    for i in range(1, 7):
        core_store.ingest(env(i, 12.0 if i < 4 else 11.0, tof_mm=156.0 if i < 4 else 168.0,
                              imu_rms_g=0.004, imu_peak_g=0.01, gyro_rms_dps=0.3, temp_c=21.0), float(i))
    policy = EscalationPolicy(tau=0.0, conflict_threshold=float("inf"))
    req = DecideRequest.from_payload({"request_class": "C2", "context": {
        "sku": "SKU-900", "believed_units": 12, "observed_units": 11.0, "persisted_ms": 3000, "seq": 6}})
    core = DecideService(m, core_store, policy, CAL, use_edge_beliefs=False).decide(req)

    edge_store = FrameStore(history=8)
    mu, lv = codec.decode(payload["belief"])
    edge_store.put_edge_belief(EdgeBelief(sku="SKU-900", fused_mu=mu.tolist(), fused_logvar=lv.tolist(),
                                          conflict_d2=payload["conflict_d2"], share=payload["share"],
                                          present=payload["present"], now=payload["now"],
                                          encoder_version=payload["encoder_version"], received_at=0.0))
    edge = DecideService(m, edge_store, policy, CAL, clock=lambda: 0.0).decide(req)

    assert edge["frames_source"] == "edge_belief" and core["frames_source"] == "read_model"
    for a in ("ADJUST", "FLAG_FOR_COUNT", "IGNORE"):
        assert edge["probs"][a] == pytest.approx(core["probs"][a], abs=1e-5)
    assert edge["conflict_d2"] == pytest.approx(core["conflict_d2"], rel=1e-6)
    np.testing.assert_allclose(list(edge["share"].values()), list(core["share"].values()), atol=1e-9)
