#!/usr/bin/env python3
"""The learning-policy grid, run properly: every family under every policy.

This replaces the comparison the study could previously make. There, the static
and periodic arms were Random Forests and the online arm a linear model updated by
SGD, so the policy contrast was confounded with model family and with
normalisation -- a Random Forest cannot be updated on one window without a full
refit, so no single family occupied all three policies and the reader was asked to
accept a caveat instead of a control.

The fix is to choose families that *can* occupy all three. An Adaptive Random
Forest, a Hoeffding Adaptive Tree and a Gaussian Naive Bayes are all natively
incremental, and each also has a well-defined batch reading: train it by streaming
a fixed buffer, then stop. So for these families

    static    stream R0 once, then freeze
    periodic  discard and re-train on the recent buffer every tau windows
    online    keep learning from every window, test-before-train

differ in *when the model may learn* and in nothing else. Family, features,
preprocessing and the scored windows are identical down the column, which is what
makes the policy axis a controlled contrast rather than a comparison of detectors.

Two families are deliberately not incremental and are reported for reference:

  * **Random Forest** -- the batch baseline the earlier comparison used. It appears
    under static and periodic and is *absent* under online, because it cannot be
    updated per window. Showing the gap rather than filling it silently is the
    point.
  * **Isolation Forest** -- an unsupervised detector, named in the background as a
    standard baseline and never previously run. It needs no labels at all, which
    is the property that matters: every other policy here assumes a label arrives
    in time to learn from, and in production labels arrive late or not at all.

Also reported per cell: **detection delay**, the windows and seconds from a fault
entering a service to the detector's first alarm on it. Accuracy over a stream
says nothing about whether an alarm arrives while the incident is still running,
and the paper claims a real-time setting.

    python -m ml.experiments.policy_grid --out data/results_campaign
    python -m ml.experiments.policy_grid --configs C4 --families arf,hat
"""
from __future__ import annotations

import argparse
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.metrics import (f1_score, precision_score, recall_score,
                             roc_auc_score)
from sklearn.naive_bayes import GaussianNB
from sklearn.preprocessing import StandardScaler

from durability import atomic_csv
from ..configs import CONFIGS
from ..features.build import build_features, split_xy
from .live_campaign import REGIME_ORDER, load_campaign

warnings.filterwarnings("ignore", category=UserWarning)

CADENCE_S = 15.0        # seconds between consecutive windows of one service


# --------------------------------------------------------------------------- #
# adapters: one interface over sklearn and river                              #
# --------------------------------------------------------------------------- #
class _Learner:
    """Uniform interface: reset, learn_one, fit_batch, predict, score.

    The policies below drive every family through this, so a policy's behaviour
    cannot differ between families by accident.
    """

    incremental = False
    needs_labels = True

    def reset(self): raise NotImplementedError
    def fit_batch(self, X, y): raise NotImplementedError
    def learn_one(self, x, y): raise NotImplementedError
    def predict(self, X): raise NotImplementedError
    def score(self, X): return self.predict(X).astype(float)


class _RiverLearner(_Learner):
    """river models: natively incremental, batch-trained by streaming a buffer."""

    incremental = True

    def __init__(self, make):
        self._make = make
        self.model = make()
        # river trees split on feature *names*, so the mapping from column index
        # to name must be stable across every call for one configuration.
        self._names: list[str] | None = None

    def reset(self):
        self.model = self._make()

    def _row(self, x):
        if self._names is None:
            self._names = [f"f{i}" for i in range(len(x))]
        return dict(zip(self._names, (float(v) for v in x)))

    def fit_batch(self, X, y):
        self.reset()
        for i in range(len(y)):
            self.model.learn_one(self._row(X[i]), bool(y[i]))

    def learn_one(self, x, y):
        self.model.learn_one(self._row(x), bool(y))

    def predict_one(self, x) -> int:
        return int(bool(self.model.predict_one(self._row(x))))

    def proba_one(self, x) -> float:
        p = self.model.predict_proba_one(self._row(x)) or {}
        return float(p.get(True, 0.0))

    def predict(self, X):
        return np.array([self.predict_one(x) for x in X], dtype=int)

    def score(self, X):
        return np.array([self.proba_one(x) for x in X], dtype=float)


