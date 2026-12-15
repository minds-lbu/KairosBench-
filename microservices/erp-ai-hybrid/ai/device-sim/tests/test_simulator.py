"""Unit tests for the device-sim truth/noise model — no MQTT, no Kafka, no FastAPI."""
import random

import pytest
from simulator import (
    Fleet,
    NoiseModel,
    Shelf,
    ShelfSpec,
    default_fleet,
    envelope,
    observed_units,
    topic_for,
)

SPEC = ShelfSpec(sku="SKU-900", device_id="shelf-a1", unit_mass_g=50.0, tare_g=100.0, unit_mass_sd_g=0.0)


def quiet() -> NoiseModel:
    """A noiseless, driftless sensor — for tests about the truth model itself."""
    return NoiseModel(sd_g=0.0, drift_amplitude_g=0.0)


def test_a_freshly_stocked_shelf_has_belief_equal_to_truth():
    shelf = Shelf.stocked(SPEC, 10)
    assert shelf.physical_units == shelf.ledger_units == 10
    assert shelf.unscanned_delta == 0


def test_scanned_pick_keeps_belief_and_truth_in_step():
    shelf = Shelf.stocked(SPEC, 10)
    shelf.pick(3, scanned=True)
    assert (shelf.physical_units, shelf.ledger_units) == (7, 7)
    assert shelf.unscanned_delta == 0


def test_unscanned_pick_is_shrinkage_and_diverges_belief_from_truth():
    shelf = Shelf.stocked(SPEC, 10)
    shelf.pick(2, scanned=False)
    assert shelf.physical_units == 8
    assert shelf.ledger_units == 10  # the ERP still believes 10
    assert shelf.unscanned_delta == -2


def test_a_pick_in_flight_looks_like_shrinkage_but_is_not():
    """The case that makes C0 unsolvable in principle: an instantaneous reading
    cannot separate a pick awaiting its gate scan from real theft."""
    shelf = Shelf.stocked(SPEC, 10)
    shelf.begin_pick(1, t_s=0.0)
    assert shelf.physical_units == 9
    assert shelf.ledger_units == 10
    assert shelf.unscanned_delta == -1  # indistinguishable from shrinkage...
    assert shelf.shrinkage == 0  # ...but nothing is actually wrong


def test_completing_a_pick_brings_belief_back_in_step_with_truth():
    shelf = Shelf.stocked(SPEC, 10)
    shelf.begin_pick(2, t_s=0.0)
    shelf.complete_pick()
    assert (shelf.physical_units, shelf.ledger_units) == (8, 8)
    assert shelf.pending_units == 0
    assert shelf.shrinkage == 0


def test_abandoning_a_pick_puts_the_stock_back():
    shelf = Shelf.stocked(SPEC, 10)
    shelf.begin_pick(1, t_s=0.0)
    shelf.abandon_pick()
    assert (shelf.physical_units, shelf.ledger_units) == (10, 10)
    assert shelf.shrinkage == 0


def test_shrinkage_survives_a_concurrent_pick():
    shelf = Shelf.stocked(SPEC, 10)
    shelf.pick(1, scanned=False)  # theft
    shelf.begin_pick(1, t_s=0.0)  # and a legitimate pick on top
    assert shelf.unscanned_delta == -2
    assert shelf.shrinkage == -1  # only the theft is real


def test_picks_settle_after_the_scan_delay_elapses():
    fleet = Fleet(rng=random.Random(3))
    shelf = fleet.add(Shelf.stocked(SPEC, 10))
    shelf.begin_pick(1, t_s=100.0)
    assert fleet.settle_picks(t_s=103.0, scan_delay_s=4.0) == 0
    assert fleet.settle_picks(t_s=104.0, scan_delay_s=4.0) == 1
    assert shelf.shrinkage == 0 and shelf.pending_units == 0


def test_no_discrepancy_is_injected_while_a_pick_is_in_flight():
    fleet = Fleet(rng=random.Random(3))
    shelf = fleet.add(Shelf.stocked(SPEC, 10))
    shelf.begin_pick(1, t_s=0.0)
    assert fleet.maybe_inject(shelf, rate=1.0) == 0


def test_pick_rejects_non_positive_units():
    shelf = Shelf.stocked(SPEC, 10)
    with pytest.raises(ValueError):
        shelf.pick(0)


