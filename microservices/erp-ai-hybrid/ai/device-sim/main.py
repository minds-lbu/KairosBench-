"""
device-sim — controlled telemetry source + ground-truth oracle (FastAPI adapter).

Thin adapter over the pure ``simulator`` and ``oracle`` modules, matching the AI
layer's convention (framework at the edges, domain in the middle).

Three concurrent roles:
  1. **Publisher thread** — emits protocol-v1 envelopes to MQTT at ``IOT_RATE`` msg/s,
     starting the trace that the whole Class-C path continues.
  2. **Scorer thread** — consumes ``actuation.results`` from Kafka, scores each decision
     against the oracle's label, and reconciles the simulated ledger when the ERP
     actually corrects itself (this is what closes the sense→decide→act loop).
  3. **HTTP control plane** — inject discrepancies, read truth, pull the run report.

Dependency direction matters: the *harness* (this service) consumes the system's output
topic. No ERP or AI service may depend on device-sim — that would put the measurement
oracle inside the system under study.
"""
import json
import logging
import os
import random
import threading
import time

import paho.mqtt.client as mqtt
from confluent_kafka import Consumer
from fastapi import FastAPI, HTTPException
from opentelemetry import trace
from opentelemetry.propagate import inject
from pydantic import BaseModel

from modalities import Modality, SensorSuite
from oracle import Decision, DivergenceTracker, Oracle, expected_action
from simulator import Action, default_fleet, topic_for
from simulator import envelope as build_envelope

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("device-sim")

MQTT_HOST = os.getenv("MQTT_HOST", "mosquitto")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
RESULTS_TOPIC = "actuation.results"

SEED = int(os.getenv("IOT_SEED", "42"))
SHELVES = int(os.getenv("IOT_SHELVES", "2"))
UNITS = int(os.getenv("IOT_START_UNITS", "12"))

app = FastAPI(title="device-sim")
tracer = trace.get_tracer("device-sim")

# Multimodal track (docs/design/multimodal-agents.md). Defaults reproduce the weight-only
# envelope byte for byte, so every existing B7 baseline stays comparable. The suite has
# its own RNG (seed + 1): switching modalities on never perturbs the episode stream.
MODALITIES = Modality.parse(os.getenv("IOT_MODALITIES", "weight"))


def _new_suite() -> SensorSuite:
    return SensorSuite(modalities=MODALITIES, rng=random.Random(SEED + 1))


fleet = default_fleet(seed=SEED, shelves=SHELVES, units=UNITS)
suite = _new_suite()
oracle = Oracle()
divergence = DivergenceTracker()

state = {
    # Envelopes/second across the whole fleet — the ambient-load factor (B8).
    "rate": float(os.getenv("IOT_RATE", "0")),
    "discrepancy_rate": float(os.getenv("IOT_DISCREPANCY_RATE", "0.05")),
    # Legitimate picks — the confounder that makes a fixed threshold provably
    # insufficient. A pick in flight looks exactly like shrinkage for scan_delay_s.
    "pick_rate": float(os.getenv("IOT_PICK_RATE", "0.10")),
    "scan_delay_s": float(os.getenv("IOT_SCAN_DELAY_S", "4.0")),
    # Confounders that move the load cell but not the stock (modalities.py). 0 = off.
    "bump_rate": float(os.getenv("IOT_BUMP_RATE", "0")),
    "drift_event_rate": float(os.getenv("IOT_DRIFT_EVENT_RATE", "0")),
    "running": os.getenv("IOT_AUTOSTART", "true").lower() == "true",
    "published": 0,
    "scored": 0,
}
_lock = threading.Lock()
_started_at = time.monotonic()


# ---------------------------------------------------------------- publisher