class _SklearnIncremental(_Learner):
    """sklearn estimators exposing partial_fit, with running standardisation.

    The scaler is fitted once on the warm-up and then updated only where the
    policy allows learning, so the normaliser cannot leak information the policy
    forbids.
    """

    incremental = True

    def __init__(self, make):
        self._make = make
        self.model = make()
        self.scaler = StandardScaler()
        self._warm = False

    def reset(self):
        self.model = self._make()
        self.scaler = StandardScaler()
        self._warm = False

    def fit_batch(self, X, y):
        self.reset()
        Xs = self.scaler.fit_transform(X)
        self.model.partial_fit(Xs, y, classes=np.array([0, 1]))
        self._warm = True

    def learn_one(self, x, y):
        xs = self.scaler.transform(x.reshape(1, -1)) if self._warm else x.reshape(1, -1)
        self.model.partial_fit(xs, [int(y)], classes=np.array([0, 1]))

    def predict(self, X):
        Xs = self.scaler.transform(X) if self._warm else X
        return self.model.predict(Xs).astype(int)

    def score(self, X):
        Xs = self.scaler.transform(X) if self._warm else X
        try:
            p = self.model.predict_proba(Xs)
            return p[:, 1] if p.ndim > 1 and p.shape[1] > 1 else p.ravel()
        except Exception:
            return self.model.predict(Xs).astype(float)


class _NoScale(_SklearnIncremental):
    """The same incremental learner with the running standardiser removed.

    Everything else is held: the learner, its hyper-parameters, the policy driving
    it and the windows it sees. The only difference is that features arrive on
    their native scale, so the pair isolates what the normaliser contributes.
    """

    def fit_batch(self, X, y):
        self.model = self._make()
        self.model.partial_fit(X, y, classes=np.array([0, 1]))
        self._warm = False

    def learn_one(self, x, y):
        self.model.partial_fit(x.reshape(1, -1), [int(y)],
                               classes=np.array([0, 1]))

    def predict(self, X):
        return self.model.predict(X).astype(int)

    def score(self, X):
        try:
            p = self.model.predict_proba(X)
            return p[:, 1] if p.ndim > 1 and p.shape[1] > 1 else p.ravel()
        except Exception:
            return self.model.predict(X).astype(float)


class _Batch(_Learner):
    """Batch-only estimators: static and periodic, never online."""

    incremental = False

    def __init__(self, make):
        self._make = make
        self.model = make()
        self.scaler = StandardScaler()

    def reset(self):
        self.model = self._make()
        self.scaler = StandardScaler()

    def fit_batch(self, X, y):
        self.reset()
        self.model.fit(self.scaler.fit_transform(X), y)

    def learn_one(self, x, y):
        raise RuntimeError("batch learner cannot be updated per window")

    def predict(self, X):
        return self.model.predict(self.scaler.transform(X)).astype(int)

    def score(self, X):
        p = self.model.predict_proba(self.scaler.transform(X))
        return p[:, 1] if p.ndim > 1 and p.shape[1] > 1 else p.ravel()


class _Unsupervised(_Batch):
    """Isolation Forest: fitted on windows only, labels never consulted."""

    needs_labels = False

    def fit_batch(self, X, y=None):
        self.reset()
        self.model.fit(self.scaler.fit_transform(X))

    def predict(self, X):
        # sklearn returns -1 for outlier, 1 for inlier
        return (self.model.predict(self.scaler.transform(X)) == -1).astype(int)

    def score(self, X):
        return -self.model.score_samples(self.scaler.transform(X))


