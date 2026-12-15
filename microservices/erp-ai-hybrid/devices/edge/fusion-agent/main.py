"""
fusion-agent — MQTT in, budgeted fused beliefs out to perception-service.

Runs on the Pi next to mosquitto and edge-agent when FUSION_PLACEMENT=edge (compose
profile ``edge-fusion``). A second MQTT subscriber: it never touches edge-agent's
dedupe/triage path or the measured WiFi/MQTT → iot-ingest flow.

The MQTT callback only fuses (pure, fast) and enqueues; a sender thread does the HTTP,
so a slow core can never stall QoS-1 acks into broker retransmits (the same reason
edge-agent forwards off the callback thread). A full queue sheds, and says so.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import queue
import threading
import time
from pathlib import Path

import httpx
import paho.mqtt.client as mqtt
from fastapi import FastAPI

from agent import FusionAgent
from perception.features import Calibration
from perception.model import ShelfFusionModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("fusion-agent")

MQTT_HOST = os.getenv("MQTT_HOST", "mosquitto")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
TOPIC = os.getenv("FUSION_TOPIC", "erp/+/+/+/weight")
PERCEPTION_URL = os.getenv("PERCEPTION_URL", "http://perception-service:8009")
_budget = os.getenv("MSG_BUDGET_BYTES", "32").strip().lower()
BUDGET = None if _budget in ("raw", "none", "") else int(_budget)
MODEL_PATH = Path(os.getenv("PERCEPTION_MODEL_PATH", str(Path(__file__).parent / "model" / "model.npz")))

agent = FusionAgent(
    ShelfFusionModel.load(MODEL_PATH),
    Calibration(unit_mass_g=float(os.getenv("IOT_UNIT_MASS_G", "48.0")), tare_g=float(os.getenv("IOT_TARE_G", "120.0")),
                tof_empty_mm=float(os.getenv("TOF_EMPTY_MM", "300.0")),
                tof_unit_height_mm=float(os.getenv("TOF_UNIT_HEIGHT_MM", "12.0"))),
    budget_bytes=BUDGET,
)
outbox: "queue.Queue[dict]" = queue.Queue(maxsize=int(os.getenv("FUSION_QUEUE", "256")))
counters = {"sent": 0, "send_failures": 0, "shed": 0}
_stop = threading.Event()


def _on_message(_client, _userdata, msg) -> None:
    try:
        env = json.loads(msg.payload)
    except (ValueError, TypeError):
        return
    payload = agent.observe(env, time.monotonic()) if isinstance(env, dict) else None
    if payload is None:
        return
    try:
        outbox.put_nowait(payload)
    except queue.Full:
        counters["shed"] += 1


def _sender() -> None:
    with httpx.Client(timeout=httpx.Timeout(2.0, connect=1.0)) as http:
        while not _stop.is_set():
            try:
                payload = outbox.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                http.post(f"{PERCEPTION_URL}/v1/beliefs/edge", json=payload).raise_for_status()
                counters["sent"] += 1
            except httpx.HTTPError:
                counters["send_failures"] += 1


def _mqtt() -> None:
    client = mqtt.Client(client_id="fusion-agent", protocol=mqtt.MQTTv311)
    client.on_message = _on_message
    while not _stop.is_set():
        try:
            client.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
            client.subscribe(TOPIC, qos=1)
            log.info("fusion-agent subscribed to %s on %s:%s (budget %s B → %s bits)", TOPIC, MQTT_HOST,
                     MQTT_PORT, BUDGET, agent.bits)
            client.loop_forever()
        except OSError as e:
            log.warning("mqtt connect failed (%s); retrying", e)
            time.sleep(2)


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    threading.Thread(target=_sender, name="sender", daemon=True).start()
    threading.Thread(target=_mqtt, name="mqtt", daemon=True).start()
    yield
    _stop.set()


app = FastAPI(title="fusion-agent", lifespan=lifespan)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "encoder_version": agent.model.config["version"], "budget_bytes": BUDGET}


@app.get("/stats")
def stats() -> dict:
    return {**agent.stats(), **counters, "queued": outbox.qsize()}