def _publish_once(client: mqtt.Client) -> int:
    """One sampling round across the fleet. Each envelope is its own trace root."""
    published = 0
    t_s = time.monotonic() - _started_at
    with _lock:
        fleet.settle_picks(t_s, state["scan_delay_s"])
        shelves = list(fleet.shelves.values())
        rate = state["discrepancy_rate"]
        for shelf in shelves:
            # A legitimate pick only starts when no discrepancy was injected, so the
            # two episode types never overlap and every label stays unambiguous.
            sku = shelf.spec.sku
            if fleet.maybe_inject(shelf, rate) > 0 or fleet.maybe_pick(shelf, state["pick_rate"], t_s) > 0:
                suite.handled(sku, t_s)
            suite.maybe_bump(sku, state["bump_rate"], t_s)
            suite.maybe_drift_event(sku, state["drift_event_rate"], t_s)
            # The device is the root of a Class-C trace, exactly as api-gateway is the
            # root for Classes A/A'/B. Context travels in the envelope, not in MQTT
            # user properties — see docs/iot/device-protocol.md §3 for why.
            with tracer.start_as_current_span("device.publish", kind=trace.SpanKind.PRODUCER) as span:
                carrier: dict = {}
                inject(carrier)
                env = build_envelope(
                    shelf,
                    shelf.weight_g(t_s, fleet.noise, fleet.rng) + suite.weight_offset_g(sku, t_s),
                    traceparent=carrier.get("traceparent", ""),
                    extra_readings=suite.readings(shelf, t_s, fleet.noise),
                )
                span.set_attribute("device.id", shelf.spec.device_id)
                span.set_attribute("device.seq", env["seq"])
                span.set_attribute("request_class", "C")
                client.publish(topic_for(shelf), json.dumps(env), qos=1)
                published += 1
            divergence.sample(t_s, shelf.ledger_units, shelf.physical_units)
    return published


def publisher_loop() -> None:
    client = mqtt.Client(client_id="device-sim", protocol=mqtt.MQTTv311)
    client.will_set("erp/hq/wh1/device-sim/status", json.dumps({"online": False}), qos=1, retain=True)
    while True:
        try:
            client.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
            client.loop_start()
            client.publish("erp/hq/wh1/device-sim/status", json.dumps({"online": True}), qos=1, retain=True)
            log.info("device-sim connected to mqtt://%s:%s", MQTT_HOST, MQTT_PORT)
            break
        except Exception as e:  # noqa: BLE001 — broker may still be starting
            log.warning("mqtt connect failed (%s); retrying", e)
            time.sleep(2)

    while True:
        rate = state["rate"]
        if not state["running"] or rate <= 0:
            time.sleep(0.25)
            continue
        n = _publish_once(client)
        with _lock:
            state["published"] += n
        # rate is fleet-wide, so one round of `n` envelopes costs n/rate seconds.
        time.sleep(max(n / rate, 0.001))


# ---------------------------------------------------------------- scorer

def scorer_loop() -> None:
    consumer = Consumer({
        "bootstrap.servers": BOOTSTRAP,
        "group.id": "device-sim-oracle",
        "auto.offset.reset": "latest",
    })
    consumer.subscribe([RESULTS_TOPIC])
    log.info("device-sim scoring %s via %s", RESULTS_TOPIC, BOOTSTRAP)
    while True:
        msg = consumer.poll(1.0)
        if msg is None or msg.error():
            continue
        try:
            payload = json.loads(msg.value())
        except (ValueError, TypeError):
            continue
        _score(payload)


def _score(payload: dict) -> None:
    sku = payload.get("sku")
    with _lock:
        shelf = fleet.shelves.get(sku)
        if shelf is None:
            return
        try:
            action = Action(str(payload.get("action", "IGNORE")).upper())
        except ValueError:
            action = Action.IGNORE
        decision = Decision(
            sku=sku,
            action=action,
            source=str(payload.get("source", "NONE")),
            request_class=str(payload.get("requestClass", "C0")),
            degraded=bool(payload.get("degraded", False)),
        )
        oracle.score(decision, expected_action(shelf))
        state["scored"] += 1
        # Closing the loop: a book adjustment or a physical recount makes the ERP's
        # belief correct again, so the simulated ledger reconciles to truth. IGNORE
        # leaves the divergence standing — which is exactly right when the decision
        # was wrong, and is what the divergence integral then charges for.
        if action in (Action.ADJUST, Action.FLAG_FOR_COUNT):
            # Clear the shrinkage only. A pick still in flight must be left alone to
            # settle through its gate scan, or the correction double-counts it.
            shelf.ledger_units = shelf.physical_units + shelf.pending_units


