"""
edge-agent deduplication domain (stdlib-only — no MQTT, no HTTP).

MQTT QoS 1 is at-least-once, so duplicates are guaranteed rather than exceptional
(docs/iot/device-protocol.md §2: QoS 2 would configure away a real distributed-systems
property this study should exhibit). Devices also replay a store-and-forward buffer on
reconnect, which delivers *old* sequence numbers out of order.

So the tracker must distinguish three things that look alike at the broker:

  * **duplicate**  — a seq already accepted; drop it.
  * **late**       — a seq below the high-water mark, not yet seen; accept it and
                     retire it from the missing set (this is buffer replay working).
  * **missing**    — a gap below the high-water mark that never arrived; that is
                     genuine message loss, and it is a reported metric, never assumed
                     to be zero.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum


class Verdict(str, Enum):
    NEW = "NEW"
    LATE = "LATE"
    DUPLICATE = "DUPLICATE"


@dataclass
class _DeviceState:
    high: int | None = None
    seen: set[int] = field(default_factory=set)
    order: deque[int] = field(default_factory=deque)
    missing: set[int] = field(default_factory=set)


@dataclass
class SeqTracker:
    """
    Per-device sequence bookkeeping over a bounded window.

    ``window`` caps memory per device; a replay older than the window is
    indistinguishable from a new message, which is the honest behaviour — say so in
    the paper rather than claiming exact-once.
    """

    window: int = 512
    duplicates: int = 0
    accepted: int = 0
    late: int = 0
    _devices: dict[str, _DeviceState] = field(default_factory=dict)

    def accept(self, device_id: str, seq: int) -> Verdict:
        state = self._devices.setdefault(device_id, _DeviceState())

        if seq in state.seen:
            self.duplicates += 1
            return Verdict.DUPLICATE

        self._remember(state, seq)

        if state.high is None or seq > state.high:
            if state.high is not None:
                # Everything skipped over is missing until proven otherwise.
                state.missing.update(range(state.high + 1, seq))
            state.high = seq
            self.accepted += 1
            return Verdict.NEW

        # Below the high-water mark and not seen before: a replayed message.
        state.missing.discard(seq)
        self.accepted += 1
        self.late += 1
        return Verdict.LATE

    def _remember(self, state: _DeviceState, seq: int) -> None:
        state.seen.add(seq)
        state.order.append(seq)
        while len(state.order) > self.window:
            state.seen.discard(state.order.popleft())

    def missing_count(self, device_id: str | None = None) -> int:
        if device_id is not None:
            return len(self._devices.get(device_id, _DeviceState()).missing)
        return sum(len(s.missing) for s in self._devices.values())

    def gap_rate(self) -> float:
        """Missing ÷ (accepted + missing) — the loss row in the metrics addendum."""
        missing = self.missing_count()
        total = self.accepted + missing
        return (missing / total) if total else 0.0

    def stats(self) -> dict:
        return {
            "devices": len(self._devices),
            "accepted": self.accepted,
            "duplicates": self.duplicates,
            "late_replays": self.late,
            "missing": self.missing_count(),
            "gap_rate": round(self.gap_rate(), 6),
        }
