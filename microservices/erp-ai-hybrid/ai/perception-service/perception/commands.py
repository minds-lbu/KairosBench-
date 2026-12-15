"""
Active-sensing commands: an agent asks for more evidence instead of guessing.

``wake`` is the only side effect any runtime agent has, and it is physical and bounded:
turn a dormant sensor on for at most ``max_seconds``, at most once per
``min_interval_s`` per (shelf, modality). It never touches ERP state. The edge polls the
log (or a downlink adapter publishes it) and forwards the command to the node.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable

WAKEABLE = ("tof", "imu", "audio", "camera")


@dataclass
class CommandLog:
    min_interval_s: float = 10.0
    max_seconds: int = 10
    clock: Callable[[], float] = time.monotonic
    _last: dict = field(default_factory=dict)
    _log: deque = field(default_factory=lambda: deque(maxlen=1000))
    _next_id: int = 1
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def wake(self, sku: str, modality: str, seconds: int = 5) -> dict:
        if modality not in WAKEABLE:
            return {"accepted": False, "reason": f"unknown modality; expected one of {list(WAKEABLE)}"}
        seconds = max(1, min(int(seconds), self.max_seconds))
        now = self.clock()
        with self._lock:
            last = self._last.get((sku, modality))
            if last is not None and now - last < self.min_interval_s:
                return {"accepted": False, "reason": "rate_limited",
                        "retry_after_s": round(self.min_interval_s - (now - last), 3)}
            cmd = {"id": self._next_id, "sku": sku, "modality": modality, "seconds": seconds, "issued_at": now}
            self._next_id += 1
            self._last[(sku, modality)] = now
            self._log.append(cmd)
        return {"accepted": True, "command": cmd}

    def after(self, cursor: int = 0) -> list[dict]:
        with self._lock:
            return [c for c in self._log if c["id"] > cursor]
