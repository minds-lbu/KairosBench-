"""
device-sim ground-truth oracle (stdlib-only).

This module is what makes the IoT extension a *correctness* experiment rather than
another latency experiment. Because the simulator knows whether an unscanned movement
actually happened, it can label the correct resolution for every discrepancy — so C0
and C1 decisions become scoreable, and `fail_open` acquires a measurable price.

Two families of measurement (docs/iot/metrics-addendum.md, RQ4):

  * **Decision accuracy** — agreement with the labelled correct action, reported as a
    proportion with a Wilson interval (not the latency machinery).
  * **Belief–truth divergence** — the time integral of |ERP on-hand − physical truth|
    in unit·minutes: the headline cost-of-outage number.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

from simulator import Action, Shelf

#: A divergence at or above this many units is too large to silently correct; the
#: correct response is a physical recount, not a book adjustment. Matches the
#: threshold stated in data/knowledge/inventory-tolerance.md so C1's retrieved
#: policy and the oracle's label agree.
COUNT_THRESHOLD_UNITS = 3


def expected_action(shelf: Shelf, count_threshold: int = COUNT_THRESHOLD_UNITS) -> Action:
    """
    The ground-truth correct resolution, derived from what *physically* happened.

    Labelled on :pyattr:`Shelf.shrinkage`, **not** on the raw belief−truth gap. The two
    differ exactly when a pick is in flight: stock has left the shelf but the gate scan
    has not landed yet, so the ledger is stale and will correct itself. The right
    answer there is IGNORE, and an instantaneous weight reading cannot tell that case
    apart from real shrinkage — which is the whole reason C1 can beat C0.
    """
    delta = abs(shelf.shrinkage)
    if delta == 0:
        return Action.IGNORE
    if delta >= count_threshold:
        return Action.FLAG_FOR_COUNT
    return Action.ADJUST


@dataclass(frozen=True)
class Decision:
    """A resolution reported back on actuation.results."""

    sku: str
    action: Action
    source: str  # "RULE" (C0) | "AI" (C1) | "NONE" (fail_closed: nothing decided)
    request_class: str  # "C0" | "C1"
    degraded: bool = False


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """
    Wilson score interval for a proportion. Used instead of a normal approximation
    because accuracy runs near 1.0 where the normal interval overshoots past 1 and
    reviewers notice.
    """
    if total == 0:
        return (0.0, 0.0)
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


@dataclass
class Oracle:
    """Accumulates scored decisions for one run."""

    total: int = 0
    correct: int = 0
    degraded: int = 0
    by_class: Counter = field(default_factory=Counter)
    correct_by_class: Counter = field(default_factory=Counter)
    #: (expected, actual) pairs — the confusion matrix, keyed as "EXPECTED->ACTUAL".
    confusion: Counter = field(default_factory=Counter)

    def score(self, decision: Decision, expected: Action) -> bool:
        hit = decision.action == expected
        self.total += 1
        self.by_class[decision.request_class] += 1
        if hit:
            self.correct += 1
            self.correct_by_class[decision.request_class] += 1
        if decision.degraded:
            self.degraded += 1
        self.confusion[f"{expected.value}->{decision.action.value}"] += 1
        return hit

    def report(self) -> dict:
        lo, hi = wilson_interval(self.correct, self.total)
        per_class = {
            k: {
                "decisions": n,
                "correct": self.correct_by_class[k],
                "accuracy": (self.correct_by_class[k] / n) if n else 0.0,
                "wilson_ci": list(wilson_interval(self.correct_by_class[k], n)),
            }
            for k, n in self.by_class.items()
        }
        return {
            "decisions": self.total,
            "correct": self.correct,
            "accuracy": (self.correct / self.total) if self.total else 0.0,
            "wilson_ci": [lo, hi],
            "degraded_decisions": self.degraded,
            "per_request_class": per_class,
            "confusion": dict(self.confusion),
        }


@dataclass
class DivergenceTracker:
    """
    Time integral of |belief − truth| in **unit·minutes**.

    Sampled by the caller at a fixed cadence; each sample is rectangle-integrated over
    the interval since the previous one. Under `fail_closed` an AI outage leaves
    discrepancies unresolved, so this quantity grows without bound — that growth rate,
    not the request error rate, is the real cost of the mode.
    """

    unit_minutes: float = 0.0
    samples: int = 0
    peak_units: float = 0.0
    _last_t_s: float | None = None

    def sample(self, t_s: float, belief_units: float, truth_units: float) -> None:
        gap = abs(belief_units - truth_units)
        self.peak_units = max(self.peak_units, gap)
        if self._last_t_s is not None and t_s > self._last_t_s:
            self.unit_minutes += gap * (t_s - self._last_t_s) / 60.0
        self._last_t_s = t_s
        self.samples += 1

    def report(self) -> dict:
        return {
            "belief_truth_divergence_unit_minutes": round(self.unit_minutes, 4),
            "peak_divergence_units": round(self.peak_units, 3),
            "samples": self.samples,
        }
