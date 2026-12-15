#!/usr/bin/env python3
"""
Score a measured campaign: RQ1-RQ4 on telemetry collected from the cluster.

The offline counterpart of this file is ``online_vs_offline.py``, which scores a
stream ``ml/drift.py`` generated. Everything here reads
``data/campaign_windows_v3.jsonl`` -- windows ``streaming/record_campaign.py``
collected from the deployed mesh, labelled at the instant of collection from the
Chaos Mesh resources actually injected, and tagged with the operating point
``faults/run_campaign.py`` had the cluster in.

Three things follow from the data being measured rather than generated, and they
are the reason this is a separate module rather than a flag on the old one:

  * **The drift schedule is read, not chosen.** ``regime`` is a column. The static
    policy trains on R0 and every policy is scored on the R1--R3 stream, so the
    train/test boundary is an operational fact rather than an index into an array.
  * **The drift amplitude is measured, not set.** ``regime_shift`` reports, per
    regime, the geometric-mean ratio of each drifting field's healthy mean against
    its R0 healthy mean. That is the x-axis the generated study swept as a free
    parameter ``rho``; here it is an observation, and the frozen model's F1 is
    plotted against it.
  * **Nothing is held outside the drift.** The generator deliberately exempted
    error signals from the regime transformation, which is much of why traces
    looked drift-robust. Real error rates do whatever they do.

Usage:
    python -m ml.experiments.live_campaign --out data/results_campaign
    python -m ml.experiments.live_campaign --rq rq1 --out data/results_campaign
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import (f1_score, precision_score, recall_score,
                             roc_auc_score)
from sklearn.model_selection import train_test_split

from collectors.telemetry import Window
from durability import atomic_csv, atomic_json, iter_jsonl
from ..configs import CONFIGS, DEPENDENCIES, SERVICES
from ..features.build import build_features, split_xy
from ..models.detectors import BaselineModel
from ..models.online import OnlineModel

REGIME_ORDER = ["R0", "R1", "R2", "R3"]
# Fields the operating point moves. Mirrors ml/drift.py's _DRIFT_FIELDS so the
# measured shift is comparable with the multipliers that module applied -- except
# that here error signals are included, because nothing exempted them.
_SHIFT_FIELDS = [("metrics", f) for f in
                 ("req_rate", "p50_latency", "p99_latency", "cpu", "mem",
                  "gc_pause", "threads")] + \
                [("logs", f) for f in ("log_volume", "request_logs")] + \
                [("traces", f) for f in ("trace_count", "mean_span_ms",
                                         "p99_span_ms")]


# --------------------------------------------------------------------------- #
# loading                                                                      #
# --------------------------------------------------------------------------- #
def load_campaign(path: Path, drop_unknown: bool = True):
    """Windows and their regime tags, de-duplicated and in time order.

    De-duplication is on (service, instant): the recorder appends, and a restart
    re-opens the same file, so an instant collected either side of a restart can
    appear twice. Counted twice it would inflate whatever it agrees with.

    Held once, not three times. This used to build a dict of every parsed record,
    then a sorted list of the same records, then the ``Window`` objects, with all
    three live at the peak -- four times the file's size in dicts alone. The
    filter and the conversion now happen as each record is read, so the only
    thing that survives the loop is what the caller asked for. A thirty-hour
    campaign is 17 MB on disk; the shape matters because the recorder does not
    stop there, and neither does the file.
    """
    keep: dict[tuple[str, str], tuple[str, Window]] = {}
    for d in iter_jsonl(path):
        regime = d.get("regime", "?")
        if drop_unknown and regime not in REGIME_ORDER:
            # `?` means the recorder could not read the operating point. Those
            # windows cannot be assigned to train or test, and guessing is worse
            # than losing them.
            continue
        try:
            key = (d["service"], f'{d["ts"]:.3f}')
            w = Window(**{k: v for k, v in d.items() if k != "regime"})
        except (KeyError, TypeError):
            continue                          # a record from an older schema
        keep[key] = (regime, w)               # last writer wins, as before
    pairs = sorted(keep.values(), key=lambda rw: (rw[1].ts, rw[1].service))
    keep.clear()
    windows = [w for _r, w in pairs]
    regimes = np.array([r for r, _w in pairs])
    return windows, regimes


def describe(windows, regimes) -> dict:
    y = np.array([w.fault != "normal" for w in windows], dtype=int)
    out = {
        "windows": len(windows),
        "anomalous": int(y.sum()),
        "prevalence": float(y.mean()) if len(y) else 0.0,
        "by_regime": {r: int((regimes == r).sum()) for r in REGIME_ORDER},
        "anomalous_by_regime": {
            r: int(y[regimes == r].sum()) for r in REGIME_ORDER},
        "by_fault": dict(Counter(w.fault for w in windows)),
        "by_service": dict(Counter(w.service for w in windows)),
        "hours": ((windows[-1].ts - windows[0].ts) / 3600) if windows else 0.0,
    }
    prev = out["prevalence"]
    # The floor a detector must beat to have done anything at all: alarm on
    # everything. Reported next to every F1 because at this prevalence it is not
    # obviously low.
    out["always_alarm_f1"] = float(2 * prev / (1 + prev)) if prev else 0.0
    return out


# --------------------------------------------------------------------------- #
# the measured drift amplitude                                                 #
# --------------------------------------------------------------------------- #
def regime_shift(windows, regimes) -> dict:
    """How far each regime moved the *healthy* operating point, per R0.

    Computed on normal windows only: this is virtual drift, a shift in P(x) with
    the labels unchanged, so a fault window would confound the fault's own
    signature into it. The summary is the geometric mean over fields, which is
    the same statistic ``ml/drift.py:mean_amplitude`` reported for the generated
    regimes -- so the measured x-axis and the swept one are read the same way.
    """
    base = {}
    out = {}
    for reg in REGIME_ORDER:
        sel = [w for w, r in zip(windows, regimes)
               if r == reg and w.fault == "normal"]
        if not sel:
            continue
        means = {}
        for pillar, field in _SHIFT_FIELDS:
            vals = [getattr(w, pillar).get(field, 0.0) for w in sel]
            means[f"{pillar}.{field}"] = float(np.mean(vals)) if vals else 0.0
        if reg == "R0":
            base = means
            out[reg] = {"n_normal": len(sel), "shift": 1.0, "fields": {}}
            continue
        ratios = {k: (v / base[k]) for k, v in means.items()
                  if base.get(k, 0.0) > 0 and v > 0}
        vals = list(ratios.values())
        logs = np.log(vals) if vals else np.array([])
        geo = float(np.exp(np.mean(logs))) if vals else 1.0
        # The headline. A *signed* geometric mean cancels opposing movements, and
        # a real operation moves signals in opposite directions: the measured
        # latency regression multiplies p50 by 13 while dropping log volume to a
        # third of baseline, because slower responses complete fewer requests.
        # Averaged with sign that regime reports 0.96x -- no drift at all -- for a
        # feature vector that has been thrown across the space. Averaging the
        # *magnitude* of each log-ratio measures displacement irrespective of
        # direction, which is what a decision boundary actually experiences.
        #
        # A generator whose regime factors are all >= 1 cannot produce this shape,
        # so the distinction never arises there.
        mag = float(np.exp(np.mean(np.abs(logs)))) if vals else 1.0
        # A single geometric mean cannot distinguish a regime that moves every
        # signal a little from one that moves two signals a great deal, and the
        # two are different kinds of drift for a detector: the first displaces the
        # whole feature vector, the second rotates it. A latency regression is the
        # second kind, so reporting only `shift` would make it look like no drift
        # at all. `moved` and `shift_moved` describe the shape.
        moved = {k: v for k, v in ratios.items() if v > 1.2 or v < 1 / 1.2}
        geo_moved = (float(np.exp(np.mean(np.log(list(moved.values())))))
                     if moved else 1.0)
        out[reg] = {
            "n_normal": len(sel),
            "shift": mag,                       # displacement, direction-agnostic
            "shift_signed": geo,                # net, cancels opposing movements
            "shift_moved": geo_moved,           # signed, over those that moved
            "n_moved": len(moved),
            "n_fields": len(ratios),
            "max_field": (max(ratios.items(), key=lambda kv: abs(np.log(kv[1])))
                          if ratios else None),
            "fields": {k: round(v, 3) for k, v in sorted(
                ratios.items(), key=lambda kv: -abs(np.log(kv[1])))},
        }
    return out


# --------------------------------------------------------------------------- #
# scoring helpers                                                              #
# --------------------------------------------------------------------------- #
def _metrics(yt, yp, ypos=None) -> dict:
    out = {"precision": float(precision_score(yt, yp, zero_division=0)),
           "recall": float(recall_score(yt, yp, zero_division=0)),
           "f1": float(f1_score(yt, yp, zero_division=0))}
    out["auc_roc"] = (float(roc_auc_score(yt, ypos))
                      if ypos is not None and len(set(yt)) > 1 else float("nan"))
    return out


def _matrix(windows, cfg_key):
    df = build_features(windows, CONFIGS[cfg_key])
    X, y, _, feats = split_xy(df)
    return np.asarray(X, dtype=float), np.asarray(y, dtype=int), feats


def _split_by_regime(regimes):
    train = regimes == "R0"
    test = np.isin(regimes, ["R1", "R2", "R3"])
    return train, test


# --------------------------------------------------------------------------- #
# RQ1 / RQ3                                                                    #
# --------------------------------------------------------------------------- #
def rq1_rq3(windows, regimes, retrain_every=500, train_window=2880,
            preds_out: list | None = None, cost_out: list | None = None):
    """Every policy at every configuration, on the measured stream.

    RQ1 reads the columns: the deployable continual-learning detector by
    configuration, plus a held-out R0 slice as the stationary reference.
    RQ3 reads the rows: static / periodic / online at a fixed configuration.
    One pass produces both, on identical windows, which is what makes the two
    questions comparable rather than two experiments that happen to agree.
    """
    tr_mask, te_mask = _split_by_regime(regimes)
    rows = []

    def keep(cfg, policy, yt, yp, ypos, regs):
        """Retain per-window predictions so derived tables need no refit."""
        if preds_out is None:
            return
        for i in range(len(yt)):
            preds_out.append({"config": cfg, "policy": policy,
                              "regime": regs[i], "y": int(yt[i]),
                              "pred": int(yp[i]),
                              "prob": float(ypos[i]) if ypos is not None else 0.0})

    for cfg_key in ("C1", "C2", "C3", "C4"):
        X, y, feats = _matrix(windows, cfg_key)
        Xtr_all, ytr_all = X[tr_mask], y[tr_mask]
        Xte, yte = X[te_mask], y[te_mask]
        # Guarded rather than assumed: this harness is run repeatedly against a
        # campaign still in flight, and a partial file can hold a class with one
        # or two members. Stratified splitting raises on that, which would abort
        # the whole sweep instead of skipping the cell that is not yet scorable.
        n_pos_tr, n_pos_te = int(ytr_all.sum()), int(yte.sum())
        if min(n_pos_tr, len(ytr_all) - n_pos_tr) < 4 or n_pos_te < 2:
            print(f"[!] {cfg_key}: too few examples "
                  f"(train +{n_pos_tr}/-{len(ytr_all) - n_pos_tr}, "
                  f"test +{n_pos_te}) -- skipping")
            continue

        reg_te = regimes[te_mask]

        # Stationary reference: a held-out slice of R0, the regime the static
        # model is fitted on. This is the number the snapshot literature reports.
        Xa, Xb, ya, yb = train_test_split(
            Xtr_all, ytr_all, test_size=0.3, random_state=0, stratify=ytr_all)
        ref = BaselineModel("rf", "binary").fit(Xa, ya)
        pr = ref.predict_proba(Xb)
        rows.append({"config": cfg_key, "policy": "reference_R0_heldout",
                     "n_feat": len(feats), "n_test": len(yb),
                     **_metrics(yb, ref.predict(Xb),
                                pr[:, 1] if pr.ndim > 1 else pr.ravel())})

        # All-regimes static reference: a single boundary fitted on windows drawn
        # from *every* operating point, including ones it would not have seen in
        # deployment. It is not a policy -- it knows the future -- but it bounds
        # what any single static boundary could achieve if the drift were known in
        # advance. If a continually-updated detector beats it, the failure of the
        # frozen model is not that it was fitted on the wrong regime but that one
        # boundary is the wrong object.
        #
        # Fitted on half of all windows and scored on the R1-R3 windows outside
        # that half, so it is a bound rather than a memorisation of the test set.
        rs = np.random.default_rng(0)
        pick = rs.random(len(y)) < 0.5
        te_idx = np.flatnonzero(te_mask & ~pick)
        if len(set(y[pick])) > 1 and len(set(y[te_idx])) > 1:
            full = BaselineModel("rf", "binary").fit(X[pick], y[pick])
            pr = full.predict_proba(X[te_idx])
            rows.append({"config": cfg_key, "policy": "all_regimes_reference",
                         "n_feat": len(feats), "n_test": len(te_idx),
                         **_metrics(y[te_idx], full.predict(X[te_idx]),
                                    pr[:, 1] if pr.ndim > 1 else pr.ravel())})

        # Static: fitted once on all of R0, never updated, scored on R1-R3.
        t0 = time.perf_counter()
        stat = BaselineModel("rf", "binary").fit(Xtr_all, ytr_all)
        fit_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        sp = stat.predict(Xte)
        pred_s = time.perf_counter() - t0
        pr = stat.predict_proba(Xte)
        pos = pr[:, 1] if pr.ndim > 1 else pr.ravel()
        rows.append({"config": cfg_key, "policy": "static", "n_feat": len(feats),
                     "n_test": len(yte), **_metrics(yte, sp, pos)})
        keep(cfg_key, "static", yte, sp, pos, reg_te)
        _cost(cost_out, cfg_key, "static", fit_s, pred_s, len(yte),
              refits=1, retained=len(ytr_all), model=stat)

        # Periodic: same family, same features, refit on a schedule. The clean
        # contrast -- it differs from static in exactly one thing.
        t0 = time.perf_counter()
        preds, probas = _periodic(Xtr_all, ytr_all, Xte, yte,
                                  retrain_every, train_window)
        per_s = time.perf_counter() - t0
        rows.append({"config": cfg_key, "policy": "periodic", "n_feat": len(feats),
                     "n_test": len(yte), **_metrics(yte, preds, probas)})
        keep(cfg_key, "periodic", yte, preds, probas, reg_te)
        _cost(cost_out, cfg_key, "periodic", per_s, per_s, len(yte),
              refits=1 + len(yte) // max(1, retrain_every),
              retained=train_window, model=None)

        # Periodic, regime-aware: the same scheduled refit, but the buffer is
        # drawn from windows recorded under the *current* operating point rather
        # than from the most recent ones whatever their regime.
        #
        # This exists to test whether the plain periodic result is a finding or an
        # artefact of how the campaign is scheduled. Operating points are visited
        # in interleaved rounds (which is what stops regime being confounded with
        # time), so "the last B labelled windows" spans several of them and a
        # refit trains on a mixture. Under a blocked schedule the same buffer
        # would be almost entirely the current regime. If the regime-aware variant
        # recovers and the plain one does not, the flat periodic row belongs to
        # the schedule; if neither recovers, scheduled refitting genuinely does
        # not answer this drift.
        preds_ra, probas_ra = _periodic(
            Xtr_all, ytr_all, Xte, yte, retrain_every, train_window,
            regimes_te=regimes[te_mask])
        rows.append({"config": cfg_key, "policy": "periodic_regime_aware",
                     "n_feat": len(feats), "n_test": len(yte),
                     **_metrics(yte, preds_ra, probas_ra)})
        keep(cfg_key, "periodic_regime_aware", yte, preds_ra, probas_ra, reg_te)

        # Online: prequential, warmed on R0 then test-before-train through R1-R3.
        on = OnlineModel(n_features=X.shape[1])
        for i in range(len(ytr_all)):
            on.process_one(Xtr_all[i], int(ytr_all[i]))
        op = np.zeros(len(yte), dtype=int)
        opr = np.zeros(len(yte), dtype=float)
        t0 = time.perf_counter()
        for i in range(len(yte)):
            op[i], opr[i] = on.process_one(Xte[i], int(yte[i]))
        on_s = time.perf_counter() - t0
        rows.append({"config": cfg_key, "policy": "online", "n_feat": len(feats),
                     "n_test": len(yte), **_metrics(yte, op, opr)})
        keep(cfg_key, "online", yte, op, opr, reg_te)
        # The online learner retains no history: its state is the weight vector
        # and the running moments, which is the structural claim the cost table
        # makes and the one that does not depend on this machine.
        _cost(cost_out, cfg_key, "online", 0.0, on_s, len(yte),
              refits=0, retained=0, model=on)

        # Oracle recalibration: the frozen model's own scores, thresholded with
        # the benefit of the test labels. If this does not recover the static
        # model, its boundary is the wrong *shape* and no amount of re-tuning in
        # production would have saved it.
        best = max(((f1_score(yte, (pos >= t).astype(int), zero_division=0), t)
                    for t in np.unique(np.round(pos, 3))), default=(0.0, 0.5))
        orc = (pos >= best[1]).astype(int)
        rows.append({"config": cfg_key, "policy": "static_oracle_threshold",
                     "n_feat": len(feats), "n_test": len(yte),
                     **_metrics(yte, orc, pos),
                     "threshold": float(best[1])})
        keep(cfg_key, "static_oracle_threshold", yte, orc, pos, reg_te)
    return pd.DataFrame(rows)


def per_regime(preds: pd.DataFrame) -> pd.DataFrame:
    """F1 per (policy, configuration, regime), from the retained predictions.

    The stream's three operating points are not equally hard and are not equally
    far from R0 (\\S regime_shift), so a single number over R1--R3 averages away
    the thing the study is about.
    """
    rows = []
    for (cfg, pol, reg), g in preds.groupby(["config", "policy", "regime"]):
        if len(g) < 30 or g["y"].nunique() < 2:
            continue
        rows.append({"config": cfg, "policy": pol, "regime": reg,
                     "n": len(g), "positives": int(g["y"].sum()),
                     "f1": float(f1_score(g["y"], g["pred"], zero_division=0))})
    return pd.DataFrame(rows)


#: Consecutive windows of one service overlap heavily -- the metric and log
#: pillars summarise a 120 s lookback and the trace pillar 300 s, sampled every
#: 15 s -- so roughly twenty successive windows of a service share most of their
#: data. The stream interleaves the nine services, putting that dependence at lag
#: nine, so a block must span about 9 x 20 rows to contain it.
_BLOCK = 180


def bootstrap_spread(preds: pd.DataFrame, n_boot: int = 200, seed: int = 42,
                     block: int = _BLOCK) -> pd.DataFrame:
    """F1 mean and spread by a *moving-block* resample of the scored stream.

    This replaces the seed replication the generated study could run cheaply. One
    measured campaign cannot be re-seeded -- re-running it means driving the
    cluster for another day -- so what is reported is *sampling* variability: how
    far the figure would move had the campaign sampled a different stretch of
    stream. It is not run-to-run variability, which would need repeated campaigns.

    The blocks are the point. Resampling windows independently would assume they
    are exchangeable, and they are not: each window summarises a lookback far
    longer than the interval between windows, so neighbours are largely the same
    measurement taken twice. An i.i.d. bootstrap over such a stream reports an
    interval far narrower than the evidence supports, and would have let us claim
    a precision the campaign has not earned. Resampling contiguous blocks keeps
    the dependence inside the resampled unit.
    """
    rng = np.random.default_rng(seed)
    rows = []
    for (cfg, pol), g in preds.groupby(["config", "policy"]):
        y = g["y"].to_numpy()
        p = g["pred"].to_numpy()
        n = len(y)
        if n < 4 * block or y.sum() < 5:
            continue
        n_blocks = max(1, n // block)
        starts = np.arange(0, n - block + 1)
        vals = []
        for _ in range(n_boot):
            picks = rng.choice(starts, n_blocks, replace=True)
            idx = np.concatenate([np.arange(s, s + block) for s in picks])
            if y[idx].sum() == 0:
                continue
            vals.append(f1_score(y[idx], p[idx], zero_division=0))
        if not vals:
            continue
        rows.append({"config": cfg, "policy": pol, "n": n, "block": block,
                     "f1_mean": float(np.mean(vals)),
                     "f1_sd": float(np.std(vals)),
                     "f1_lo": float(np.percentile(vals, 2.5)),
                     "f1_hi": float(np.percentile(vals, 97.5))})
    return pd.DataFrame(rows)


def _footprint_kb(model) -> float:
    """Serialised size of whatever the policy must keep in memory to score."""
    import pickle
    try:
        return len(pickle.dumps(model)) / 1024.0
    except Exception:
        return float("nan")


def _cost(out: list | None, cfg: str, policy: str, fit_s: float, score_s: float,
          n: int, refits: int, retained: int, model) -> None:
    """Record what a policy costs to operate, structurally and in wall clock.

    The wall-clock columns are properties of one machine and one pass and should
    be read only as an order of magnitude. The structural columns -- how many
    refits the policy performs, how many labelled windows it must retain, and how
    large its state is -- follow from the policy itself and reproduce exactly.
    The cost argument in the paper rests on those.
    """
    if out is None:
        return
    out.append({
        "config": cfg, "policy": policy,
        "refits": refits,
        "retained_windows": retained,
        "footprint_kb": _footprint_kb(model) if model is not None else float("nan"),
        "fit_seconds": round(fit_s, 3),
        "score_ms_per_window": round(1000 * score_s / max(1, n), 4),
    })


def _periodic(Xtr, ytr, Xte, yte, retrain_every, train_window, regimes_te=None):
    """Scheduled refit over the test stream, prequential at segment granularity.

    With ``regimes_te`` the refit buffer is restricted to windows recorded under
    the operating point in force at the refit instant, instead of simply the most
    recent ``train_window``. See the call site for why both are reported.
    """
    X = np.vstack([Xtr, Xte])
    y = np.concatenate([ytr, yte])
    n0 = len(ytr)
    preds = np.zeros(len(yte), dtype=int)
    probas = np.zeros(len(yte), dtype=float)
    model = BaselineModel("rf", "binary").fit(Xtr, ytr)
    i = 0
    while i < len(yte):
        j = min(len(yte), i + retrain_every)
        preds[i:j] = model.predict(Xte[i:j])
        pr = model.predict_proba(Xte[i:j])
        probas[i:j] = pr[:, 1] if pr.ndim > 1 else pr.ravel()
        if j < len(yte):
            if regimes_te is None:
                hi = n0 + j
                lo = max(0, hi - train_window)
                sel = np.arange(lo, hi)
            else:
                # windows of the current regime, most recent first, capped at the
                # same budget so the two variants retain equally much history
                cur = regimes_te[j - 1]
                same = np.flatnonzero(regimes_te[:j] == cur)
                sel = n0 + same[-train_window:]
            if len(sel) > 10 and len(set(y[sel])) > 1:
                model = BaselineModel("rf", "binary").fit(X[sel], y[sel])
        i = j
    return preds, probas


# --------------------------------------------------------------------------- #
# RQ4                                                                          #
# --------------------------------------------------------------------------- #
def rq4(windows, regimes, configs=("C1", "C2", "C3", "C4")) -> pd.DataFrame:
    """Model families at every configuration, not only at C4.

    The generated study ran the family comparison at C4 alone and then used its
    winner for the static and periodic policies at C1--C4 -- a choice justified at
    one point on the completeness axis and applied along all of it. The five
    feature-based families are cheap enough to run at every configuration, so the
    justification is measured rather than extrapolated. The LLM detector is not:
    it reads raw signals at seconds per window, and stays at C4.
    """
    tr_mask, _ = _split_by_regime(regimes)
    rows = []
    for cfg_key in configs:
        X, y, feats = _matrix(windows, cfg_key)
        Xr, yr = X[tr_mask], y[tr_mask]
        if len(set(yr)) < 2:
            continue
        Xa, Xb, ya, yb = train_test_split(
            Xr, yr, test_size=0.3, random_state=0, stratify=yr)
        for kind, label in (("rf", "Random Forest"),
                            ("gb", "Gradient Boosting A"),
                            ("xgb", "Gradient Boosting B")):
            m = BaselineModel(kind, "binary").fit(Xa, ya)
            pr = m.predict_proba(Xb)
            rows.append({"config": cfg_key, "family": label,
                         "n_test": len(yb),
                         **_metrics(yb, m.predict(Xb),
                                    pr[:, 1] if pr.ndim > 1 else pr.ravel())})
        try:
            from ..models.detectors import TemporalModel
            # Per-service sequences, unlike the generated study. There the stream
            # interleaved the nine services, so consecutive rows belonged to
            # different pods and the LSTM scored below the trivial floor -- a
            # mis-specification, not a finding about temporal models. Ordering by
            # service and then time gives it the sequence it exists to exploit.
            rows.append(_lstm_row(windows, regimes, cfg_key))
        except Exception as e:
            rows.append({"config": cfg_key, "family": "LSTM (temporal)",
                         "note": f"unavailable: {type(e).__name__}"})
    return pd.DataFrame(rows)


def _lstm_row(windows, regimes, cfg_key) -> dict:
    from ..models.detectors import TemporalModel
    tr_mask, _ = _split_by_regime(regimes)
    idx = [i for i, m in enumerate(tr_mask) if m]
    # sort by (service, ts) so a sequence is one pod's history
    idx.sort(key=lambda i: (windows[i].service, windows[i].ts))
    sub = [windows[i] for i in idx]
    X, y, _ = _matrix(sub, cfg_key)
    cut = int(len(y) * 0.7)
    m = TemporalModel(n_features=X.shape[1])
    m.fit(X[:cut], y[:cut])
    pred = m.predict(X[cut:])
    return {"config": cfg_key, "family": "LSTM (temporal)",
            "n_test": int(len(y) - cut),
            **_metrics(y[cut:], pred), "note": "per-service sequences"}


# --------------------------------------------------------------------------- #
# RQ2                                                                          #
# --------------------------------------------------------------------------- #
_WEIGHTS = {"metrics.err_rate": 3.0, "metrics.p99_latency": 1.5,
            "metrics.gc_pause": 1.0, "metrics.cpu": 1.0,
            "logs.error_logs": 1.5, "traces.error_spans": 4.0}


def rq2(windows, regimes, labels_csv: Path) -> pd.DataFrame:
    """Top-1 localisation, C2 against C3, flat ranker against graph-aware.

    No propagating generator and no background-error parameter beta. In a real
    mesh a caller whose dependency fails errors on its own account, and the mesh
    has whatever background error rate it has -- which is the quantity the
    generated study had to invent and sweep. Here it is a property of the system,
    reported rather than chosen.
    """
    eps = pd.read_csv(labels_csv)
    eps = eps[(eps.fault != "normal") & (eps.end_ts - eps.start_ts > 1)]
    by_ts = defaultdict(list)
    for w in windows:
        by_ts[w.service].append(w)
    baselines = service_baselines(windows, regimes)
    ep_regime = {}
    for ep in eps.itertuples():
        mid = (ep.start_ts + ep.end_ts) / 2
        near = [r for w, r in zip(windows, regimes)
                if abs(w.ts - mid) < 120]
        ep_regime[ep.Index] = Counter(near).most_common(1)[0][0] if near else "R0"

    rows = []
    for cfg_key in ("C2", "C3"):
        for ranker in ("flat", "graph"):
            hits = tot = 0
            for ep in eps.itertuples():
                reg = ep_regime.get(ep.Index, "R0")
                scores = {}
                for svc in SERVICES:
                    ws = [w for w in by_ts.get(svc, [])
                          if ep.start_ts <= w.ts <= ep.end_ts]
                    if not ws:
                        continue
                    scores[svc] = _score(ws, cfg_key, baselines, reg, svc)
                if len(scores) < 2:
                    continue
                if ranker == "graph":
                    scores = {s: v - max((scores.get(c, 0.0)
                                          for c in DEPENDENCIES.get(s, [])),
                                         default=0.0)
                              for s, v in scores.items()}
                top = max(scores, key=scores.get)
                hits += int(top == ep.root_cause)
                tot += 1
            rows.append({"config": cfg_key, "ranker": ranker,
                         "episodes": tot,
                         "top1": (hits / tot) if tot else float("nan")})
    return pd.DataFrame(rows)


def service_baselines(windows, regimes) -> dict:
    """Per-service, per-regime healthy mean and spread for each indicted feature.

    Localisation on a real mesh cannot rank services by raw magnitude, which is
    what a generated study can get away with: there every service shares a
    nominal operating point, so the largest value is the most disturbed one. Here
    the nine services differ by orders of magnitude when perfectly healthy---one
    gateway carries a tenth of its requests as errors and tens of error logs a
    minute as a matter of course, while a leaf carries none---so a raw ranker
    returns the busiest service every time, whatever is at fault. Measured
    against the campaign, it put the true origin third to fifth and scored top-1
    of zero, below chance.

    Scoring the \\emph{deviation} from each service's own healthy baseline is what
    the task actually asks: not which service is noisiest, but which has departed
    furthest from its own normal.
    """
    out: dict = {}
    for reg in REGIME_ORDER:
        for svc in SERVICES:
            ws = [w for w, r in zip(windows, regimes)
                  if r == reg and w.service == svc and w.fault == "normal"]
            if not ws:
                continue
            stats = {}
            for key in _WEIGHTS:
                pillar, field = key.split(".")
                vals = np.array([getattr(w, pillar).get(field, 0.0) for w in ws],
                                dtype=float)
                # A floor on the spread keeps a feature that is *always* zero when
                # healthy -- error spans on a quiet leaf -- from turning its first
                # non-zero reading into an unbounded z-score.
                stats[key] = (float(vals.mean()),
                              max(float(vals.std()), 1e-3, 0.05 * abs(float(vals.mean()))))
            out[(reg, svc)] = stats
    return out


def _score(ws, cfg_key, baselines=None, regime="R0", service=None) -> float:
    """Weighted deviation of an episode's windows from the service's own baseline.

    Falls back to raw magnitude only when no baseline exists for this
    (regime, service) -- which means the service was never observed healthy in
    that regime, and any ranking involving it is unreliable anyway.
    """
    sig = CONFIGS[cfg_key].signals
    stats = (baselines or {}).get((regime, service)) if service else None
    tot = 0.0
    for key, wgt in _WEIGHTS.items():
        pillar, field = key.split(".")
        if pillar not in sig:
            continue
        obs = float(np.mean([getattr(w, pillar).get(field, 0.0) for w in ws]))
        if stats and key in stats:
            mu, sd = stats[key]
            # one-sided: only departures *upward* indict a service
            tot += wgt * max(0.0, (obs - mu) / sd)
        else:
            tot += wgt * obs
    return tot


# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser()
    # v2 by default. The v1 file's trace pillar is unusable -- `trace_count` was
    # pinned at the Tempo search limit and `error_spans` was structurally zero --
    # so mixing the two would put a discontinuity in three features at a point in
    # time, which is precisely where the regime boundaries also fall.
    ap.add_argument("--windows", default="data/campaign_windows_v3.jsonl")
    ap.add_argument("--labels", default="data/labels_campaign.csv")
    ap.add_argument("--out", default="data/results_campaign")
    ap.add_argument("--rq", default="all",
                    choices=["all", "describe", "rq1", "rq2", "rq4", "shift"])
    args = ap.parse_args()

    root = Path(__file__).resolve().parents[2]
    out = root / args.out
    out.mkdir(parents=True, exist_ok=True)
    windows, regimes = load_campaign(root / args.windows)

    desc = describe(windows, regimes)
    print(json.dumps(desc, indent=2))
    atomic_json(out / "campaign_summary.json", desc)
    if args.rq == "describe":
        return

    shift = regime_shift(windows, regimes)
    atomic_json(out / "regime_shift.json", shift)
    print("\n[*] measured operating-point shift per regime")
    for r, d in shift.items():
        if r == "R0":
            print(f"    {r}: baseline           (n_normal={d['n_normal']})")
            continue
        mx = d.get("max_field")
        print(f"    {r}: displacement {d['shift']:.3f}x  "
              f"(net {d['shift_signed']:.3f}x, {d['n_moved']}/{d['n_fields']} "
              f"signals moved, n_normal={d['n_normal']})")
        if mx:
            print(f"        largest: {mx[0]} {mx[1]:.2f}x")
        for k, v in list(d["fields"].items())[:5]:
            print(f"          {k:28} {v:6.2f}x")
    if args.rq == "shift":
        return

    if args.rq in ("all", "rq1"):
        preds_rows: list = []
        cost_rows: list = []
        df = rq1_rq3(windows, regimes, preds_out=preds_rows, cost_out=cost_rows)
        atomic_csv(df, out / "rq1_rq3_live.csv")
        print("\n[*] RQ1/RQ3\n", df.to_string(index=False))

        # Everything below is post-processing of the predictions that pass
        # produced, so the per-regime breakdown, the spread and the cost table
        # all describe the same fits rather than four separate ones.
        if preds_rows:
            preds = pd.DataFrame(preds_rows)
            atomic_csv(preds, out / "predictions_live.csv")
            pr = per_regime(preds)
            atomic_csv(pr, out / "rq3_regime_live.csv")
            print("\n[*] RQ3 by regime\n",
                  pr.pivot_table(index=["config", "policy"], columns="regime",
                                 values="f1").round(3).to_string())
            bs = bootstrap_spread(preds)
            atomic_csv(bs, out / "rq3_spread_live.csv")
            print("\n[*] F1 spread (bootstrap over scored windows)\n",
                  bs.round(4).to_string(index=False))
        if cost_rows:
            cdf = pd.DataFrame(cost_rows)
            atomic_csv(cdf, out / "rq3_cost_live.csv")
            print("\n[*] operational cost\n", cdf.to_string(index=False))
    if args.rq in ("all", "rq4"):
        df = rq4(windows, regimes)
        atomic_csv(df, out / "rq4_live.csv")
        print("\n[*] RQ4\n", df.to_string(index=False))
    if args.rq in ("all", "rq2"):
        lp = root / args.labels
        if lp.exists():
            df = rq2(windows, regimes, lp)
            atomic_csv(df, out / "rq2_live.csv")
            print("\n[*] RQ2\n", df.to_string(index=False))
    print(f"\n[*] -> {out}")


if __name__ == "__main__":
    main()
