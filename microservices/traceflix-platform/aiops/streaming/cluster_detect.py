"""
Always-on anomaly detection on the DEPLOYED mesh -- the live counterpart of the
generated stream in streaming.live_detect.

The difference is where both halves of a scored window come from. On the ML and
LLM pages the engine invents the fault, so the signals must be invented too, and
the reported F1 is a statement about the generator. Here neither half is
invented: the telemetry is whatever PromQL/LogQL/TraceQL return for the running
services, and the label is read from the Chaos Mesh resources actually injected
into the cluster (collectors.chaos). What the page reports is therefore a
statement about the deployed system, which is the only place a claim about
observability in production can honestly come from.

Three consequences shape the design, and each is surfaced rather than hidden:

  * **Cadence is real.** A window costs a PromQL round trip per metric per
    service; the nine services are fetched concurrently, and instants are spaced
    by ``cadence`` seconds. This engine runs at a fraction of a window per
    second, not the four per second the generated pages sustain, and the rate
    control is therefore a cadence control.

  * **C1-C4, but not on the same training sample.** The restriction this engine
    used to carry -- C1 only -- was never about live collection, which serves all
    four pillars honestly: a window collected at the present instant carries
    genuine present-moment logs, traces and events. It was about the *training*
    sample, which was the historical replay caches, whose non-metric pillars hold
    values from replay time rather than from the episode they are labelled with.
    Fitting C2-C4 on those would train on telemetry that does not belong to its
    label. The engine has since collected its own windows at the present instant,
    so the restriction is now applied where it belongs -- to the windows, not to
    the page. ``eligible_origins`` admits a replayed window only to C1; C2-C4 are
    fitted on live-collected windows alone, and a configuration whose eligible
    pool is too thin is refused by name rather than quietly fitted on whatever is
    to hand. Provenance is a stamped column in the store, written by the code that
    knows how the window was collected, not a guess from the path a line was found
    in -- which is what it was when this rule was first written, and which would
    have silently relabelled the whole live pool had the file ever been moved.

  * **Scale, not shape, is what breaks a transferred model.** A detector fitted
    on the generator sees a normal `cpu` around 0.25; the deployed mesh idles two
    orders of magnitude below that, so a generated-data model scores live windows
    as uniformly normal. That is why the models here are refitted on live windows
    and why the page states how many it had.

The engine records every window it collects to the transactional store in
``streaming.window_store``, so the training set grows each time the page runs and
a later fit can be made on genuinely live data rather than on replayed episodes.
An instant commits whole or not at all, provenance is stamped by the writer
rather than inferred from a path, and the counting the page does on every poll is
answered in SQL instead of by materialising the store -- which, at nine windows
every ten seconds, is the difference between a poll that allocates nothing and
one that would have been holding gigabytes within the month.
"""
from __future__ import annotations

import bisect
import dataclasses
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

from collectors.chaos import active_faults_checked, chaos_reachable
from collectors.telemetry import LIVE, Window, collect_window
from ml.configs import CONFIGS, NAMESPACE, PROM_URL, SERVICES
from ml.features.build import build_features, split_xy
from .live_detect import LLMEngine, MLEngine
from .relative import fit_relative
from .window_store import FIT_CAP, KEEP_NORMAL, store

_CADENCE = 10.0            # seconds between collected instants
_MIN_TRAIN = 200           # windows below which a fit is not worth attempting
_MIN_ANOM = 20             # anomalous windows below which the same is true
_DEFAULT_CONFIG = "C1"     # the cheapest pool; every other one has to be earned
_TRUTH_TTL = 5.0           # seconds a ground-truth read is reused for
_PRUNE_EVERY = 3600.0      # seconds between retention passes over the store
# How long a service stays labelled with its fault after the Chaos Mesh resource
# is gone. The label is read from the CR and moves the instant it is deleted; the
# metrics are `rate(...[2m])` and lag it by the rate window plus a scrape, so the
# fault's clearest telemetry arrived *after* its label had ended and was scored
# as a false alarm, while the labelled windows looked healthy. Observed on
# 2026-09-16: review-service's latency_spike reached p99 0.225 s one window after
# the label cleared, against 0.04 s under the label. Applied when scoring and when
# fitting, never when storing: the store keeps what the CR said.
_LABEL_GRACE = float(os.getenv("TF_LABEL_GRACE", "150"))