def test_weight_inverts_back_to_the_unit_count_when_the_sensor_is_quiet():
    shelf = Shelf.stocked(SPEC, 8)
    grams = shelf.weight_g(0.0, quiet(), random.Random(1))
    assert grams == pytest.approx(100.0 + 8 * 50.0)
    assert observed_units(grams, SPEC) == pytest.approx(8.0)


def test_observed_units_is_fractional_under_drift():
    """The fractional part is the signal the tolerance decision reasons about —
    rounding it away here would delete the phenomenon under study."""
    noise = NoiseModel(sd_g=0.0, drift_amplitude_g=10.0, drift_period_s=400.0)
    shelf = Shelf.stocked(SPEC, 8)
    grams = shelf.weight_g(100.0, noise, random.Random(1))
    units = observed_units(grams, SPEC)
    assert units != pytest.approx(8.0)
    assert 7.5 < units < 8.5


def test_drift_is_deterministic_in_time_so_runs_are_reproducible():
    noise = NoiseModel(sd_g=0.0, drift_amplitude_g=5.0, drift_period_s=600.0)
    assert noise.drift_g(150.0) == pytest.approx(noise.drift_g(150.0))
    assert noise.drift_g(0.0) == pytest.approx(0.0)


def test_envelope_matches_protocol_v1():
    shelf = Shelf.stocked(SPEC, 5)
    env = envelope(shelf, 350.0, traceparent="00-abc-def-01")
    assert env["schema_version"] == 1
    assert env["device_id"] == "shelf-a1"
    assert env["sku"] == "SKU-900"
    assert env["traceparent"] == "00-abc-def-01"
    assert env["readings"][0]["stream"] == "weight"
    assert env["readings"][0]["unit"] == "g"
    assert "fw_version" in env and "sent_at" in env


def test_sequence_numbers_are_monotonic_per_device():
    shelf = Shelf.stocked(SPEC, 5)
    seqs = [envelope(shelf, 350.0, traceparent="")["seq"] for _ in range(4)]
    assert seqs == [1, 2, 3, 4]


def test_topic_follows_the_site_zone_device_stream_taxonomy():
    assert topic_for(Shelf.stocked(SPEC, 1)) == "erp/hq/wh1/shelf-a1/weight"


def test_injection_creates_exactly_one_open_episode_at_a_time():
    """A second injection must not stack onto an unresolved divergence, or the
    oracle's ground-truth label would depend on arrival timing."""
    fleet = Fleet(rng=random.Random(7))
    shelf = fleet.add(Shelf.stocked(SPEC, 20))
    assert fleet.maybe_inject(shelf, rate=1.0) > 0
    assert fleet.maybe_inject(shelf, rate=1.0) == 0  # already diverged
    shelf.ledger_units = shelf.physical_units  # resolved
    assert fleet.maybe_inject(shelf, rate=1.0) > 0


def test_injection_never_fires_at_rate_zero():
    fleet = Fleet(rng=random.Random(7))
    shelf = fleet.add(Shelf.stocked(SPEC, 20))
    assert all(fleet.maybe_inject(shelf, rate=0.0) == 0 for _ in range(50))


def test_same_seed_reproduces_the_same_run():
    a = default_fleet(seed=99).tick(1.0, traceparent="", discrepancy_rate=0.5)
    b = default_fleet(seed=99).tick(1.0, traceparent="", discrepancy_rate=0.5)
    assert [e["readings"][0]["value"] for e in a] == [e["readings"][0]["value"] for e in b]


def test_default_fleet_uses_the_9xx_partition_to_protect_the_class_a_baseline():
    """Class C mutates stock; the Class-A saga must never read what Class C writes."""
    assert all(sku.startswith("SKU-9") for sku in default_fleet().shelves)


def test_a_fresh_fleet_continues_each_device_sequence_from_the_previous_one():
    # docs/iot/device-protocol.md: seq is strictly monotonic per device and survives
    # reboot. /oracle/reset rebuilds the fleet between repetitions; if seq restarted at 0
    # the edge's dedupe would drop every envelope as an already-seen duplicate until seq
    # passed the old high-water mark — a B7 run that measures nothing.
    from simulator import default_fleet

    old = default_fleet(seed=1, shelves=2, units=12)
    for _ in range(5):
        old.get("SKU-900").next_seq()
    old.get("SKU-901").next_seq()

    new = default_fleet(seed=1, shelves=2, units=12).continue_sequences(old)

    assert new.get("SKU-900").next_seq() == 6
    assert new.get("SKU-901").next_seq() == 2
    assert new.get("SKU-900").physical_units == 12      # state is fresh; only seq carries
