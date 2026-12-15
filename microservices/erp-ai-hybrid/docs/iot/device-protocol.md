# Device Protocol v1

The contract between every telemetry source and the core. `ai/device-sim` and the physical
ESP32 rig both emit this; nothing downstream may distinguish them. Freeze this before Phase 1.

## 1. Envelope

JSON, to match the repo's dependency-light convention and stay inspectable in `mosquitto_sub`.
CBOR/protobuf is a later optimisation and would need a re-baseline of payload-size metrics.

```json
{
  "schema_version": 1,
  "device_id": "shelf-a1",
  "fw_version": "0.3.1",
  "site": "hq",
  "zone": "wh1",
  "seq": 10432,
  "sent_at": "2026-08-01T09:14:22.481Z",
  "traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
  "readings": [
    { "stream": "weight",   "value": 812.4, "unit": "g",  "quality": "ok",   "samples": 9 },
    { "stream": "temp_c",   "value": 6.2,   "unit": "C",  "quality": "ok" },
    { "stream": "rfid_out", "value": "E2004A1B", "unit": "epc", "quality": "ok" }
  ]
}
```

Field rules:

- `seq` — strictly monotonic per device, survives reboot (NVS-backed). This, not `sent_at`, is
  the ordering and loss-detection key. Gap in `seq` = dropped messages, and that count is a
  reported metric.
- `sent_at` — **best-effort device clock.** Never use it for latency arithmetic (README §6).
- `traceparent` — W3C context, see §3.
- `fw_version` — becomes a span attribute so results are attributable to a build.
- `quality` — `ok | stale | uncalibrated | fault`. A node that has lost tare reports
  `uncalibrated` rather than silently lying; the decision path must handle it.
- Batching: multiple `readings` per envelope is allowed and expected under aggregation. One
  envelope = one MQTT message = one trace.

## 2. Topics

**MQTT** — `erp/{site}/{zone}/{device_id}/{stream}`

| Topic | Direction | QoS | Retain |
|---|---|---|---|
| `erp/hq/wh1/shelf-a1/weight` | uplink | 1 | no |
| `erp/hq/wh1/shelf-a1/rfid` | uplink | 1 | no |
| `erp/hq/wh1/+/status` | uplink + LWT | 1 | **yes** |
| `erp/hq/wh1/shelf-a1/cmd/{name}` | downlink | 1 | no |

QoS 1 (at-least-once) throughout — so **duplicate handling is mandatory**, deduped on
`(device_id, seq)` at the edge. QoS 2 would hide a real distributed-systems property the paper
should exhibit rather than configure away.

**Kafka** — continues the existing `assist.requests` / `assist.responses` naming:

| Topic | Produced by | Consumed by |
|---|---|---|
| `telemetry.raw` | iot-ingest | discrepancy detector |
| `telemetry.discrepancy` | discrepancy detector | C0 rule handler / C1 llm-gateway path |
| `actuation.commands` | C0 / C1 | inventory-service, order-service adapters |
| `actuation.results` | ERP adapters | oracle scorer, edge-agent |

## 3. Trace context — the hard part

An end-to-end trace must span **device → edge → ingest → Kafka → decision → ERP write**, or the
latency decomposition in the metrics addendum is not derivable.

**Decision: carry `traceparent` in the payload envelope, not MQTT 5 user properties.**

Rationale — MQTT 5 user properties are the "correct" place, but the common ESP32 Arduino
clients (`PubSubClient`, `AsyncMqttClient`) are MQTT 3.1.1 only and cannot emit them; only
ESP-IDF's `esp-mqtt` supports MQTT 5. Putting the context in the envelope works on every client,
keeps the simulator and the rig byte-identical, and means the schema owns the contract rather
than the transport. Cost: a broker-level bridge cannot re-route on it. Acceptable.

The device **starts the trace** (it is the root of a Class-C request, as api-gateway is for
A/A′/B). Generating a valid 16-byte trace ID on an ESP32 needs a proper entropy source —
use `esp_random()`, seeded by the hardware RNG once WiFi is up.

The edge-agent and iot-ingest **extract and continue** that context explicitly, the same way
`ai/rag-worker/main.py` does for Kafka. Do not expect auto-instrumentation to do it: as
documented in the README's Kafka note, the Python Kafka instrumentation attaches producer
context as a *span link* and starts a new trace, while the Java agent makes the consumer a
*child*. That asymmetry already bit this project once. `scripts/trace_metrics.py` walks
parent-child within a single trace and will silently under-report if the chain fragments.