# Which configurations a *historically reconstructed* window may be fitted under.
# ``collect_metrics_live`` takes an ``at`` timestamp, so the metric pillar of a
# replayed window belongs to the episode it is labelled with. The remaining
# pillars are not guaranteed to: ``collect_logs_live`` is not time-parameterised
# at all, and the trace and event collectors, which are now, were not necessarily
# so when the caches on disk were written -- and nothing in a cached window
# records which. Admitting replayed windows to C1 alone is the only rule that
# does not rest on an assumption about code that no longer exists.
_REPLAY_CONFIGS = frozenset({"C1"})

_AIOPS = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------- #
# training sample                                                              #
# --------------------------------------------------------------------------- #
def eligible_origins(config: str) -> tuple[str, ...]:
    """Which provenances a fit for ``config`` is allowed to draw on.

    Live-collected windows are eligible for every configuration. Replayed ones are
    eligible only for those in ``_REPLAY_CONFIGS``, because above C1 a replayed
    window contributes pillars that do not belong to its label -- which is not a
    weaker fit but a wrong one, and one that would show up as a *better* score
    rather than a worse one if the replay happened to run while a fault was live.

    The rule is expressed as a set of origins rather than as a list of windows on
    purpose: the store answers "how many, and how many anomalous" from an index,
    so the page can poll this as often as it likes without materialising anything.
    Only a fit ever turns an origin set into windows.
    """
    return ("live", "replay") if config in _REPLAY_CONFIGS else ("live",)


def apply_grace(windows: list[Window], grace: float = _LABEL_GRACE) -> list[Window]:
    """Relabel the normal windows that follow a fault on the same service.

    The fit-time half of ``_LABEL_GRACE``. A normal window within ``grace``
    seconds after an anomalous window of its own service takes that fault's
    label. Computed from the anomalous windows in the sample, which a fit always
    holds in full (``FIT_ANOM_CAP`` is above the store), so no episode end is
    missed. Measured from the last *labelled window* rather than from the CR's
    deletion, which the store does not record; the two differ by at most one
    collection cadence.
    """
    if grace <= 0:
        return windows
    ends: dict[str, list[tuple[float, str]]] = {}
    for w in windows:
        if w.fault != "normal":
            ends.setdefault(w.service, []).append((w.ts, w.fault))
    for v in ends.values():
        v.sort()
    out = []
    for w in windows:
        hits = ends.get(w.service)
        if w.fault == "normal" and hits:
            i = bisect.bisect_left(hits, (w.ts,)) - 1
            if i >= 0 and w.ts - hits[i][0] <= grace:
                w = dataclasses.replace(w, fault=hits[i][1])
        out.append(w)
    return out


def _shortfall(config: str, n: int, anom: int) -> str:
    """Why ``config`` cannot be fitted, in the terms the operator can act on."""
    pool = ("live-collected and replayed windows" if config in _REPLAY_CONFIGS
            else "live-collected windows only (a replayed window's non-metric "
                 "pillars do not belong to its label)")
    return (f"not enough training data for {config} ({CONFIGS[config].name}): "
            f"{n} windows, {anom} anomalous, drawn from {pool} — "
            f"need {_MIN_TRAIN}/{_MIN_ANOM}. Leave this page running to record "
            f"more, and inject faults while it does: "
            f"'make inject SVC=<svc> FAULT=<fault> DUR=300'.")


