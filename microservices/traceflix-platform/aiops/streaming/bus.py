"""
Thin producer/consumer abstraction over Kafka, with an in-process fallback.

``get_bus()`` returns a real Kafka-backed bus when ``kafka-python`` is installed
*and* a broker at ``TF_KAFKA_BOOTSTRAP`` is reachable; otherwise it returns an
``InMemoryBus`` that routes messages through per-topic ``deque``s in the same
process. This keeps the whole backbone runnable in a single pytest with no Docker
-- the same "works offline by default" contract as collectors/telemetry.py.

Those deques are bounded (``RETAIN``). They were plain lists, which is the one
shape a broker cannot have: the bus is a process-wide singleton held by a backend
that never exits, and the dashboard's Streaming page produces thousands of
messages per view that nothing consumes, so the log grew for the life of the
process and was never read again.

Interface (deliberately minimal):
    bus.produce(topic, key, value_bytes)
    for key, value in bus.consume(topic, group, timeout): ...
    bus.flush()
"""
from __future__ import annotations

import os
from collections import defaultdict, deque
from typing import Iterator

BOOTSTRAP = os.getenv("TF_KAFKA_BOOTSTRAP", "")   # e.g. "localhost:9092"

# Messages retained per topic. A real broker bounds its log by retention and this
# one has to as well, because `get_bus(shared=True)` is a process-wide singleton
# and the backend that holds it never exits.
#
# 20,000 is set by the largest producer that also reads its own log back:
# `run_pipeline` produces a whole run before `_readout` consumes it, and at the
# default 40 episodes that is ~4,300 windows and ~8,600 verdicts. The dashboard's
# Streaming page is the opposite case -- `webui_stream.stream_backbone` produces
# and nothing ever consumes -- so for it the cap is the whole point: it held
# ~6,000 messages per page view for the life of the process, and a page opened a
# hundred times over a long-running backend was several hundred megabytes of
# telemetry nothing would ever read.
#
# The bound costs ~14 MB a topic at the message sizes here. Raise it for a longer
# self-consuming run rather than discovering the drop in a readout.
RETAIN = int(os.getenv("TF_BUS_RETAIN", "20000"))


class InMemoryBus:
    """Single-process pub/sub with a bounded, Kafka-shaped log.

    Each (topic, group) keeps an independent cursor so the detector and the LLM
    can both consume the same topic at their own pace. Cursors are *absolute*
    offsets, not indices into the retained buffer: the buffer's head moves as old
    messages age out, and an index-based cursor would silently start pointing at
    a different message every time it did.

    A group whose cursor falls behind the retained window has missed messages --
    the same thing a Kafka consumer suffers when it lags past retention. That is
    counted per group and reported by ``lag_dropped``, because a readout computed
    over a truncated log is wrong rather than merely short, and nothing else in
    the process can tell it happened.
    """

    def __init__(self, retain: int = RETAIN) -> None:
        self.retain = max(1, int(retain))
        self._log: dict[str, deque[tuple[bytes, bytes]]] = defaultdict(
            lambda: deque(maxlen=self.retain))
        # Absolute offset of the message currently at the head of each deque.
        self._base: dict[str, int] = defaultdict(int)
        self._cursor: dict[tuple[str, str], int] = defaultdict(int)
        self._dropped: dict[tuple[str, str], int] = defaultdict(int)
        self.backend = "memory"

    def produce(self, topic: str, key: str, value: bytes) -> None:
        log = self._log[topic]
        if len(log) == log.maxlen:
            # The deque evicts the head on append; the base offset has to follow
            # it or every cursor silently shifts by one.
            self._base[topic] += 1
        log.append((key.encode("utf-8"), value))

    def consume(self, topic: str, group: str = "default",
                timeout: float = 0.0) -> Iterator[tuple[str, bytes]]:
        """Yield all messages not yet seen by this group, then return. (Batch
        semantics -- the orchestrator calls it in a loop; no long-poll needed.)"""
        log = self._log[topic]
        base = self._base[topic]
        i = self._cursor[(topic, group)]
        if i < base:
            self._dropped[(topic, group)] += base - i
            i = base                          # aged out; resume at the oldest kept
        end = base + len(log)
        while i < end:
            k, v = log[i - base]
            i += 1
            yield k.decode("utf-8"), v
        self._cursor[(topic, group)] = i

    def lag_dropped(self, topic: str | None = None) -> int:
        """Messages this bus aged out before a group read them."""
        return sum(n for (t, _g), n in self._dropped.items()
                   if topic is None or t == topic)

    def stats(self) -> dict:
        """What the log is holding, for a page or a run that wants to say so."""
        return {"backend": self.backend, "retain": self.retain,
                "topics": {t: {"retained": len(d), "produced": self._base[t] + len(d)}
                           for t, d in self._log.items()},
                "dropped": self.lag_dropped()}

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self._log.clear()
        self._base.clear()
        self._cursor.clear()
        self._dropped.clear()


class KafkaBus:
    """kafka-python backed bus. Producers/consumers are created lazily per topic."""

    def __init__(self, bootstrap: str) -> None:
        from kafka import KafkaConsumer, KafkaProducer  # noqa: F401

        self._KafkaConsumer = KafkaConsumer
        self.bootstrap = bootstrap
        self._producer = KafkaProducer(
            bootstrap_servers=bootstrap,
            acks="all", linger_ms=20, retries=3,
        )
        self._consumers: dict[tuple[str, str], object] = {}
        self.backend = "kafka"

    def produce(self, topic: str, key: str, value: bytes) -> None:
        self._producer.send(topic, key=key.encode("utf-8"), value=value)

    def consume(self, topic: str, group: str = "default",
                timeout: float = 1.0) -> Iterator[tuple[str, bytes]]:
        c = self._consumers.get((topic, group))
        if c is None:
            c = self._KafkaConsumer(
                topic, bootstrap_servers=self.bootstrap, group_id=group,
                auto_offset_reset="earliest", enable_auto_commit=True,
                consumer_timeout_ms=int(timeout * 1000),
            )
            self._consumers[(topic, group)] = c
        for msg in c:
            yield (msg.key.decode("utf-8") if msg.key else ""), msg.value

    def flush(self) -> None:
        self._producer.flush()

    def close(self) -> None:
        self._producer.close()
        for c in self._consumers.values():
            c.close()  # type: ignore[attr-defined]


_SHARED: object | None = None


def get_bus(shared: bool = True) -> InMemoryBus | KafkaBus:
    """Return a Kafka bus if a broker is configured & reachable, else in-memory.

    ``shared=True`` returns a process-wide singleton so that an in-memory run of
    producer+consumers in one process actually sees each other's messages."""
    global _SHARED
    if shared and _SHARED is not None:
        return _SHARED  # type: ignore[return-value]

    bus: InMemoryBus | KafkaBus
    if BOOTSTRAP:
        try:
            bus = KafkaBus(BOOTSTRAP)
        except Exception as e:  # missing lib or unreachable broker
            print(f"[bus] Kafka unavailable ({e!r}); falling back to in-memory bus")
            bus = InMemoryBus()
    else:
        bus = InMemoryBus()

    if shared:
        _SHARED = bus
    return bus