def families(seed: int = 42) -> dict:
    from river import forest, naive_bayes, tree
    from sklearn.linear_model import SGDClassifier
    return {
        "arf": ("Adaptive Random Forest",
                lambda: _RiverLearner(lambda: forest.ARFClassifier(
                    n_models=10, seed=seed))),
        "hat": ("Hoeffding Adaptive Tree",
                lambda: _RiverLearner(lambda: tree.HoeffdingAdaptiveTreeClassifier(
                    seed=seed))),
        "nb": ("Gaussian Naive Bayes",
               lambda: _SklearnIncremental(GaussianNB)),
        "sgd": ("Linear SGD",
                lambda: _SklearnIncremental(lambda: SGDClassifier(
                    loss="log_loss", learning_rate="constant", eta0=0.05,
                    random_state=seed))),
        # The ablation the paper's mechanism claim rests on. Identical learner,
        # identical policy, identical windows -- only the running standardiser is
        # removed. If continual adaptation works because the normaliser re-centres
        # on the healthy operating point, this pair is where that shows.
        "sgd_nonorm": ("Linear SGD (no standardiser)",
                       lambda: _NoScale(lambda: SGDClassifier(
                           loss="log_loss", learning_rate="constant", eta0=0.05,
                           random_state=seed))),
        "rf": ("Random Forest (batch)",
               lambda: _Batch(lambda: RandomForestClassifier(
                   n_estimators=200, n_jobs=-1, random_state=seed))),
        "iforest": ("Isolation Forest (unsupervised)",
                    lambda: _Unsupervised(lambda: IsolationForest(
                        n_estimators=200, random_state=seed))),
    }


# --------------------------------------------------------------------------- #
# policies                                                                     #
# --------------------------------------------------------------------------- #
def run_policy(learner: _Learner, policy: str, Xtr, ytr, Xte, yte,
               retrain_every: int, train_window: int):
    """Predictions and probabilities over the test stream under one policy."""
    n = len(yte)
    pred = np.zeros(n, dtype=int)
    prob = np.zeros(n, dtype=float)

    if policy == "static":
        learner.fit_batch(Xtr, ytr)
        pred, prob = learner.predict(Xte), learner.score(Xte)
        return pred, prob, {"refits": 1, "retained": len(ytr)}

    if policy == "periodic":
        X = np.vstack([Xtr, Xte]); y = np.concatenate([ytr, yte])
        learner.fit_batch(Xtr, ytr)
        refits, i = 1, 0
        while i < n:
            j = min(n, i + retrain_every)
            pred[i:j], prob[i:j] = learner.predict(Xte[i:j]), learner.score(Xte[i:j])
            if j < n:
                hi = len(ytr) + j
                lo = max(0, hi - train_window)
                if learner.needs_labels and len(set(y[lo:hi])) < 2:
                    i = j
                    continue
                learner.fit_batch(X[lo:hi], y[lo:hi])
                refits += 1
            i = j
        return pred, prob, {"refits": refits, "retained": train_window}

    if policy == "online":
        if not learner.incremental:
            return None, None, None          # reported as a gap, not filled
        learner.fit_batch(Xtr, ytr)          # warm-up on R0
        for i in range(n):
            # test before train: the window is scored before its label is seen
            pred[i] = learner.predict(Xte[i:i + 1])[0]
            prob[i] = learner.score(Xte[i:i + 1])[0]
            learner.learn_one(Xte[i], int(yte[i]))
        return pred, prob, {"refits": 0, "retained": 0}

    raise ValueError(policy)


# --------------------------------------------------------------------------- #
# detection delay                                                              #
# --------------------------------------------------------------------------- #
def detection_delay(meta: pd.DataFrame, pred: np.ndarray) -> dict:
    """Windows and seconds from a fault appearing in a service to its first alarm.

    Measured per fault episode on the *origin* service only: an alarm on some
    other service is not a detection of this fault. An episode never flagged is
    censored and counted as a miss rather than folded in as a large delay, which
    would let a detector that misses everything post an attractive mean.
    """
    m = meta.copy()
    m["pred"] = pred
    delays, missed, total = [], 0, 0
    for (svc, ep), g in m[m["episode"] >= 0].groupby(["service", "episode"]):
        g = g.sort_values("ts")
        if not g["y"].any():
            continue                       # not the origin service
        total += 1
        hit = np.flatnonzero(g["pred"].to_numpy() == 1)
        if len(hit) == 0:
            missed += 1
            continue
        delays.append(int(hit[0]))
    if not delays:
        return {"episodes": total, "detected": 0, "miss_rate": 1.0 if total else 0.0,
                "delay_windows_median": float("nan"),
                "delay_seconds_median": float("nan")}
    return {
        "episodes": total,
        "detected": len(delays),
        "miss_rate": round(missed / total, 4) if total else 0.0,
        "delay_windows_median": float(np.median(delays)),
        "delay_seconds_median": float(np.median(delays) * CADENCE_S),
        "delay_windows_p90": float(np.percentile(delays, 90)),
    }


