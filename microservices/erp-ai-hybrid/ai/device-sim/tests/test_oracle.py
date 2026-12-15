"""Unit tests for the ground-truth oracle — the correctness half of the experiment."""
import pytest
from oracle import (
    COUNT_THRESHOLD_UNITS,
    Decision,
    DivergenceTracker,
    Oracle,
    expected_action,
    wilson_interval,
)
from simulator import Action, Shelf, ShelfSpec

SPEC = ShelfSpec(sku="SKU-900", device_id="shelf-a1", unit_mass_g=50.0)


def shelf_with(unscanned: int, stock: int = 20) -> Shelf:
    s = Shelf.stocked(SPEC, stock)
    if unscanned:
        s.pick(abs(unscanned), scanned=False)
    return s


def test_no_unscanned_movement_means_the_divergence_is_sensor_error():
    """The case a fixed threshold gets wrong under drift, and the reason C1 exists."""
    assert expected_action(shelf_with(0)) is Action.IGNORE


def test_a_pick_in_flight_should_be_ignored_even_though_belief_and_truth_differ():
    """The label follows shrinkage, not the raw gap. A fixed instantaneous threshold
    must get this wrong; C1 can get it right from the reading history and the scan
    window in the policy corpus. This asymmetry is the C0-vs-C1 experiment."""
    s = Shelf.stocked(SPEC, 20)
    s.begin_pick(1, t_s=0.0)
    assert s.unscanned_delta == -1
    assert expected_action(s) is Action.IGNORE


def test_shrinkage_hidden_behind_a_pick_is_still_adjustable():
    s = Shelf.stocked(SPEC, 20)
    s.pick(1, scanned=False)
    s.begin_pick(1, t_s=0.0)
    assert s.unscanned_delta == -2
    assert expected_action(s) is Action.ADJUST


def test_small_shrinkage_should_be_book_adjusted():
    assert expected_action(shelf_with(1)) is Action.ADJUST
    assert expected_action(shelf_with(COUNT_THRESHOLD_UNITS - 1)) is Action.ADJUST


def test_large_shrinkage_should_be_physically_recounted_not_silently_adjusted():
    assert expected_action(shelf_with(COUNT_THRESHOLD_UNITS)) is Action.FLAG_FOR_COUNT
    assert expected_action(shelf_with(COUNT_THRESHOLD_UNITS + 5)) is Action.FLAG_FOR_COUNT


def decision(action: Action, request_class: str = "C1", degraded: bool = False) -> Decision:
    return Decision(sku="SKU-900", action=action, source="AI",
                    request_class=request_class, degraded=degraded)


def test_oracle_scores_a_matching_decision_as_correct():
    o = Oracle()
    assert o.score(decision(Action.ADJUST), Action.ADJUST) is True
    assert o.report()["accuracy"] == pytest.approx(1.0)


def test_oracle_scores_a_mismatched_decision_as_incorrect():
    o = Oracle()
    assert o.score(decision(Action.ADJUST), Action.IGNORE) is False
    report = o.report()
    assert report["accuracy"] == pytest.approx(0.0)
    assert report["confusion"]["IGNORE->ADJUST"] == 1


def test_accuracy_is_reported_per_request_class_so_c0_and_c1_are_comparable():
    o = Oracle()
    o.score(decision(Action.ADJUST, "C0"), Action.ADJUST)
    o.score(decision(Action.ADJUST, "C0"), Action.IGNORE)
    o.score(decision(Action.IGNORE, "C1"), Action.IGNORE)
    per_class = o.report()["per_request_class"]
    assert per_class["C0"]["accuracy"] == pytest.approx(0.5)
    assert per_class["C1"]["accuracy"] == pytest.approx(1.0)


def test_degraded_decisions_are_counted_so_fail_open_has_a_visible_price():
    o = Oracle()
    o.score(decision(Action.IGNORE, degraded=True), Action.ADJUST)
    assert o.report()["degraded_decisions"] == 1


def test_wilson_interval_stays_inside_zero_one_near_perfect_accuracy():
    lo, hi = wilson_interval(20, 20)
    assert 0.0 <= lo <= hi <= 1.0
    assert hi == pytest.approx(1.0)


def test_wilson_interval_of_no_observations_is_degenerate():
    assert wilson_interval(0, 0) == (0.0, 0.0)


def test_divergence_integral_accumulates_unit_minutes():
    t = DivergenceTracker()
    t.sample(0.0, belief_units=10, truth_units=10)     # establishes t0, no area yet
    t.sample(60.0, belief_units=10, truth_units=8)     # 2 units over the last 60 s
    assert t.report()["belief_truth_divergence_unit_minutes"] == pytest.approx(2.0)
    assert t.report()["peak_divergence_units"] == pytest.approx(2.0)


def test_a_reconciled_shelf_accrues_no_divergence():
    t = DivergenceTracker()
    t.sample(0.0, 10, 10)
    t.sample(120.0, 10, 10)
    assert t.report()["belief_truth_divergence_unit_minutes"] == pytest.approx(0.0)
