"""Self-test: the causal-cascade T0 is observed, not read from a stale condition.

A stub replaces kubectl with a Deployment whose Available condition last moved
hours ago, as it does on a real scale to zero. Synthetic fixture with a known
answer; nothing is written.

Run:
    python eval/tests/test_inject_cascade.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runner"))

import inject  # noqa: E402

STALE = "2026-11-05T12:08:42Z"


def main() -> int:
    calls = {"get": 0}

    def fake_kubectl(args, check=True):
        if "jsonpath={.spec.replicas}" in args:
            return "3"
        if args[0] == "scale":
            return ""
        calls["get"] += 1
        # First poll: controller has not caught up with the scale yet.
        caught_up = calls["get"] > 1
        return json.dumps({
            "metadata": {"generation": 8},
            "status": {
                "observedGeneration": 8 if caught_up else 7,
                "readyReplicas": None if caught_up else 3,
                "conditions": [{"type": "Available", "status": "True",
                                "lastTransitionTime": STALE}],
            },
        })

    inject._kubectl = fake_kubectl
    inject.time.sleep = lambda s: None
    inj = inject.Injection(trial=1, fault_class="causal-cascade", target="customer-kyc",
                           namespace="aml", mechanism="k8s/scale-to-zero")
    before = datetime.now(timezone.utc)
    inj = inject._inject_scale_to_zero(inj)

    assert inj.t0 != STALE, "T0 taken from the stale Available condition"
    t0 = datetime.fromisoformat(inj.t0)
    assert t0 >= before, f"T0 {inj.t0} predates the injection"
    assert calls["get"] == 2, "T0 accepted before observedGeneration caught up"
    assert inject.is_verified(inj.ground_truth_source, inj.t0)
    assert not inject.is_verified("k8s/deployment-Available-condition", STALE), \
        "the withdrawn source must no longer verify a trial"
    print("PASS cascade T0 is the observed zero-ready time:", inj.t0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
