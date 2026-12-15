"""
edge-agent triage domain (stdlib-only).

The edge decides which telemetry is worth sending upstream at all. This is the knob
behind the **AI-call amplification** metric (RQ3, docs/iot/metrics-addendum.md): AI
invocations per 1000 telemetry envelopes, traded against decisions missed.

The policy is deliberately simple and explainable — a deadband plus a heartbeat — so
the amplification factor is an *independent variable you set*, not an emergent property
of a clever filter nobody can describe in a paper.

  * **deadband** — suppress readings that have not moved materially since the last
    forward. This is what suppresses thermal drift chatter.
  * **heartbeat** — forward anyway every N seconds, so a silently stuck sensor is
    distinguishable from a stable one, and so liveness never depends on change.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Reason(str, Enum):
    FIRST = "first"
    DEADBAND = "deadband_exceeded"
    HEARTBEAT = "heartbeat"
    SUPPRESSED = "suppressed"


@dataclass(frozen=True)
class TriageDecision:
    forward: bool
    reason: Reason


@dataclass(frozen=True)
class TriagePolicy:
    #: Forward when |value − last forwarded| exceeds this, in the reading's own unit.
    #: Set from the calibrated noise SD: too small and you forward pure noise, too
    #: large and real shrinkage is invisible. Report the value used.
    deadband: float = 15.0
    #: Always forward at least this often, even when nothing changed.
    heartbeat_s: float = 30.0


@dataclass
class _StreamState:
    last_value: float
    last_forward_s: float


@dataclass
class Triage:
    """Stateful across (device, stream) keys; pure in time — the clock is injected."""

    policy: TriagePolicy = field(default_factory=TriagePolicy)
    forwarded: int = 0
    suppressed: int = 0
    _state: dict[tuple[str, str], _StreamState] = field(default_factory=dict)

    def evaluate(self, device_id: str, stream: str, value: float, now_s: float) -> TriageDecision:
        key = (device_id, stream)
        state = self._state.get(key)

        if state is None:
            return self._forward(key, value, now_s, Reason.FIRST)
        if abs(value - state.last_value) > self.policy.deadband:
            return self._forward(key, value, now_s, Reason.DEADBAND)
        if now_s - state.last_forward_s >= self.policy.heartbeat_s:
            return self._forward(key, value, now_s, Reason.HEARTBEAT)

        self.suppressed += 1
        return TriageDecision(forward=False, reason=Reason.SUPPRESSED)

    def _forward(self, key, value: float, now_s: float, reason: Reason) -> TriageDecision:
        self._state[key] = _StreamState(last_value=value, last_forward_s=now_s)
        self.forwarded += 1
        return TriageDecision(forward=True, reason=reason)

    def amplification(self) -> float:
        """Forwarded ÷ received — the upstream call amplification factor."""
        received = self.forwarded + self.suppressed
        return (self.forwarded / received) if received else 0.0

    def stats(self) -> dict:
        return {
            "forwarded": self.forwarded,
            "suppressed": self.suppressed,
            "amplification": round(self.amplification(), 6),
            "deadband": self.policy.deadband,
            "heartbeat_s": self.policy.heartbeat_s,
        }


def primary_reading(envelope: dict, stream: str = "weight") -> dict | None:
    """Pull one named reading out of a protocol-v1 envelope."""
    for reading in envelope.get("readings", []) or []:
        if reading.get("stream") == stream:
            return reading
    return None
