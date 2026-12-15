"""Self-test: trace features reach RQ1 at cycle resolution.

A stub replaces Tempo's search endpoint, so this is a synthetic fixture with a
known answer, not a measurement; it writes nothing.

Run:
    python eval/tests/test_trace_cycles.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runner"))

import collect  # noqa: E402
import run_experiment  # noqa: E402

START, STEP, N = 1_000_000.0, 60, 5


class _Resp:
    def __init__(self, traces):
        self._t = traces

    def raise_for_status(self):
        pass

    def json(self):
        return {"traces": self._t}


def _fake_get(url, params, timeout):
    """Cycle i returns 10*(i+1) traces of duration 100*(i+1) ms."""
    s, e = params["start"], params["end"]
    if e - s > STEP:  # whole-window query
        return _Resp([{"durationMs": 1.0}] * 7)
    i = int((s - START) // STEP)
    return _Resp([{"durationMs": 100.0 * (i + 1)}] * (10 * (i + 1)))


def main() -> int:
    collect.requests.get = _fake_get
    window = {"traces": collect.collect_traces("http://stub", ["svc"], START,
                                               START + STEP * N, STEP)}
    window["metrics"] = {"series": {}}
    window["logs"] = {"series": {}}

    assert window["traces"]["series"]["svc"]["trace_count"] == 7, "window aggregate kept"

    cycles = collect.build_cycles(START, START + STEP * N, STEP)
    run_experiment._populate_cycle_features(cycles, window, ["svc"])
    counts = [c.features["trace"]["svc.trace_count"] for c in cycles]
    means = [c.features["trace"]["svc.trace_mean_ms"] for c in cycles]
    assert counts == [10.0, 20.0, 30.0, 40.0, 50.0], counts
    assert means == [100.0, 200.0, 300.0, 400.0, 500.0], means
    assert not any("@window" in k for c in cycles for k in c.features["trace"])
    print("PASS trace features vary per cycle:", counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
