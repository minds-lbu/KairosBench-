"""
edge-agent forwarding domain (stdlib-only — no MQTT, no HTTP, no OpenTelemetry).

**Why this exists.** The edge used to POST to iot-ingest synchronously inside the paho
message callback. Paho serialises callbacks on a single network thread, so every
forward blocked *all* MQTT processing for the duration of an HTTP round trip. That put
the fleet ceiling at roughly one envelope per round trip — a few hundred per second at
best — which a 50-node rig reaches on its own.

It also failed in the worst possible shape. While the callback blocked, QoS-1 PUBACKs
stalled, so the broker retransmitted, so more duplicates arrived, so the callback had
more work: overload amplified itself instead of levelling off.

**The design.**

*Sharded by device, not pooled.* A plain worker pool would let two envelopes from one
device overtake each other, and iot-ingest reasons over `seq` history and how long a
divergence has stayed open — reordering one device's stream corrupts exactly the
temporal context that separates C1 from C0. Sharding on ``device_id`` keeps per-device
order while letting the fleet forward in parallel.

*Bounded, shedding.* Each shard has a bounded queue. When it fills, the submit sheds
and counts rather than blocking, because blocking would put the stall back on the MQTT
thread and restart the amplification loop above. A counted drop is honest and bounded,
and it lands in the loss metric the study already reports.

*No retry.* A failed forward is counted, not retried. Retrying would quietly change the
loss characteristics of the write path, and loss here is a measurement rather than a
defect to hide.
"""
from __future__ import annotations

import logging
import queue
import threading
import zlib
from dataclasses import dataclass
from typing import Any, Callable

log = logging.getLogger("edge-agent.forwarder")

#: ``send(envelope, context) -> None``; raises to signal failure. The caller supplies
#: this, which is what keeps the module free of HTTP and OTel and testable with fakes.
SendFn = Callable[[dict, Any], None]


@dataclass(frozen=True)
class ForwardTask:
    device_id: str
    envelope: dict
    #: Opaque OTel context captured on the MQTT thread, re-attached by the sender so
    #: the HTTP span stays inside the device-rooted trace. Opaque here on purpose.
    context: Any = None


def route(device_id: str, shards: int) -> int:
    """
    Stable shard for a device.

    CRC32, not ``hash()``: Python salts string hashing per process, so a hash-based
    shard would move a device to a different worker on every restart. Combined with a
    device replaying its store-and-forward buffer, that would reorder the replay
    against the live stream — a corruption that only appears after a restart.
    """
    if shards <= 0:
        raise ValueError("shards must be > 0")
    return zlib.crc32(device_id.encode("utf-8")) % shards


class _Sentinel:
    """Queued at stop() so workers finish what is already pending, then exit."""


_STOP = _Sentinel()


class ShardedForwarder:
    def __init__(
        self,
        send: SendFn,
        shards: int = 4,
        queue_size: int = 256,
        put_timeout_s: float = 0.05,
        name: str = "forward",
    ) -> None:
        if shards <= 0:
            raise ValueError("shards must be > 0")
        if queue_size <= 0:
            raise ValueError("queue_size must be > 0")
        self._send = send
        self._shards = shards
        self._queue_size = queue_size
        self._put_timeout_s = put_timeout_s
        self._name = name
        self._queues: list[queue.Queue] = [queue.Queue(maxsize=queue_size) for _ in range(shards)]
        self._threads: list[threading.Thread] = []
        self._running = False
        self._lock = threading.Lock()
        self._forwarded = 0
        self._failed = 0
        self._dropped = 0

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        for index in range(self._shards):
            thread = threading.Thread(
                target=self._work, args=(index,), name=f"{self._name}-{index}", daemon=True
            )
            thread.start()
            self._threads.append(thread)
        log.info("forwarder started: %d shards x %d slots", self._shards, self._queue_size)

    def submit(self, task: ForwardTask) -> bool:
        """
        Hand a forward to its shard. Returns False when the shard is saturated and the
        envelope was shed — never blocks longer than ``put_timeout_s``.
        """
        if not self._running:
            raise RuntimeError("forwarder not started")
        shard = self._queues[route(task.device_id, self._shards)]
        try:
            shard.put(task, timeout=self._put_timeout_s)
            return True
        except queue.Full:
            with self._lock:
                self._dropped += 1
            log.warning(
                "forward queue saturated; shedding %s seq=%s",
                task.device_id,
                task.envelope.get("seq"),
            )
            return False

    def stop(self, timeout_s: float = 5.0) -> None:
        """Stop accepting work, drain what is queued, then join."""
        if not self._running:
            return
        self._running = False
        for shard in self._queues:
            try:
                shard.put(_STOP, timeout=timeout_s)
            except queue.Full:  # pragma: no cover - a wedged worker
                log.warning("could not signal a forwarder shard to stop")
        for thread in self._threads:
            thread.join(timeout=timeout_s)
        self._threads.clear()

    def queue_depth(self) -> int:
        """
        Pending forwards, without taking the counter lock.

        Deliberately separate from :meth:`stats`: this is read on the MQTT callback
        thread for every message, and making that thread contend with every worker for
        one lock would put a bottleneck back on the thread this class exists to free.
        """
        return sum(q.qsize() for q in self._queues)

    def stats(self) -> dict:
        """Inputs to the RQ2 loss row and the RQ4 queue-growth row."""
        depth = self.queue_depth()
        with self._lock:
            return {
                "shards": self._shards,
                "queue_capacity": self._shards * self._queue_size,
                "queue_depth": depth,
                "forwarded": self._forwarded,
                "failed": self._failed,
                "dropped": self._dropped,
            }

    def _work(self, index: int) -> None:
        shard = self._queues[index]
        while True:
            task = shard.get()
            try:
                if task is _STOP:
                    return
                try:
                    self._send(task.envelope, task.context)
                    with self._lock:
                        self._forwarded += 1
                except Exception as exc:  # noqa: BLE001 — one bad forward must not kill the shard
                    with self._lock:
                        self._failed += 1
                    log.warning("forward failed for %s: %s", task.device_id, exc)
            finally:
                shard.task_done()
