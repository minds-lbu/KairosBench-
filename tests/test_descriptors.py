"""Descriptor validation.

These are guardrails against the two mistakes that would quietly corrupt a
results table: comparing an A2 class against a baseline that does not exist,
and recording simulator output as measured data.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kairosbench.descriptor import AI_CLASSES, DescriptorError, RequestClass, load_all

ROOT = Path(__file__).resolve().parents[1]


def test_every_descriptor_loads() -> None:
    apps = load_all(ROOT / "apps")
    assert set(apps) == {
        "aml-platform",
        "traceflix-platform",
        "erp-ai-hybrid",
        "otel-demo",
    }


def test_suite_spans_more_than_one_regime() -> None:
    """The suite's entire reason for existing."""
    apps = load_all(ROOT / "apps")
    regimes = {a.regime for a in apps.values() if not a.is_control}
    assert len(regimes) >= 3, f"suite collapsed into {regimes}"


def test_control_app_is_marked_and_is_interactive() -> None:
    """The control must sit in the incumbent cell, or it is not a control."""
    apps = load_all(ROOT / "apps")
    control = [a for a in apps.values() if a.is_control]
    assert len(control) == 1
    assert control[0].regime == "interactive"


def test_a2_cannot_declare_a_baseline() -> None:
    """A2 is net-new capability; comparing it to a non-AI class is a category error."""
    with pytest.raises(DescriptorError, match="marginal cost"):
        RequestClass(
            id="bad", ai_class="A2", method="POST", path="/x", port=1,
            comparable_to="A0-something",
        )


def test_a3_may_declare_a_baseline() -> None:
    """A3 replaces a deterministic path, so the comparison is the whole point."""
    rc = RequestClass(
        id="ok", ai_class="A3", method="POST", path="/x", port=1,
        comparable_to="A0-order-get",
    )
    assert rc.comparable_to == "A0-order-get"


def test_traceflix_declares_a_live_mode_gate() -> None:
    """Guards against publishing `_synth` simulator output as measured results."""
    apps = load_all(ROOT / "apps")
    req = apps["traceflix-platform"].live_mode_requirement()
    assert req == ("TF_LIVE", "1")


def test_ai_classes_are_known() -> None:
    apps = load_all(ROOT / "apps")
    for app in apps.values():
        assert set(app.ai_class) <= AI_CLASSES
