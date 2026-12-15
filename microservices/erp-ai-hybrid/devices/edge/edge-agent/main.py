"""
edge-agent — the Tier-1 fog node (adapter layer).

Runs on the Raspberry Pi next to the Mosquitto broker (docs/iot/hardware.md §6). Thin
adapter over the pure ``dedupe``, ``triage`` and ``forwarder`` modules: subscribes to
device telemetry, drops duplicates, applies the triage policy, and forwards survivors
to iot-ingest.

**The edge is the protocol boundary.** MQTT terminates here and HTTP goes upstream — as
in real deployments, and it keeps the core stack free of an MQTT client. The
device→edge hop is therefore the only place MQTT latency is measured, which is also the
only clock domain where device timing is meaningful (docs/iot/README.md §6).

**Forwarding is off the MQTT thread.** Paho serialises callbacks on one network thread,
so a synchronous POST here throttles the whole fleet to one envelope per HTTP round
trip — and stalls QoS-1 acks, which makes the broker retransmit, which adds load. The
callback now does only the cheap pure work (parse, dedupe, triage) and hands the
forward to a device-sharded worker; see ``forwarder.py`` for the design and its costs.
"""
import json
import logging
import os
import threading
import time

import httpx
import paho.mqtt.client as mqtt
from fastapi import FastAPI
from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.propagate import extract

from dedupe import SeqTracker, Verdict
from forwarder import ForwardTask, ShardedForwarder
from triage import Triage, TriagePolicy, primary_reading

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("edge-agent")

MQTT_HOST = os.getenv("MQTT_HOST", "mosquitto")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
INGEST_URL = os.getenv("IOT_INGEST_URL", "http://iot-ingest:8087")
TOPIC = os.getenv("EDGE_TOPIC", "erp/+/+/+/weight")

# One shard per worker thread. Sharding is by device, so raising this raises fleet
# throughput without ever reordering a single device's stream.
FORWARD_SHARDS = int(os.getenv("EDGE_FORWARD_SHARDS", "4"))
FORWARD_QUEUE = int(os.getenv("EDGE_FORWARD_QUEUE", "256"))
FORWARD_PUT_TIMEOUT_S = float(os.getenv("EDGE_FORWARD_PUT_TIMEOUT_S", "0.05"))

app = FastAPI(title="edge-agent")
tracer = trace.get_tracer("edge-agent")

tracker = SeqTracker(window=int(os.getenv("EDGE_DEDUPE_WINDOW", "512")))
triage = Triage(TriagePolicy(
    deadband=float(os.getenv("EDGE_DEADBAND_G", "15")),
    heartbeat_s=float(os.getenv("EDGE_HEARTBEAT_S", "30")),
))

counters = {"received": 0, "submitted": 0, "shed": 0}
_client = httpx.Client(
    timeout=float(os.getenv("EDGE_FORWARD_TIMEOUT_S", "5")),
    # The pool must outnumber the workers, or forwards serialise on connections
    # instead of on the callback thread — the same bottleneck in a new place.
    limits=httpx.Limits(
        max_connections=FORWARD_SHARDS * 2,
        max_keepalive_connections=FORWARD_SHARDS,
    ),
)
_started_at = time.monotonic()


def _send(envelope: dict, captured_context) -> None:
    """
    Runs on a forwarder worker. Re-attaches the context captured on the MQTT thread so
    httpx's auto-instrumentation parents its CLIENT span to ``edge.triage`` exactly as
    it did when the POST was inline — the device→ERP chain stays ONE trace.

    Handing work to another thread is precisely where a trace fragments, and this
    project has been bitten by that before (see the Kafka span-link note in README).
    Nothing here relies on auto-instrumentation noticing the thread hop.

    Raises on failure; the worker counts it. A failed forward is a failed forward: the
    discrepancy stays open upstream and the divergence integral keeps charging for it.
    """
    token = otel_context.attach(captured_context) if captured_context is not None else None
    try:
        response = _client.post(f"{INGEST_URL}/telemetry", json=envelope)
        response.raise_for_status()
    finally:
        if token is not None:
            otel_context.detach(token)


