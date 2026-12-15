"""
RootCauseLocaliser — correlation-based root cause ranking.

Maintains a sliding window of observations per (service, metric, statistic),
where metric is the Prometheus metric family the feature window was computed
from and statistic one of the window statistics (avg_value, max_value,
rate_of_change). When asked to localise, it correlates every buffered trajectory
against the window-mean trajectory of the anomalous stream and ranks by absolute
Pearson correlation.

Buffers used to be keyed by (service, statistic) only, so each service's buffer
interleaved every metric family in arrival order -- memory bytes, CPU fraction
and request counts in one series -- and the correlation was taken over that mix.
Keying by metric family keeps each trajectory a single quantity over time.

Components are named '<service>.<metric>:<statistic>'. Service names contain no
dots and Prometheus metric names contain none either, so the service is always
the text before the first dot, which is what the decision engine and the
evaluation scorer both rely on.
"""

from __future__ import annotations

import collections
import logging
import math
import threading
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

WINDOW_SIZE = 100  # observations per (service, metric, statistic)
REFERENCE_STAT = "avg_value"


@dataclass
class RootCauseEntry:
    component: str
    weight: float


def _component(service: str, metric: str, stat: str) -> str:
    return f"{service}.{metric}:{stat}"


class RootCauseLocaliser:
    """
    Thread-safe sliding-window correlator.

    Usage:
        localiser.observe(service, metric, stat, value)   # feed new data
        entries = localiser.localise(service, metric, features)
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._windows: dict[tuple[str, str, str], collections.deque[float]] = (
            collections.defaultdict(lambda: collections.deque(maxlen=WINDOW_SIZE))
        )

    def observe(self, service: str, metric: str, stat: str, value: float) -> None:
        """Record a new observation for (service, metric, statistic)."""
        with self._lock:
            self._windows[(service, metric, stat)].append(value)

    def localise(self, service: str, metric: str,
                 features: dict[str, Any]) -> list[RootCauseEntry]:
        """
        Rank every buffered (service, metric, statistic) trajectory by absolute
        Pearson correlation against the window-mean trajectory of the anomalous
        stream (service, metric). Returns at most ten entries, strongest first.
        """
        ref_key = (service, metric, REFERENCE_STAT)
        with self._lock:
            ref_series = list(self._windows.get(ref_key, []))
            if len(ref_series) < 3:
                return self._heuristic_fallback(service, features)

            results: list[RootCauseEntry] = []
            for key, window in self._windows.items():
                if key == ref_key:
                    continue  # skip the reference series itself
                series = list(window)
                min_len = min(len(ref_series), len(series))
                if min_len < 3:
                    continue
                r = pearson_correlation(ref_series[-min_len:], series[-min_len:])
                if math.isnan(r):
                    continue
                results.append(RootCauseEntry(component=_component(*key),
                                              weight=round(abs(r), 4)))

        if not results:
            return self._heuristic_fallback(service, features)
        results.sort(key=lambda e: e.weight, reverse=True)
        return results[:10]

    @staticmethod
    def _heuristic_fallback(service: str, features: dict[str, Any]) -> list[RootCauseEntry]:
        """
        When not enough history is available, construct a single entry
        pointing at the service itself with a weight derived from anomaly score.
        """
        score = float(features.get("anomaly_score", 0.5))
        return [RootCauseEntry(component=service, weight=round(score, 4))]


def pearson_correlation(x: list[float], y: list[float]) -> float:
    """Compute Pearson r between two equal-length lists."""
    n = len(x)
    if n < 2:
        return float("nan")
    mean_x = sum(x) / n
    mean_y = sum(y) / n
    num = sum((xi - mean_x) * (yi - mean_y) for xi, yi in zip(x, y))
    den_x = math.sqrt(sum((xi - mean_x) ** 2 for xi in x))
    den_y = math.sqrt(sum((yi - mean_y) ** 2 for yi in y))
    if den_x == 0 or den_y == 0:
        return float("nan")
    return num / (den_x * den_y)
