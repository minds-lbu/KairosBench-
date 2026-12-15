"""
Tests for the sharded forwarder — the fix for the edge tier's real fleet ceiling.

Before this, edge-agent POSTed to iot-ingest *synchronously inside the paho callback*.
Paho serialises callbacks on one network thread, so every forward blocked all MQTT
processing for an HTTP round trip. Worse, while it blocked, QoS-1 PUBACKs stalled and
the broker retransmitted — so overload amplified itself.
"""
from __future__ import annotations

import threading
import time

import pytest

from forwarder import ForwardTask, ShardedForwarder, route


# ------------------------------------------------------------------ routing

def test_routing_is_deterministic_for_a_device():
    assert route("shelf-a1", 4) == route("shelf-a1", 4)


def test_routing_is_stable_across_processes():
    # Python's built-in hash() for str is salted per process (PYTHONHASHSEED), so a
    # hash()-based shard would move a device between workers on every restart and
    # silently reorder its replay. This must be a stable checksum instead.
    assert route("shelf-a1", 8) == 5


def test_routing_spreads_a_fleet_over_the_shards():
    devices = [f"shelf-{i:02d}" for i in range(50)]
    used = {route(d, 4) for d in devices}
    assert len(used) == 4


def test_routing_is_within_range():
    for i in range(50):
        assert 0 <= route(f"shelf-{i}", 3) < 3


# ------------------------------------------------------------- concurrency

def test_forwarding_happens_off_the_submitting_thread():
    seen: list[int] = []
    done = threading.Event()

    def send(envelope, context):
        seen.append(threading.get_ident())
        done.set()

    fwd = ShardedForwarder(send=send, shards=1, queue_size=8)
    fwd.start()
    try:
        assert fwd.submit(ForwardTask("shelf-a1", {"seq": 1}))
        assert done.wait(2.0), "worker never ran"
    finally:
        fwd.stop()

    assert seen and seen[0] != threading.get_ident()


def test_a_slow_send_does_not_block_the_submitter():
    release = threading.Event()

    def send(envelope, context):
        release.wait(2.0)

    fwd = ShardedForwarder(send=send, shards=1, queue_size=8)
    fwd.start()
    try:
        started = time.monotonic()
        for seq in range(4):
            assert fwd.submit(ForwardTask("shelf-a1", {"seq": seq}))
        elapsed = time.monotonic() - started
        assert elapsed < 0.5, "submit blocked behind the send"
    finally:
        release.set()
        fwd.stop()


def test_per_device_order_is_preserved():
    """
    Ordering matters: iot-ingest reasons over `seq` history and how long a divergence
    has been open, so reordering one device's stream corrupts the temporal context
    that separates C1 from C0. Sharding by device is what buys parallelism without it.
    """
    received: list[int] = []
    done = threading.Event()

    def send(envelope, context):
        time.sleep(0.005)
        received.append(envelope["seq"])
        if len(received) == 10:
            done.set()

    fwd = ShardedForwarder(send=send, shards=4, queue_size=32)
    fwd.start()
    try:
        for seq in range(10):
            assert fwd.submit(ForwardTask("shelf-a1", {"seq": seq}))
        assert done.wait(3.0), "not all envelopes forwarded"
    finally:
        fwd.stop()

    assert received == list(range(10))


def test_different_devices_are_forwarded_concurrently():
    devices = [f"shelf-{i:02d}" for i in range(40)]
    a = next(d for d in devices if route(d, 2) == 0)
    b = next(d for d in devices if route(d, 2) == 1)

    both_in_flight = threading.Barrier(2, timeout=2.0)
    ok = threading.Event()

    def send(envelope, context):
        both_in_flight.wait()   # only passes if two sends overlap
        ok.set()

    fwd = ShardedForwarder(send=send, shards=2, queue_size=8)
    fwd.start()
    try:
        fwd.submit(ForwardTask(a, {"seq": 1}))
        fwd.submit(ForwardTask(b, {"seq": 1}))
        assert ok.wait(3.0), "sends did not overlap — the shards are not parallel"
    finally:
        fwd.stop()


# -------------------------------------------------------------- backpressure

def test_a_full_queue_drops_and_counts_rather_than_blocking():
    """
    Bounded, and it drops rather than blocking. Blocking would put the stall back on
    the MQTT thread and restart the retransmit amplification this class exists to
    remove. A counted drop is honest, bounded, and shows up in the loss metric.
    """
    release = threading.Event()

    def send(envelope, context):
        release.wait(5.0)

    fwd = ShardedForwarder(send=send, shards=1, queue_size=2, put_timeout_s=0.01)
    fwd.start()
    try:
        accepted = sum(fwd.submit(ForwardTask("shelf-a1", {"seq": s})) for s in range(20))
        assert accepted < 20, "nothing was shed under sustained overload"
        assert fwd.stats()["dropped"] == 20 - accepted
    finally:
        release.set()
        fwd.stop()


