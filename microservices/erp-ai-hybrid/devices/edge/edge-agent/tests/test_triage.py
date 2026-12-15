"""Unit tests for the edge triage policy — the AI-call amplification knob."""
import pytest
from triage import Reason, Triage, TriagePolicy, primary_reading


def policy(deadband=15.0, heartbeat_s=30.0) -> Triage:
    return Triage(TriagePolicy(deadband=deadband, heartbeat_s=heartbeat_s))


def test_the_first_reading_from_a_stream_is_always_forwarded():
    d = policy().evaluate("shelf-a1", "weight", 700.0, now_s=0.0)
    assert d.forward is True
    assert d.reason is Reason.FIRST


def test_a_reading_inside_the_deadband_is_suppressed():
    """Thermal drift chatter must not each become an upstream call."""
    t = policy(deadband=15.0)
    t.evaluate("shelf-a1", "weight", 700.0, now_s=0.0)
    d = t.evaluate("shelf-a1", "weight", 708.0, now_s=1.0)
    assert d.forward is False
    assert d.reason is Reason.SUPPRESSED


def test_a_reading_beyond_the_deadband_is_forwarded():
    t = policy(deadband=15.0)
    t.evaluate("shelf-a1", "weight", 700.0, now_s=0.0)
    d = t.evaluate("shelf-a1", "weight", 650.0, now_s=1.0)  # an item left the shelf
    assert d.forward is True
    assert d.reason is Reason.DEADBAND


def test_an_unchanged_stream_still_reports_on_the_heartbeat():
    """Otherwise a stuck sensor is indistinguishable from a stable one."""
    t = policy(heartbeat_s=30.0)
    t.evaluate("shelf-a1", "weight", 700.0, now_s=0.0)
    assert t.evaluate("shelf-a1", "weight", 700.0, now_s=29.0).forward is False
    d = t.evaluate("shelf-a1", "weight", 700.0, now_s=30.0)
    assert d.forward is True
    assert d.reason is Reason.HEARTBEAT


def test_the_heartbeat_clock_restarts_on_every_forward():
    t = policy(deadband=15.0, heartbeat_s=30.0)
    t.evaluate("shelf-a1", "weight", 700.0, now_s=0.0)
    t.evaluate("shelf-a1", "weight", 600.0, now_s=20.0)  # deadband forward at t=20
    assert t.evaluate("shelf-a1", "weight", 600.0, now_s=45.0).forward is False
    assert t.evaluate("shelf-a1", "weight", 600.0, now_s=50.0).forward is True


def test_streams_and_devices_are_tracked_independently():
    t = policy()
    t.evaluate("shelf-a1", "weight", 700.0, now_s=0.0)
    assert t.evaluate("shelf-a2", "weight", 700.0, now_s=0.0).reason is Reason.FIRST
    assert t.evaluate("shelf-a1", "temp_c", 6.0, now_s=0.0).reason is Reason.FIRST


def test_amplification_is_the_forwarded_fraction_of_received():
    t = policy(deadband=1000.0, heartbeat_s=1e9)  # suppress everything after the first
    for i in range(10):
        t.evaluate("shelf-a1", "weight", 700.0 + i, now_s=float(i))
    assert t.amplification() == pytest.approx(0.1)
    assert t.stats()["forwarded"] == 1
    assert t.stats()["suppressed"] == 9


def test_amplification_with_no_traffic_is_zero_not_undefined():
    assert policy().amplification() == 0.0


def test_primary_reading_selects_the_named_stream():
    env = {"readings": [{"stream": "temp_c", "value": 6.0}, {"stream": "weight", "value": 700.0}]}
    assert primary_reading(env, "weight")["value"] == 700.0
    assert primary_reading(env, "humidity") is None


def test_primary_reading_tolerates_a_malformed_envelope():
    assert primary_reading({}) is None
    assert primary_reading({"readings": None}) is None