def config_catalogue() -> list[dict]:
    """C1-C4 with the training sample each one would actually get.

    The page renders straight from this, so a configuration it offers is one the
    engine has already confirmed it can fit -- rather than one the operator picks
    and is refused for reasons only the backend can see. Counting only: four
    ``sample_stats`` calls are four index lookups, which is what makes this safe
    to put on the poll path.
    """
    st = store()
    out = []
    for key, cfg in CONFIGS.items():
        origins = eligible_origins(key)
        n, anom = st.pool_stats(origins)
        sample = st.sample_stats(origins)
        out.append({
            "key": key, "name": cfg.name, "represents": cfg.represents,
            "pillars": list(cfg.signals),
            "windows": n, "anomalous": anom,
            "available": n >= _MIN_TRAIN and anom >= _MIN_ANOM,
            "pool": ("live + replay" if key in _REPLAY_CONFIGS else "live only"),
            "needed": {"windows": _MIN_TRAIN, "anomalous": _MIN_ANOM},
            # What the fit would actually see once the cap is applied, and what
            # stratifying to keep rare faults does to the base rate.
            "sample": sample,
        })
    return out


# --------------------------------------------------------------------------- #
# live window source                                                           #
# --------------------------------------------------------------------------- #
class _Truth:
    """Cached view of which service is under which fault.

    One API call per instant rather than one per service, and reused for
    ``_TRUTH_TTL`` so a fast cadence cannot turn the label lookup into the
    dominant cost of a window.
    """

    def __init__(self, namespace: str, grace: float = _LABEL_GRACE):
        self.namespace = namespace
        self.grace = grace
        self._at = 0.0
        self._map: dict[str, str] = {}
        self._seen: dict[str, tuple[float, str]] = {}   # service -> (last seen, fault)
        self.ok = False
        self._lock = threading.Lock()

    def get(self) -> dict[str, str]:
        """The faults injected right now, exactly as the CRs say."""
        with self._lock:
            now = time.time()
            if now - self._at > _TRUTH_TTL:
                # `ok` is refreshed on every read, never captured once at start-up:
                # RBAC can be granted (or revoked) while the engine runs, and a
                # flag fixed at fit time would keep reporting the state the engine
                # was born into long after it stopped being true.
                self.ok, self._map = active_faults_checked(self.namespace)
                self._at = now
                for svc, fault in self._map.items():
                    self._seen[svc] = (now, fault)
            return dict(self._map)

    def labels(self) -> dict[str, str]:
        """The faults a window is scored against: injected now, or within the
        grace period after the CR went away (see ``_LABEL_GRACE``)."""
        live = self.get()
        now = time.time()
        with self._lock:
            out = {svc: f for svc, (at, f) in self._seen.items()
                   if now - at <= self.grace}
        out.update(live)
        return out


def cluster_windows(cadence: float, truth: _Truth, record: bool = False,
                    batched: bool = False):
    """Yield real windows for the nine services, one instant at a time.

    With ``batched`` each instant is yielded as one list, so a scorer can take the
    nine services in a single pass. The yielded windows carry the scoring label
    (``_Truth.labels``, grace included); the stored ones carry what the CR said.

    Every window carries the fault Chaos Mesh has injected into its service at
    the moment of collection, or "normal". Collection is concurrent because it is
    entirely round-trip bound -- serially the nine services take most of a
    cadence between them, which would make the instant a range.

    With ``record``, the instant is committed to the store as one transaction
    *before* any of it is yielded. Both halves of that matter. One transaction,
    because the nine services of an instant are a single observation of the mesh
    and an interrupted write used to be able to leave four of them on disk under a
    timestamp that then looked complete. Before yielding, because a window that
    has been scored but not recorded is the one ordering a crash can lose
    silently: the page would have counted it and the training set would not.
    """
    if not LIVE:
        raise RuntimeError(
            "TF_LIVE=1 is required: refusing to present generated telemetry as "
            "the deployed cluster's")
    st = store() if record else None
    next_prune = time.time() + _PRUNE_EVERY
    while True:
        t0 = time.time()
        faults = truth.get()
        with ThreadPoolExecutor(max_workers=len(SERVICES)) as pool:
            futs = {pool.submit(collect_window, svc,
                                faults.get(svc, "normal"), t0, None): svc
                    for svc in SERVICES}
            out = []
            for fut in as_completed(futs):
                try:
                    out.append(fut.result())
                except Exception:
                    continue
        out.sort(key=lambda w: SERVICES.index(w.service))
        if st is not None:
            st.append(out, origin="live")
            if time.time() >= next_prune:
                # Retention is checked on the collection thread, hourly, so it
                # costs one COUNT when nothing is over budget -- which is the case
                # for the first several days of any run.
                st.prune()
                next_prune = time.time() + _PRUNE_EVERY
        scored = truth.labels()
        out = [w if w.fault != "normal" or w.service not in scored
               else dataclasses.replace(w, fault=scored[w.service]) for w in out]
        if batched:
            yield out
        else:
            yield from out
        time.sleep(max(0.0, cadence - (time.time() - t0)))


