"""
Per-service reference levels learned from the stream being scored.

Why this exists. ``_DETECT_RULES`` is written entirely in ratios -- "cpu up ~2x+",
"p50/p99 latency up ~2x", "otherwise NORMAL (values near baseline)" -- but the
detector is handed absolute values and, in the fallback, compares them against
``_NORMAL_POINT``, which mirrors the *generator's* operating point. On the
deployed mesh those two disagree by orders of magnitude: the generator's normal
``metrics.cpu`` is 0.25 where the cluster idles at 0.016, and ``p99_latency`` 0.15
against a measured 0.0096. Every rule then reads as permanently satisfied or
permanently unsatisfiable depending on which side of the generator's baseline the
cluster happens to sit, and the model is asked to judge "near baseline" without
ever being told what baseline. A reference taken from the stream itself puts the
rules back into the units they were written in.

Two properties matter and both cost something:

  * **Label-blind.** Every window updates the reference, whatever its ground
    truth. Choosing "normal" windows by label would let the detector's evidence be
    selected by the answer it is being asked for -- the same leak
    ``_heuristic_named`` already avoids by refusing to read
    ``traces.error_spans``. The price is masking: a fault sustained for longer
    than the history window becomes the new normal. ``lag`` buys time before that
    happens, and ``window`` bounds how long it takes.

  * **Robust.** Median and median-absolute-deviation rather than mean and standard
    deviation, because the contaminating samples here are exactly the anomalies
    being looked for, and a mean would chase them.

The spread is measured, not assumed. ``_NORMAL_NOISE`` is 0.35 because that is the
generator's injected noise; real collectors are far noisier and not uniformly so
-- healthy trace p99 on this mesh swings better than 2x between consecutive
instants -- so a fixed sigma produces either constant false positives or none.
"""
from __future__ import annotations

from collections import defaultdict, deque
from statistics import median

# The rendering and ratio helpers live beside the detector that consumes them, so
# that ml.models keeps no dependency on streaming (which imports it).
from ml.models.llm_detector import baseline_ratio, describe_baselined  # noqa: F401

_EPS = 1e-12
# Floor on relative spread. Without it a signal that has been perfectly constant
# (threads on an idle service, err_rate pinned at 0) gets a zero denominator and
# any movement at all scores as infinitely many sigmas.
_MIN_SPREAD = 0.05


class RollingBaseline:
    """Rolling per-service, per-signal reference level.

    ``window`` samples of history per signal, of which the most recent ``lag`` are
    withheld from the reference so that a window is compared against conditions
    that predate it rather than against itself. Until ``min_samples`` have been
    seen for a service, ``reference`` returns None and callers fall back to their
    previous behaviour -- a baseline built from three windows is worse than no
    baseline, and silently pretending otherwise is how a detector ends up
    confidently wrong for its first minute.
    """

    def __init__(self, window: int = 60, lag: int = 6, min_samples: int = 12):
        if lag < 1:
            raise ValueError("lag must be >= 1 so a window never baselines itself")
        self.window = window
        self.lag = lag
        self.min_samples = min_samples
        self._hist: dict[str, dict[str, deque]] = defaultdict(dict)

    def observe(self, service: str, digest: dict) -> None:
        """Record one window's signals against its service."""
        h = self._hist[service]
        for k, v in digest.items():
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if fv != fv:                     # NaN: a histogram_quantile over an
                continue                     # empty bucket rate, not a reading
            if k not in h:
                h[k] = deque(maxlen=self.window + self.lag)
            h[k].append(fv)

    def forget(self, service: str) -> None:
        """Drop a service's history, so its reference is rebuilt from what follows."""
        self._hist.pop(service, None)

    def ready(self, service: str) -> bool:
        h = self._hist.get(service)
        if not h:
            return False
        return any(len(d) >= self.min_samples + self.lag for d in h.values())

    def reference(self, service: str) -> dict[str, tuple[float, float]] | None:
        """``{signal: (base, relative_spread)}``, or None until warm.

        Both are computed over the history *excluding* the newest ``lag`` samples.
        """
        h = self._hist.get(service)
        if not h:
            return None
        out: dict[str, tuple[float, float]] = {}
        for k, d in h.items():
            past = list(d)[:-self.lag]
            if len(past) < self.min_samples:
                continue
            base = median(past)
            if abs(base) <= _EPS:
                # A signal that is normally zero -- err_rate, oomkilled. There is no
                # meaningful ratio, so carry base 0 and let the caller treat any
                # lift as elevated rather than dividing by nothing.
                out[k] = (0.0, _MIN_SPREAD)
                continue
            mad = median([abs(x - base) for x in past])
            out[k] = (base, max(mad / abs(base), _MIN_SPREAD))
        return out or None

    # `baseline_ratio` and `describe_baselined` are re-exported from
    # ml.models.llm_detector above; import them from here or from there, but do not
    # grow a second copy -- the prompt's rendering and the heuristic's arithmetic
    # have to agree on what "Nx base" means.
