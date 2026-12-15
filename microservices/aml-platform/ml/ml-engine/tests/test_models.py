"""Self-test for the ML engine's detector, localiser and incident gating.

Synthetic inputs with known answers, to check the calculations; nothing here is
a measurement and nothing here is written anywhere.

Run:
    python ml/ml-engine/tests/test_models.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from models import anomaly_detector as ad_mod  # noqa: E402
from models import AnomalyDetector, RootCauseLocaliser  # noqa: E402

rng = np.random.default_rng(0)

# Two streams on wildly different scales: JVM memory in bytes, CPU as a fraction.
STREAMS = {
    "case-management.jvm_memory_used_bytes": (3e8, 5e6),
    "case-management.process_cpu_usage": (0.05, 0.01),
}


def window(mu: float, sd: float, shift: float = 0.0) -> dict[str, float]:
    m = mu + shift * sd
    return {"avg_value": rng.normal(m, sd), "max_value": rng.normal(m + sd, sd),
            "rate_of_change": rng.normal(0, sd / 4), "sample_count": 4.0}


def warm(det: AnomalyDetector, n: int) -> None:
    for _ in range(n):
        for key, (mu, sd) in STREAMS.items():
            det.score(key, window(mu, sd))


def test_no_score_before_calibration() -> None:
    det = AnomalyDetector()
    first = det.score("x.m", {"avg_value": 1.0, "max_value": 1.0,
                              "rate_of_change": 0.0, "sample_count": 1.0})
    assert first is None, "a stream with no baseline must not be scored"
    assert not det.ready


def test_calibrated_on_live_scale() -> None:
    det = AnomalyDetector()
    warm(det, 60)  # 120 windows >= MIN_FIT_SAMPLES
    assert det.ready
    normal = [det.score(k, window(*p)) for _ in range(200) for k, p in STREAMS.items()]
    rate = np.mean([s > ad_mod.THRESHOLD for s in normal])
    # Large-magnitude streams must not be anomalous merely for being large.
    assert rate < 0.15, f"normal windows flagged at {rate:.2f}; expected near contamination"
    for key, (mu, sd) in STREAMS.items():
        s = det.score(key, window(mu, sd, shift=12.0))
        assert s is not None and s > ad_mod.THRESHOLD, f"{key}: 12-sigma window scored {s}"


def test_flagged_windows_stay_out_of_baseline() -> None:
    det = AnomalyDetector()
    warm(det, 60)
    key, (mu, sd) = next(iter(STREAMS.items()))
    before = len(det._baseline[key])
    s = det.score(key, window(mu, sd, shift=15.0))
    assert s > ad_mod.THRESHOLD
    assert len(det._baseline[key]) == before, "a flagged window entered the baseline"


def test_localiser_keeps_metric_families_apart() -> None:
    loc = RootCauseLocaliser()
    t = np.arange(40, dtype=float)
    # The anomalous stream's latency rises; on the same service, memory is flat
    # noise around 3e8. Interleaving them (the old keying) would destroy the trend.
    for i in t:
        loc.observe("txn", "latency", "avg_value", 100 + 5 * i)
        loc.observe("txn", "jvm_memory_used_bytes", "avg_value", 3e8 + rng.normal(0, 1e6))
        loc.observe("kyc", "latency", "avg_value", 50 + 2 * i + rng.normal(0, 1))
        loc.observe("cases", "latency", "avg_value", rng.normal(70, 5))
    entries = loc.localise("txn", "latency", {"anomaly_score": 0.9})
    comps = [e.component for e in entries]
    assert comps[0] == "kyc.latency:avg_value", comps
    assert "txn.latency:avg_value" not in comps, "reference series ranked against itself"
    assert all(c.split(".", 1)[0] in {"txn", "kyc", "cases"} for c in comps)


def test_confidence_is_monotone() -> None:
    sys.modules.setdefault("confluent_kafka", None)
    import importlib
    main = importlib.import_module("main")
    vals = [main._confidence(s) for s in (0.0, 0.2, 0.5, 0.6, 0.75, 0.9)]
    assert vals[0] == vals[1] == vals[2] == 0.5, vals  # normal never gains confidence
    assert vals == sorted(vals) and vals[-1] == 1.0, vals


def main() -> int:
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"PASS {t.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {t.__name__}: {exc!r}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
