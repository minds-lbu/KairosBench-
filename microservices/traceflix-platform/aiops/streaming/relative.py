"""
Baseline-relative features for the detectors that score the deployed mesh.

The tabular models on the Live Cluster page were handed absolute values pooled
over nine services whose healthy operating points differ by orders of magnitude
-- healthy p99 is 0.04 s on catalog and 2.3 s on gateway -- so "is this window
unusual" was a question a threshold on a raw column could not answer, and a
model fitted on three services' faults did not carry to the other six. The LLM
detector on the same page never had that problem, because it is told each value
as a multiple of that service's own recent level (``streaming.baseline``). This
module gives the tabular models the same view, from the same ``RollingBaseline``,
so the two detector families differ in the model and not in what they are shown.

Two properties are inherited from ``RollingBaseline`` and matter here too:

  * **Label-blind.** The reference is updated by every window whatever its label,
    so the features cannot be selected by the answer. A fault held for longer than
    the history is absorbed into the reference; that is a real limitation and the
    same one the LLM detector has.
  * **Contiguous.** A reference describes the minutes before a window, so it has
    to be walked in time order per service. A collection gap longer than
    ``_GAP_S`` (a restart, a campaign on another day) resets the service, because
    a reference from before the gap describes a mesh that may since have been
    redeployed -- the 16 Sep resource limits moved catalog's idle CPU, for one.

Only the pillars the active configuration permits are expanded, so C1 still sees
metrics alone and RQ1's contrast is untouched. Names are prefixed with their
pillar, which is what ``MultimodalFusion`` groups sub-model columns by.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from ml.configs import ObsConfig
from ml.features.build import LOG_FEATS, METRIC_FEATS, TRACE_FEATS
from .baseline import RollingBaseline

_GAP_S = 300.0          # a silence longer than this starts the service's reference over
_Z_CLIP = 50.0          # MAD units; beyond this the size carries no more information
_LR_CLIP = 10.0         # |log ratio| clip (e^10 ~ 22,000x)
_ABSENT = 1e-9

# Events are 0/1 counters with a base of zero almost always; their raw values
# already say everything a ratio would, so they are not expanded.
_SIGNALS: dict[str, tuple[str, ...]] = {
    "metrics": tuple(k for k in METRIC_FEATS if k != "mem_baseline_1h"),
    "logs": tuple(LOG_FEATS),
    "traces": tuple(TRACE_FEATS),
}


def _dev(v: float, ref: tuple[float, float] | None) -> tuple[float, float]:
    """(robust z, log ratio) of ``v`` against ``(base, relative_spread)``."""
    if ref is None:
        return 0.0, 0.0
    base, spread = ref
    if abs(base) <= _ABSENT:
        lifted = abs(v) > _ABSENT
        return (_Z_CLIP if lifted else 0.0), (_LR_CLIP if lifted else 0.0)
    z = (v - base) / (spread * abs(base))
    lr = math.log((abs(v) + _ABSENT) / abs(base))
    return (max(-_Z_CLIP, min(_Z_CLIP, z)), max(-_LR_CLIP, min(_LR_CLIP, lr)))


class RelativeFeatures:
    """Per-service rolling reference, turned into a feature block per window.

    One instance is one walk through time. The fit builds a fresh one over the
    whole eligible pool and hands it to the scoring loop, so scoring continues
    from the newest reference the store holds rather than starting cold.
    """

    def __init__(self, cfg: ObsConfig):
        self.pillars = tuple(p for p in _SIGNALS if p in cfg.signals)
        self.columns = [c for p in self.pillars for c in
                        [f"{p}.rz_{k}" for k in _SIGNALS[p]]
                        + [f"{p}.rlr_{k}" for k in _SIGNALS[p]]
                        + [f"{p}.rz_max", f"{p}.rz_n3"]] + ["metrics.rel_warm"]
        self._rb = RollingBaseline()
        self._last: dict[str, float] = {}

    def step(self, w) -> list[float]:
        """Observe one window and return its features, in ``columns`` order.

        Observe before referencing, exactly as the LLM engine does: ``lag``
        withholds the newest samples, so a window is never its own baseline.
        """
        last = self._last.get(w.service)
        if last is not None and (w.ts - last > _GAP_S or w.ts < last):
            self._rb.forget(w.service)
        self._last[w.service] = w.ts
        digest = {f"{p}.{k}": float(getattr(w, p).get(k, 0.0))
                  for p in self.pillars for k in _SIGNALS[p]}
        digest = {k: (0.0 if not math.isfinite(v) else v) for k, v in digest.items()}
        self._rb.observe(w.service, digest)
        ref = self._rb.reference(w.service) or {}
        out: list[float] = []
        for p in self.pillars:
            zs, lrs = [], []
            for k in _SIGNALS[p]:
                key = f"{p}.{k}"
                z, lr = _dev(digest[key], ref.get(key))
                zs.append(z)
                lrs.append(lr)
            absz = [abs(z) for z in zs]
            out += zs + lrs + [max(absz), float(sum(a > 3.0 for a in absz))]
        out.append(1.0 if ref else 0.0)
        return out

    def frame(self, windows) -> pd.DataFrame:
        """Features for ``windows``, observed in the order given."""
        rows = [self.step(w) for w in windows]
        return pd.DataFrame(np.asarray(rows, dtype=np.float32).reshape(
            len(rows), len(self.columns)), columns=self.columns)


def fit_relative(store, origins, cfg: ObsConfig, keep: set[tuple[str, float]]):
    """Walk the whole eligible pool once; return (features for ``keep``, walker).

    The sample a fit sees is stratified -- every fault, the newest normals -- so it
    has holes exactly where a reference needs history. The walk is over the full
    pool instead, and only the rows the sample kept are held. The walker comes
    back positioned at each service's newest stored window, ready to score.
    """
    rel = RelativeFeatures(cfg)
    kept: dict[tuple[str, float], list[float]] = {}
    for w in store.iter_signals(origins):
        f = rel.step(w)
        if (w.service, w.ts) in keep:
            kept[(w.service, w.ts)] = f
    return kept, rel
