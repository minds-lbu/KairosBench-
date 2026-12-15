"""
AnomalyDetector — IsolationForest scoring calibrated on the deployment's own baseline.

Each (service, metric) stream has its own scale: JVM memory is ~1e8 bytes,
process CPU is a fraction, request counters run into the thousands. One forest
over raw vectors would score every high-magnitude stream as an outlier, so every
window is first standardised against that stream's own recent normal windows,
and the forest is fitted on the pooled standardised baseline.

Earlier versions fitted the forest on 500 synthetic draws around [1, 1.5, 0, 10]
and never refitted it, because nothing called the update endpoint. Real feature
vectors sat far outside that distribution, so ~97% of windows scored above 0.5
(run 20260909T185752Z-103d54) and the incident stream was noise. Nothing synthetic
remains: until a stream and the forest are calibrated, score() returns None and
the caller publishes nothing.

Lifecycle:
  * warm-up   every stream collects WARMUP_PER_KEY windows; once MIN_FIT_SAMPLES
              pooled windows exist across warmed streams, the forest is fitted.
  * scoring   score = clamp(0.5 - decision_function(z), 0, 1), z standardised
              per stream; a window is flagged when score > THRESHOLD.
  * baseline  unflagged windows join their stream's rolling baseline
              (BASELINE_PER_KEY most recent); the forest is refitted every
              REFIT_EVERY baseline additions. Flagged windows never enter it, so
              a fault does not teach the detector that the fault is normal.
"""

from __future__ import annotations

import collections
import logging
import os
import threading
from typing import Any

import numpy as np
from sklearn.ensemble import IsolationForest

logger = logging.getLogger(__name__)

# Feature order must match across all calls.
FEATURE_KEYS = [
    "avg_value",
    "max_value",
    "rate_of_change",
    "sample_count",
]

CONTAMINATION    = float(os.getenv("CONTAMINATION", "0.05"))
THRESHOLD        = 0.5   # score > THRESHOLD  <=>  decision_function < 0
WARMUP_PER_KEY   = int(os.getenv("DETECTOR_WARMUP_PER_KEY", "10"))
MIN_FIT_SAMPLES  = int(os.getenv("DETECTOR_MIN_FIT_SAMPLES", "100"))
BASELINE_PER_KEY = int(os.getenv("DETECTOR_BASELINE_PER_KEY", "60"))
REFIT_EVERY      = int(os.getenv("DETECTOR_REFIT_EVERY", "100"))
N_ESTIMATORS     = 100
SEED             = 42


def _extract_vector(features: dict[str, Any]) -> np.ndarray:
    """Extract a fixed-length feature vector from a feature dict."""
    return np.array([float(features.get(k, 0.0)) for k in FEATURE_KEYS], dtype=np.float64)


class AnomalyDetector:
    """
    Thread-safe IsolationForest over per-stream standardised feature windows.

    score(key, features) -> float in [0, 1] (higher = more anomalous), or None
    while the stream or the forest is still calibrating.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model: IsolationForest | None = None
        # key -> deque of raw baseline vectors (unflagged windows only)
        self._baseline: dict[str, collections.deque[np.ndarray]] = (
            collections.defaultdict(lambda: collections.deque(maxlen=BASELINE_PER_KEY))
        )
        self._stats: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        self._added_since_fit = 0
        self._outcome_labels: collections.Counter[str] = collections.Counter()

    # ── public API ────────────────────────────────────────────────────────────

    def load_or_bootstrap(self) -> None:
        """Kept for the service's startup hook. There is no persisted or
        synthetic model: calibration happens on the live stream."""
        logger.info(
            "AnomalyDetector calibrating on live baseline: %d windows per stream, "
            ">= %d pooled before the first fit", WARMUP_PER_KEY, MIN_FIT_SAMPLES)

    @property
    def ready(self) -> bool:
        with self._lock:
            return self._model is not None

    def score(self, key: str, features: dict[str, Any]) -> float | None:
        """Score one window of stream `key`, and update the baseline.

        Returns None while the stream has fewer than WARMUP_PER_KEY baseline
        windows or the forest has not been fitted yet; such windows are added to
        the baseline, since during warm-up there is nothing to judge them by.
        """
        x = _extract_vector(features)
        with self._lock:
            calibrated = self._model is not None and key in self._stats
            if not calibrated:
                self._add_baseline(key, x)
                if self._model is None and self._pooled_size() >= MIN_FIT_SAMPLES:
                    self._refit()
                return None

            z = self._standardise(key, x)
            raw = float(self._model.decision_function(z.reshape(1, -1))[0])
            score = max(0.0, min(1.0, 0.5 - raw))
            if score <= THRESHOLD:
                self._add_baseline(key, x)
                if self._added_since_fit >= REFIT_EVERY:
                    self._refit()
            return score

    def update(self, features: dict[str, Any], label: str) -> None:
        """Record an operator/remediation outcome label.

        Outcomes describe what an action did to the service level; they are not
        feature windows, so they are counted for the record but not fitted on.
        """
        with self._lock:
            self._outcome_labels[label] += 1

    # ── private (called under lock) ─────────────────────────────────────────

    def _add_baseline(self, key: str, x: np.ndarray) -> None:
        buf = self._baseline[key]
        buf.append(x)
        self._added_since_fit += 1
        if len(buf) >= WARMUP_PER_KEY:
            arr = np.vstack(buf)
            sd = arr.std(axis=0)
            sd[sd == 0] = 1.0
            self._stats[key] = (arr.mean(axis=0), sd)

    def _standardise(self, key: str, x: np.ndarray) -> np.ndarray:
        mu, sd = self._stats[key]
        return (x - mu) / sd

    def _pooled_size(self) -> int:
        return sum(len(self._baseline[k]) for k in self._stats)

    def _refit(self) -> None:
        rows = [self._standardise(k, x) for k in self._stats for x in self._baseline[k]]
        if len(rows) < MIN_FIT_SAMPLES:
            return
        try:
            model = IsolationForest(n_estimators=N_ESTIMATORS,
                                    contamination=CONTAMINATION, random_state=SEED)
            model.fit(np.vstack(rows))
            first = self._model is None
            self._model = model
            self._added_since_fit = 0
            logger.info("IsolationForest %s on %d baseline windows from %d streams",
                        "fitted" if first else "refitted", len(rows), len(self._stats))
        except Exception as exc:  # keep serving the previous model
            logger.error("Refit failed: %s", exc)