# --------------------------------------------------------------------------- #
# engine                                                                       #
# --------------------------------------------------------------------------- #
class ClusterEngine(MLEngine):
    """The ML page's detector line-up, fitted on live windows, scoring the mesh.

    Subclasses MLEngine on purpose: same six families, same feature builder, same
    scoring loop. Holding everything else fixed is what makes the two pages a
    controlled comparison -- generated stream versus deployed cluster -- rather
    than two unrelated dashboards.
    """

    name_ = "cluster"
    real_ = True

    def __init__(self, cadence: float = _CADENCE):
        # rate=0: the loop runs flat out and cluster_windows does the pacing, so
        # the engine blocks on collection rather than on a sleep it chose.
        super().__init__(rate=0.0)
        self.cadence = cadence
        self.config = _DEFAULT_CONFIG
        self.truth = _Truth(NAMESPACE)
        self.train_n = 0
        self.train_anom = 0
        self.train_faults: dict[str, int] = {}
        self.train_pool = ""
        self.train_sample: dict = {}
        self.train_cold = 0
        self.warming: list[str] = []
        self.cold_skipped = 0
        self._rel_rows: list = []
        self.config_error = ""
        self.chaos_ok, self.chaos_why = False, "not checked"

    def set_rate(self, rate: float) -> None:
        """The control is a cadence here, in seconds between instants."""
        self.cadence = max(1.0, min(float(rate), 300.0))

    def set_config(self, config: str) -> None:
        """Queue a switch to another observability configuration.

        Unlike the generated engine, this one can be asked for a configuration it
        has no honest training sample for, so the pool is checked here -- while a
        caller is still on the other end of the request and can be told why --
        rather than at the top of the next loop, where a refusal would surface as
        a dead page.
        """
        if config not in CONFIGS:
            raise ValueError(f"unknown config {config}")
        if config == self.config:
            return
        n, anom = store().pool_stats(eligible_origins(config))
        if n < _MIN_TRAIN or anom < _MIN_ANOM:
            raise ValueError(_shortfall(config, n, anom))
        self._pending_config = config

    def _tick(self) -> None:
        """Apply a queued configuration switch, and keep the old one if it fails.

        MLEngine commits the new configuration before fitting it, which is safe
        there because the generator can always produce a bootstrap sample. Here
        the fit can legitimately fail -- the eligible pool is finite and can be
        raced away between the check in ``set_config`` and this refit -- and a
        half-applied switch would leave the page scoring live windows with models
        fitted for a different feature vector. So the fit happens first and the
        configuration moves only if it returned.
        """
        pending = self._pending_config
        if not pending:
            return
        self._pending_config = None
        try:
            self._fit(pending)
        except Exception as e:
            self.config_error = f"{pending}: {e}"
            return                            # previous config and models still stand
        self.config, self.config_error = pending, ""
        with self._lock:
            self._reset_stats()
            self._history.clear()

    def _stream(self):
        return cluster_windows(self.cadence, self.truth, record=True, batched=True)

    def _score_item(self, item):
        # One pass per instant. Scoring the nine windows separately cost ~1.7 s
        # each (measured 2026-09-16, LSTM 1.15 s of it) and, because collection
        # waits on the scorer, stretched a 10 s cadence to 40-120 s -- so a 300 s
        # fault was seen two or three times.
        return self._score_batch(item) if item else []

    def _reset_stats(self) -> None:
        super()._reset_stats()
        self.cold_skipped = 0

    def _features(self, ws):
        """The configuration's raw block plus the baseline-relative block.

        The relative rows were computed by ``_score_batch``, which had to step the
        reference first to know which windows are warm.
        """
        X, y, _ = self._matrix(ws, self._rel_rows, self.config, self.rel.columns)
        return X, y

    @staticmethod
    def _matrix(ws, rel_rows, config, columns):
        """(X, y, feature names). Fit and scoring both build through here, so the
        column order the models were fitted on is the order they are served."""
        df = build_features(ws, CONFIGS[config])
        rel = pd.DataFrame(np.asarray(rel_rows, dtype=np.float32).reshape(
            len(ws), len(columns)), columns=columns)
        X, y, _, feats = split_xy(pd.concat([df, rel], axis=1))
        return X, y.astype(int), feats

    def _fit(self, config: str) -> None:
        """Fit on windows collected from the deployed mesh, never on the generator.

        Refuses rather than falls back. A model fitted on generated telemetry and
        pointed at the cluster does not degrade visibly -- it reports everything
        as normal, which looks like a healthy system rather than a detector fitted
        on the wrong distribution.

        This is the only place the store is turned into ``Window`` objects, and it
        is bounded when it does: ``sample`` returns at most ``FIT_CAP`` of them.
        The gate is checked against the *store*, not the sample, because the
        question "is there enough evidence to fit this configuration" is about
        what has been collected, not about how much of it one refit chooses to
        look at.
        """
        self.chaos_ok, self.chaos_why = chaos_reachable(NAMESPACE)
        st = store()
        # A `make live-replay` that finished while the backend was up has appended
        # to its checkpoint since the store last looked. Costs a stat per source
        # when nothing has changed, and reads only the new bytes when it has.
        st.sync_sources()
        origins = eligible_origins(config)
        n, anom = st.pool_stats(origins)
        if n < _MIN_TRAIN or anom < _MIN_ANOM:
            # Raised before the counters are updated, so a refused switch leaves
            # the page describing the training sample still in force rather than
            # the one it was denied.
            raise RuntimeError(_shortfall(config, n, anom))

        windows = st.sample(origins)           # stratified, capped, spread over time
        # Features first, from the raw labels' windows (the walk is label-blind);
        # the grace relabelling is a statement about which windows are faults.
        keep = {(w.service, w.ts) for w in windows}
        rel_rows, rel = fit_relative(st, origins, CONFIGS[config], keep)
        # Grace before the warm filter, so an episode whose last labelled window
        # is cold still extends its label into the warm windows after it.
        windows = apply_grace(windows)
        # Only windows whose service had a reference. A cold window's relative
        # block is all zeros by construction, and the cold windows in the store
        # are not a random draw: they are the heads of short, isolated episodes
        # (the July replays, the 1 Sep bursts), so all 61 in the 16 Sep sample were
        # anomalous and the fit learned "no reference yet" as a fault signature --
        # 147 false alarms in the 153 cold windows after a restart. Scoring skips
        # cold windows for the same reason (see `_score_batch`).
        n_all = len(windows)
        windows = [w for w in windows if rel_rows[(w.service, w.ts)][-1]]
        self.train_cold = n_all - len(windows)
        anom_warm = sum(1 for w in windows if w.fault != "normal")
        if len(windows) < _MIN_TRAIN or anom_warm < _MIN_ANOM:
            raise RuntimeError(
                f"not enough warm training data for {config}: {len(windows)} "
                f"windows, {anom_warm} anomalous once the {self.train_cold} "
                f"windows without a per-service reference are set aside -- need "
                f"{_MIN_TRAIN}/{_MIN_ANOM}. Faults injected into a running page "
                f"are warm; short replayed episodes are not.")
        self.train_n = len(windows)
        self.train_anom = sum(1 for w in windows if w.fault != "normal")
        self.train_faults = {}
        for w in windows:
            self.train_faults[w.fault] = self.train_faults.get(w.fault, 0) + 1
        self.train_pool = ("live-collected + replayed" if config in _REPLAY_CONFIGS
                           else "live-collected only")
        # What the store holds against what this fit saw. Only ever differs once
        # the cap binds, and then the page says so rather than reporting a sample
        # size that quietly stopped tracking the store.
        self.train_sample = st.sample_stats(origins)

        self._fit_on(windows, config, rel,
                     [rel_rows[(w.service, w.ts)] for w in windows])

    def _fit_on(self, windows: list[Window], config: str, rel, rel_rows) -> None:
        """MLEngine._fit's body, with the sample supplied rather than generated.

        Kept as an override point instead of a parameter on the parent so the two
        engines cannot accidentally share a training set: the whole distinction
        between the pages is which windows the models saw.

        Everything is built into locals and published in one go at the end. The
        parent assigns ``self.fitted`` as it goes, which is fine for a fit that
        only ever runs at start-up; here a fit also runs on a live configuration
        switch, and a model that raises half way through would otherwise leave the
        scoring loop holding some models for the new feature vector and some for
        the old.
        """
        from ml.models.detectors import BaselineModel, MultimodalFusion, TemporalModel
        from ml.models.online import OnlineModel
        from .live_detect import _PILLARS, _SEQ_LEN

        # The sequence number is bumped, not just the status: viewers are only
        # sent a snapshot when it moves, and a refit takes tens of seconds during
        # which the loop scores nothing. Without this the page sits on the last
        # scored window still captioned "watching the cluster" for half a minute
        # after someone asked it to switch.
        with self._lock:
            self._seq += 1
            self._state = {**self._state, "status": "training", "config": config,
                           "config_name": CONFIGS[config].name}
        X, y, feats = self._matrix(windows, rel_rows, config, rel.columns)

        t0 = time.perf_counter()
        fitted: dict = {}
        for k in self.keys:
            if k in ("rf", "gb", "xgb"):
                fitted[k] = BaselineModel(k, "binary").fit(X, y)
            elif k == "fusion":
                cols = {p: [i for i, n in enumerate(feats) if n.startswith(p + ".")]
                        for p in _PILLARS}
                fitted[k] = MultimodalFusion(
                    {p: c for p, c in cols.items() if c}, "binary").fit(X, y)
            elif k == "lstm":
                fitted[k] = TemporalModel(
                    n_features=X.shape[1], seq_len=_SEQ_LEN).fit(X, y)
        online = OnlineModel(n_features=X.shape[1]) if "online_sgd" in self.keys else None
        if online is not None:
            for i in range(len(X)):
                online.process_one(X[i], int(y[i]))

        for m in (fitted.get("rf"),
                  *(getattr(fitted.get("fusion"), "submodels", {}) or {}).values()):
            if m is not None and hasattr(m.model, "n_jobs"):
                m.model.n_jobs = 1

        from collections import deque
        self.fitted, self.online, self.rel = fitted, online, rel
        self.train_ms = round((time.perf_counter() - t0) * 1000, 1)
        self.n_features = int(X.shape[1])
        self.bootstrap_windows = len(windows)
        self.seq_buf = deque(X[-_SEQ_LEN:], maxlen=_SEQ_LEN)

    def _score_batch(self, ws):
        """Score the warm windows of an instant; hold the cold ones back.

        A service with no reference yet -- the first ``min_samples + lag``
        instants after start-up or after a gap, three minutes at the default
        cadence -- has no relative block, and the models were fitted without such
        windows. Counting a verdict on one would put a number on the page that the
        fit never learned to produce, so it is not scored and the page says how
        many are waiting instead. The reference still observes it.
        """
        rows = [self.rel.step(w) for w in ws]
        warm = [(w, r) for w, r in zip(ws, rows) if r[-1]]
        cold = {w.service for w, r in zip(ws, rows) if not r[-1]}
        self.warming = sorted(cold)
        self.cold_skipped += len(ws) - len(warm)
        if not warm:
            with self._lock:
                self._seq += 1
                self._state = {**self._state, "status": "live",
                               "baseline_warming": self.warming,
                               "cold_skipped": self.cold_skipped}
            return []
        self._rel_rows = [r for _, r in warm]
        faults = self.truth.get()
        return [self._annotate(body, point, faults)
                for body, point in super()._score_batch([w for w, _ in warm])]

    def _annotate(self, body, point, faults):
        body.update({
            "source": "cluster",
            "namespace": NAMESPACE,
            "prom_url": PROM_URL,
            "cadence_s": self.cadence,
            "label_grace_s": self.truth.grace,
            # Services whose per-service reference is still warming, and how many
            # windows have been held back unscored for that reason.
            "baseline_warming": self.warming,
            "cold_skipped": self.cold_skipped,
            # from the live read, not the fit-time probe
            "chaos_ok": self.truth.ok,
            "chaos_reason": "" if self.truth.ok else self.chaos_why,
            "active_faults": [{"service": s, "fault": f} for s, f in sorted(faults.items())],
            # Survives the next scored window, unlike anything put in `_state`
            # directly: the run loop replaces that wholesale from this body.
            "config_error": self.config_error,
            "training": {
                "windows": self.train_n,
                "anomalous": self.train_anom,
                "prevalence": round(self.train_anom / self.train_n, 4) if self.train_n else 0.0,
                "by_fault": self.train_faults,
                "cold_excluded": self.train_cold,
                "label_grace_s": self.truth.grace,
                "pool": self.train_pool,
                "capped": bool(self.train_sample.get("capped")),
                "store_windows": self.train_sample.get("store_windows", self.train_n),
                "store_anomalous": self.train_sample.get("store_anomalous", self.train_anom),
                "store_prevalence": self.train_sample.get("store_prevalence"),
                "cap": self.train_sample.get("cap"),
                "source": f"windows collected from this cluster ({self.train_pool})",
            },
        })
        return body, point


