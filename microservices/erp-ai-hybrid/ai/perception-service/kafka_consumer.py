"""
telemetry.raw → belief read model (the fusion agents' data plane, raw placement).

Own consumer group, so it never competes with iot-ingest's ``iot-detect`` for
partitions. telemetry.raw is keyed by device_id, so one consumer per partition keeps
each shelf's frames in order; scale by adding partitions and replicas, not threads.

Like rag-worker and device-sim, no Kafka auto-instrumentation: the decision request
carries the trace; the read model is state, not a hop.
"""
from __future__ import annotations

import json
import logging
import threading
import time

from perception.store import FrameStore

log = logging.getLogger("perception.kafka")
TOPIC = "telemetry.raw"


def handle(raw: bytes | None, store: FrameStore, now_s: float) -> bool:
    """Parse one record and add it to the store. Malformed records are skipped."""
    try:
        envelope = json.loads(raw or b"{}")
    except (ValueError, TypeError):
        return False
    return isinstance(envelope, dict) and store.ingest(envelope, now_s)


def run(store: FrameStore, bootstrap: str, stop: threading.Event, group: str = "perception-service") -> None:
    from confluent_kafka import Consumer

    consumer = Consumer({"bootstrap.servers": bootstrap, "group.id": group, "auto.offset.reset": "latest"})
    consumer.subscribe([TOPIC])
    log.info("perception-service consuming %s via %s", TOPIC, bootstrap)
    try:
        while not stop.is_set():
            msg = consumer.poll(0.5)
            if msg is None or msg.error():
                continue
            handle(msg.value(), store, time.monotonic())
    finally:
        consumer.close()