def test_queue_depth_is_reported():
    release = threading.Event()

    def send(envelope, context):
        release.wait(5.0)

    fwd = ShardedForwarder(send=send, shards=1, queue_size=8, put_timeout_s=0.01)
    fwd.start()
    try:
        for seq in range(4):
            fwd.submit(ForwardTask("shelf-a1", {"seq": seq}))
        time.sleep(0.05)
        assert fwd.stats()["queue_depth"] >= 1
    finally:
        release.set()
        fwd.stop()


# ------------------------------------------------------------------ failure

def test_a_failing_send_is_counted_and_the_worker_survives():
    attempts: list[int] = []
    done = threading.Event()

    def send(envelope, context):
        attempts.append(envelope["seq"])
        if envelope["seq"] == 0:
            raise RuntimeError("iot-ingest is down")
        done.set()

    fwd = ShardedForwarder(send=send, shards=1, queue_size=8)
    fwd.start()
    try:
        fwd.submit(ForwardTask("shelf-a1", {"seq": 0}))
        fwd.submit(ForwardTask("shelf-a1", {"seq": 1}))
        assert done.wait(2.0), "the worker died on the first failure"
    finally:
        fwd.stop()

    assert attempts == [0, 1]
    assert fwd.stats()["failed"] == 1
    assert fwd.stats()["forwarded"] == 1


def test_a_failed_forward_is_not_retried():
    """
    Deliberate: retrying would change the loss characteristics of the write path, and
    loss here is a reported metric rather than something to paper over.
    """
    attempts: list[int] = []
    done = threading.Event()

    def send(envelope, context):
        attempts.append(envelope["seq"])
        if envelope["seq"] == 0:
            raise RuntimeError("boom")
        done.set()

    fwd = ShardedForwarder(send=send, shards=1, queue_size=8)
    fwd.start()
    try:
        fwd.submit(ForwardTask("shelf-a1", {"seq": 0}))
        fwd.submit(ForwardTask("shelf-a1", {"seq": 1}))
        assert done.wait(2.0)
    finally:
        fwd.stop()

    assert attempts.count(0) == 1


# ------------------------------------------------------------ trace context

def test_the_captured_trace_context_reaches_the_worker():
    """
    The handoff is where a trace fragments. The context is captured on the MQTT thread
    inside the device-rooted span and re-attached in the worker, so the HTTP client
    span stays a child of `edge.triage` and the device -> ERP chain remains ONE trace.
    """
    seen: list[object] = []
    done = threading.Event()
    marker = object()

    def send(envelope, context):
        seen.append(context)
        done.set()

    fwd = ShardedForwarder(send=send, shards=1, queue_size=8)
    fwd.start()
    try:
        fwd.submit(ForwardTask("shelf-a1", {"seq": 1}, context=marker))
        assert done.wait(2.0)
    finally:
        fwd.stop()

    assert seen == [marker]


# ------------------------------------------------------------- lifecycle

def test_stop_drains_what_is_already_queued():
    received: list[int] = []

    def send(envelope, context):
        time.sleep(0.002)
        received.append(envelope["seq"])

    fwd = ShardedForwarder(send=send, shards=2, queue_size=64)
    fwd.start()
    for seq in range(20):
        fwd.submit(ForwardTask(f"shelf-{seq % 4}", {"seq": seq}))
    fwd.stop(timeout_s=5.0)

    assert len(received) == 20


def test_submitting_before_start_is_rejected():
    fwd = ShardedForwarder(send=lambda e, c: None, shards=1, queue_size=4)
    with pytest.raises(RuntimeError):
        fwd.submit(ForwardTask("shelf-a1", {"seq": 1}))


def test_queue_depth_is_readable_without_the_counter_lock():
    """
    The MQTT thread reads depth on every message. It must not have to queue behind the
    workers for the counter lock to do it — that would reinstate the bottleneck.
    """
    fwd = ShardedForwarder(send=lambda e, c: None, shards=2, queue_size=4)
    assert fwd.queue_depth() == 0

    fwd._lock.acquire()   # simulate a worker mid-update
    try:
        assert fwd.queue_depth() == 0   # would deadlock if it needed the lock
    finally:
        fwd._lock.release()


def test_stats_shape():
    fwd = ShardedForwarder(send=lambda e, c: None, shards=3, queue_size=4)
    stats = fwd.stats()
    assert stats["shards"] == 3
    assert stats["queue_capacity"] == 12
    for key in ("forwarded", "failed", "dropped", "queue_depth"):
        assert stats[key] == 0