def _episode_index(windows, labels: pd.DataFrame) -> np.ndarray:
    """Which fault episode each window belongs to, or -1 outside every episode."""
    idx = np.full(len(windows), -1, dtype=int)
    faults = labels[labels.fault != "normal"].reset_index(drop=True)
    ts = np.array([w.ts for w in windows])
    for k, ep in faults.iterrows():
        idx[(ts >= ep.start_ts) & (ts <= ep.end_ts)] = k
    return idx


# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--windows", default="data/campaign_windows_v3.jsonl")
    ap.add_argument("--labels", default="data/labels_campaign.csv")
    ap.add_argument("--out", default="data/results_campaign")
    ap.add_argument("--configs", default="C1,C2,C3,C4")
    ap.add_argument("--families", default="arf,hat,nb,sgd,rf,iforest")
    ap.add_argument("--policies", default="static,periodic,online")
    ap.add_argument("--retrain-every", type=int, default=500)
    ap.add_argument("--train-window", type=int, default=2880)
    args = ap.parse_args()

    root = Path(__file__).resolve().parents[2]
    out = root / args.out; out.mkdir(parents=True, exist_ok=True)
    windows, regimes = load_campaign(root / args.windows)
    labels = pd.read_csv(root / args.labels)
    epi = _episode_index(windows, labels)

    tr = regimes == "R0"
    te = np.isin(regimes, ["R1", "R2", "R3"])
    print(f"[*] {len(windows)} windows | train(R0)={tr.sum()} test(R1-R3)={te.sum()}")

    fam = families()
    rows = []
    for cfg in [c.strip() for c in args.configs.split(",")]:
        df = build_features(windows, CONFIGS[cfg])
        X, y, _, feats = split_xy(df)
        X = np.asarray(X, dtype=float)
        meta = pd.DataFrame({"service": [w.service for w in windows],
                             "ts": [w.ts for w in windows],
                             "episode": epi, "y": y})
        Xtr, ytr, Xte, yte = X[tr], y[tr], X[te], y[te]
        meta_te = meta[te].reset_index(drop=True)
        if len(set(ytr)) < 2 or len(set(yte)) < 2:
            print(f"[!] {cfg}: one class only -- skipped")
            continue

        for key in [f.strip() for f in args.families.split(",")]:
            label, make = fam[key]
            for pol in [p.strip() for p in args.policies.split(",")]:
                learner = make()
                t0 = time.perf_counter()
                pred, prob, cost = run_policy(
                    learner, pol, Xtr, ytr, Xte, yte,
                    args.retrain_every, args.train_window)
                el = time.perf_counter() - t0
                if pred is None:
                    rows.append({"config": cfg, "family": label, "key": key,
                                 "policy": pol, "supported": False,
                                 "note": "batch learner cannot update per window"})
                    print(f"    {cfg} {key:8} {pol:9} -- not applicable")
                    continue
                d = detection_delay(meta_te, pred)
                rows.append({
                    "config": cfg, "family": label, "key": key, "policy": pol,
                    "supported": True,
                    "precision": precision_score(yte, pred, zero_division=0),
                    "recall": recall_score(yte, pred, zero_division=0),
                    "f1": f1_score(yte, pred, zero_division=0),
                    "auc_roc": (roc_auc_score(yte, prob)
                                if len(set(yte)) > 1 else float("nan")),
                    **cost, **d,
                    "seconds": round(el, 2),
                    "ms_per_window": round(1000 * el / max(1, len(yte)), 3),
                })
                print(f"    {cfg} {key:8} {pol:9} F1={rows[-1]['f1']:.3f} "
                      f"delay={d['delay_windows_median']}w "
                      f"miss={d['miss_rate']:.2f} ({el:.0f}s)")

    res = pd.DataFrame(rows)
    atomic_csv(res, out / "policy_grid.csv")
    print(f"\n[*] -> {out / 'policy_grid.csv'}")
    ok = res[res.get("supported", True) == True]  # noqa: E712
    if len(ok):
        print("\nF1 by family and policy (mean over configurations)")
        print(ok.pivot_table(index="family", columns="policy",
                             values="f1").round(3).to_string())


if __name__ == "__main__":
    main()