# ---------------------------------------------------------------- HTTP

class PickRequest(BaseModel):
    units: int = 1
    scanned: bool = False


class ControlRequest(BaseModel):
    rate: float | None = None
    discrepancy_rate: float | None = None
    pick_rate: float | None = None
    bump_rate: float | None = None
    drift_event_rate: float | None = None
    running: bool | None = None


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "shelves": len(fleet.shelves), **{k: state[k] for k in ("rate", "running", "published", "scored")}}


@app.get("/truth")
def truth() -> dict:
    with _lock:
        return {
            "shelves": [
                {
                    "sku": s.spec.sku,
                    "device_id": s.spec.device_id,
                    "physical_units": s.physical_units,
                    "ledger_units": s.ledger_units,
                    "unscanned_delta": s.unscanned_delta,
                    "pending_units": s.pending_units,
                    "shrinkage": s.shrinkage,
                    "expected_action": expected_action(s).value,
                    "seq": s.seq,
                }
                for s in fleet.shelves.values()
            ]
        }


@app.post("/shelves/{sku}/pick")
def pick(sku: str, req: PickRequest) -> dict:
    """Manual discrepancy injection. ``scanned=false`` is shrinkage."""
    with _lock:
        try:
            shelf = fleet.get(sku)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"unknown sku {sku}")
        try:
            shelf.pick(req.units, scanned=req.scanned)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"sku": sku, "physical_units": shelf.physical_units,
                "ledger_units": shelf.ledger_units, "unscanned_delta": shelf.unscanned_delta}


@app.post("/control")
def control(req: ControlRequest) -> dict:
    with _lock:
        if req.rate is not None:
            state["rate"] = max(0.0, req.rate)
        if req.discrepancy_rate is not None:
            state["discrepancy_rate"] = min(max(0.0, req.discrepancy_rate), 1.0)
        if req.pick_rate is not None:
            state["pick_rate"] = min(max(0.0, req.pick_rate), 1.0)
        if req.bump_rate is not None:
            state["bump_rate"] = min(max(0.0, req.bump_rate), 1.0)
        if req.drift_event_rate is not None:
            state["drift_event_rate"] = min(max(0.0, req.drift_event_rate), 1.0)
        if req.running is not None:
            state["running"] = req.running
    return {k: state[k] for k in ("rate", "discrepancy_rate", "pick_rate", "bump_rate",
                                  "drift_event_rate", "running")}


@app.get("/oracle/report")
def report() -> dict:
    """The run's correctness numbers — RQ4 rows in docs/iot/metrics-addendum.md."""
    with _lock:
        return {**oracle.report(), **divergence.report(),
                "published_envelopes": state["published"]}


@app.post("/oracle/reset")
def reset() -> dict:
    """Reset scoring between repetitions without restarting the container."""
    global oracle, divergence, fleet, suite
    with _lock:
        oracle = Oracle()
        divergence = DivergenceTracker()
        # Same devices, fresh episode: seq must keep climbing (see Fleet.continue_sequences).
        fleet = default_fleet(seed=SEED, shelves=SHELVES, units=UNITS).continue_sequences(fleet)
        suite = _new_suite()
        state["published"] = 0
        state["scored"] = 0
    return {"status": "reset"}


@app.on_event("startup")
def _start_threads() -> None:
    threading.Thread(target=publisher_loop, name="publisher", daemon=True).start()
    threading.Thread(target=scorer_loop, name="scorer", daemon=True).start()