class LLMClusterEngine(LLMEngine):
    """The LLM page's detector, scoring the DEPLOYED mesh instead of the generator.

    Subclasses LLMEngine on purpose, exactly as ClusterEngine subclasses MLEngine:
    same detector, same signal digest, same prompt, same scoring loop. Only the
    window source changes, which is what makes the generated and live LLM arms a
    controlled comparison rather than two unrelated dashboards.

    Ground truth is read from the live Chaos Mesh resources per instant, not taken
    from an injected label. That distinction is the whole objection ``live_windows``
    raises against scoring real signals -- there the *requested* fault labels
    *observed* telemetry, so the reported F1 measures nothing -- and it is why this
    engine reuses ``cluster_windows`` rather than calling ``collect_window`` itself.

    Records nothing. The store is the ClusterEngine's growing training set, and
    although a second writer is now safe -- an instant is a transaction and the
    ``(service, ts)`` constraint would reject the duplicates rather than accept
    them -- it would still contribute windows the ML page then reports having
    fitted on. Being safe to do is not a reason to do it.
    """

    name_ = "llm"
    real_ = True

    def __init__(self, cadence: float = _CADENCE):
        # rate=0: the loop runs flat out and cluster_windows does the pacing, so the
        # engine blocks on collection rather than on a sleep it chose. If the model
        # is slower than the cadence -- likely for a CPU-only 3B over nine services
        # per instant -- the generator simply yields later; nothing queues up.
        super().__init__(rate=0.0)
        self.cadence = cadence
        # Reported, never applied: this detector is handed the whole window's
        # signal digest and has no feature selection to switch. The attribute
        # exists so `melt_info` can name a configuration for every engine.
        self.config = _DEFAULT_CONFIG
        self.truth = _Truth(NAMESPACE)

    def set_rate(self, rate: float) -> None:
        """The control is a cadence here, in seconds between instants."""
        self.cadence = max(1.0, min(float(rate), 300.0))

    def _stream(self):
        return cluster_windows(self.cadence, self.truth, record=False)

    def _score(self, w):
        body, point = super()._score(w)
        faults = self.truth.get()
        body.update({
            "source": "cluster",
            "namespace": NAMESPACE,
            "prom_url": PROM_URL,
            "cadence_s": self.cadence,
            "chaos_ok": self.truth.ok,
            "active_faults": [{"service": s, "fault": f} for s, f in sorted(faults.items())],
        })
        return body, point