Span naming, matching the existing `rag.retrieve` / `rag.generate` convention:
`iot.ingest`, `iot.detect`, `iot.decide` (INTERNAL kind, so RPC-count metrics stay comparable),
tagged `request_class=C0|C1`, `device_id`, `fw_version`, `divergence_units`.

## 4. Device trust

Devices cannot perform the interactive JWT login that `api-gateway` enforces. This is a
**second, deliberate trust boundary** — document it as such rather than leaving it looking
like a gap:

- Per-device credentials in Mosquitto (username = `device_id`, password or client cert), with
  an **ACL restricting each device to its own topic subtree**. A compromised shelf node must
  not be able to publish as another.
- TLS on 8883 for the device→broker hop. Self-signed CA is fine for a lab; record the fact.
- `iot-ingest` authenticates the *edge*, not individual devices, and mints a service token for
  its ERP writes. Device identity travels as data (`device_id`, verified at the broker), not as
  the ERP caller identity.
- Rotation and revocation are out of scope (README §7); say so explicitly in the paper.

## 5. Device behaviour contract

Required of both the simulator and the firmware:

1. **Store-and-forward.** On broker loss, buffer envelopes in a ring buffer (≥500 on the ESP32,
   NVS or SPIFFS) and replay on reconnect, oldest first, preserving `seq`.
2. **Exponential backoff with jitter** on reconnect — without jitter, a fleet reconnects in
   lockstep and you measure a thundering herd you accidentally built.
3. **Last Will and Testament** on `.../status` so the edge learns of an ungraceful drop.
4. **Median-of-N filtering** before publish (N configurable, reported).
5. **Publish on change or on interval**, whichever is configured — the interval is what
   `IOT_RATE` scales in the ambient-load experiments.

Item 1 is not just robustness — pulling the WiFi and reconnecting is how the physical rig
generates an **authentic replay burst** for the backpressure and `shed`-mode experiments.
The simulator must reproduce the same burst shape on demand.

## 6. Optional multimodal streams (protocol v1-compatible)

Added for the multimodal track ([docs/design/multimodal-agents.md](../design/multimodal-agents.md)).
They ride in the same envelope as further `readings`, after `weight`, so every consumer that
reads only `weight` (edge-agent's triage, iot-ingest's detector) is unaffected. `device-sim`
emits them when `IOT_MODALITIES` names them; the default (`weight`) is byte-identical to before.

| Stream | Unit | Sensor | Meaning |
|---|---|---|---|
| `tof_mm` | mm | VL53L0X | distance to the stock surface; fill units = (empty − mm) / unit height. A hand in the bin reads short |
| `imu_rms_g` | g | MPU6050 | RMS dynamic acceleration over the envelope interval (gravity removed) |
| `imu_peak_g` | g | MPU6050 | peak dynamic acceleration — crest factor (peak/RMS) separates handling from vibration |
| `gyro_rms_dps` | dps | MPU6050 | RMS rotation rate — lifting tilts stock, a forklift does not |
| `temp_c` | °C | BME280 / DS18B20 | ambient temperature; conditions the load cell's thermal drift |

The node computes the IMU features from its 100 Hz stream before publishing; the raw window
never leaves it. The on-device alternative — classifying the window with the int8 TFLite
model from `research/ml/imu_tf.py` — is the M4 firmware step.

### Edge → core: fused beliefs (`POST perception-service /v1/beliefs/edge`)

When fusion runs on the Pi (`FUSION_PLACEMENT=edge`), the fusion-agent sends one belief per
envelope instead of the frames:

```json
{ "sku": "SKU-900", "seq": 10432, "encoder_version": "97d3a922fce7",
  "belief": { "bits": 4, "mu_q": [..16 ints..], "mu_scale": 0.11, "logvar_q": [..16..], "logvar_scale": 0.4 },
  "conflict_d2": 3.2, "share": { "weight": 0.61, "tof": 0.22, "imu": 0.17 },
  "present": ["weight", "tof", "imu"], "now": { "weight": 652.1, "tof_mm": 168.0, "temp_c": 21.0 },
  "wire_bytes": 20 }
```

`MSG_BUDGET_BYTES` sets `bits` (perception/codec.py); `wire_bytes` is the packed binary size.
The core rejects a belief whose `encoder_version` differs from the model it serves, or whose
age exceeds `EDGE_BELIEF_MAX_AGE_S`. The ledger never leaves the core: `now` carries raw
readings, and the belief-dependent context is computed where the ledger lives.