forwarder = ShardedForwarder(
    send=_send,
    shards=FORWARD_SHARDS,
    queue_size=FORWARD_QUEUE,
    put_timeout_s=FORWARD_PUT_TIMEOUT_S,
)


def handle_envelope(env: dict) -> bool:
    """
    Dedupe → triage → hand off. Returns True iff the envelope was accepted for
    forwarding; the POST itself happens on a worker.

    Pure orchestration over the domain modules, and safe to call from a test. The
    tracker and the triage policy are only ever touched from the MQTT thread, which is
    why neither needs a lock.
    """
    counters["received"] += 1
    device_id = str(env.get("device_id", ""))
    seq = int(env.get("seq", 0))

    if tracker.accept(device_id, seq) is Verdict.DUPLICATE:
        return False

    reading = primary_reading(env)
    if reading is None:
        return False

    now_s = time.monotonic() - _started_at
    decision = triage.evaluate(device_id, reading["stream"], float(reading["value"]), now_s)
    if not decision.forward:
        return False

    env["edge"] = {"reason": decision.reason.value, "gap_rate": tracker.gap_rate()}
    submitted = forwarder.submit(
        ForwardTask(device_id=device_id, envelope=env, context=otel_context.get_current())
    )
    if submitted:
        counters["submitted"] += 1
    else:
        counters["shed"] += 1
    return submitted


def _on_message(_client_, _userdata, msg) -> None:
    try:
        env = json.loads(msg.payload)
    except (ValueError, TypeError):
        return
    # Continue the device's trace explicitly. The context rides in the envelope body,
    # not in MQTT user properties, so every 3.1.1 client works — see device-protocol §3.
    ctx = extract({"traceparent": str(env.get("traceparent", ""))})
    with tracer.start_as_current_span("edge.triage", context=ctx, kind=trace.SpanKind.CONSUMER) as span:
        span.set_attribute("messaging.system", "mqtt")
        span.set_attribute("messaging.destination.name", msg.topic)
        span.set_attribute("device.id", str(env.get("device_id", "")))
        span.set_attribute("device.seq", int(env.get("seq", 0)))
        span.set_attribute("request_class", "C")
        forwarded = handle_envelope(env)
        span.set_attribute("edge.forwarded", forwarded)
        # Queue depth at hand-off time: the RQ4 backpressure signal, sampled where it
        # actually builds rather than scraped after the fact. Lock-free on purpose —
        # stats() takes the counter lock, and contending for it on every message would
        # put a bottleneck back on the thread this whole change exists to free.
        span.set_attribute("edge.queue_depth", forwarder.queue_depth())


def mqtt_loop() -> None:
    client = mqtt.Client(client_id="edge-agent", protocol=mqtt.MQTTv311)
    client.on_message = _on_message
    while True:
        try:
            client.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
            break
        except Exception as e:  # noqa: BLE001 — broker may still be starting
            log.warning("mqtt connect failed (%s); retrying", e)
            time.sleep(2)
    client.subscribe(TOPIC, qos=1)
    log.info("edge-agent subscribed to %s, forwarding to %s", TOPIC, INGEST_URL)
    client.loop_forever()


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "broker": f"{MQTT_HOST}:{MQTT_PORT}", "ingest": INGEST_URL}


@app.get("/stats")
def stats() -> dict:
    """
    Edge-side inputs to the RQ2 loss row and the RQ3 amplification row.

    ``forwarded`` and ``forward_errors`` are kept at the top level even though they now
    live under ``forward``: ``benchmarks/iot/b8_ambient_load.sh`` snapshots this whole
    document per rate level, and a shape change would split B8 result files either side
    of this commit for no benefit.
    """
    forward = forwarder.stats()
    return {
        **counters,
        "forwarded": forward["forwarded"],
        "forward_errors": forward["failed"],
        "dedupe": tracker.stats(),
        "triage": triage.stats(),
        "forward": forward,
    }


@app.on_event("startup")
def _start() -> None:
    forwarder.start()
    threading.Thread(target=mqtt_loop, name="mqtt", daemon=True).start()


@app.on_event("shutdown")
def _stop() -> None:
    forwarder.stop()
    _client.close()