def cluster_info() -> dict:
    """Status without starting a scoring loop, for the page's header.

    This runs on every poll of ``/api/live/cluster/info``, which is why nothing in
    it materialises a window. It used to re-read and re-parse every JSONL cache on
    disk into ``Window`` objects -- 5 MB at the time it was written, and 800 MB
    after four days of collection, per request, per open tab.
    """
    from .live_detect import get_engine, ml_catalogue

    eng = get_engine("cluster")
    # One read answers both questions, so the reported reachability and the
    # reported fault list cannot disagree with each other; chaos_reachable is
    # consulted only to explain a failure, never to decide one.
    ok, faults = active_faults_checked(NAMESPACE)
    why = "" if ok else chaos_reachable(NAMESPACE)[1]
    st = store()
    # Cheap enough for the poll path -- a stat per source, and a read only of what
    # has been appended -- and without it a replay that landed since start-up would
    # not appear in the counts until the next refit, so the page would keep
    # reporting a configuration as unavailable after the evidence for it arrived.
    st.sync_sources()
    by_origin = st.stats()
    config = getattr(eng, "config", _DEFAULT_CONFIG)
    n, anom = st.pool_stats(eligible_origins(config))
    snap = eng.snapshot()
    return {
        "source": "cluster",
        "live": LIVE,
        "namespace": NAMESPACE,
        "prom_url": PROM_URL,
        "config": config,
        # C1-C4 with the sample each would be fitted on, so the page can offer
        # only the ones the engine has already confirmed it can honestly fit.
        "configs": config_catalogue(),
        "config_error": getattr(eng, "config_error", ""),
        "cadence_s": getattr(eng, "cadence", _CADENCE),
        "chaos_ok": ok,
        "chaos_reason": why,
        "active_faults": [{"service": s, "fault": f}
                          for s, f in sorted(faults.items())] if ok else [],
        "detectors": ml_catalogue(),
        "training": {"windows": n, "anomalous": anom,
                     "live": by_origin["live"]["windows"],
                     "replay": by_origin["replay"]["windows"],
                     "pool": ("live-collected + replayed" if config in _REPLAY_CONFIGS
                              else "live-collected only"),
                     "needed": {"windows": _MIN_TRAIN, "anomalous": _MIN_ANOM}},
        # What the durable state actually is, so the page can say it rather than
        # name a path that stopped being the answer.
        "store": {
            "path": str(st.path.relative_to(_AIOPS)).replace("\\", "/"),
            "bytes": st.size_bytes(),
            "by_origin": by_origin,
            "fit_cap": FIT_CAP,
            "keep_normal": KEEP_NORMAL,
            "durability": "sqlite WAL, synchronous=FULL — one instant per commit",
        },
        "engine": snap.get("status"),
        "error": snap.get("error"),
    }
