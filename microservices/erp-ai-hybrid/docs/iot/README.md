# IoT Extension — Project Arrangement

Status: **Phases 0–2 built and unit-tested; Phase 3 (physical rig) awaiting hardware.** This
directory defines the structure, contracts, and delivery phases for extending the testbed
from an AI-hybrid ERP to a **cyber-physical** AI-hybrid ERP. Read this before writing any
further IoT code.

Shipped so far: `services/iot-ingest` (64 tests), `ai/device-sim` (33 tests),
`devices/edge/edge-agent` (19 tests), Mosquitto in compose, the IoT knowledge corpus,
`make bench-b7-c0` / `bench-b7-c1` / `bench-b8`. Not yet run: any measurement pass.

Companion docs: [hardware.md](hardware.md) (bill of materials, wiring, calibration) ·
[device-protocol.md](device-protocol.md) (envelope schema, topics, trace context, device trust) ·
[metrics-addendum.md](metrics-addendum.md) (proposed rows for `docs/metrics.md`).

**Forward-looking:** [docs/design/](../design/README.md) extends this to a 10–50 node BLE fleet
and adds Phases 5–9 (ERP domain depth, RBAC knowledge projection, admin surface,
recommendation). Phase 3 below is the WiFi/MQTT rig; the BLE arm is Phase 9 and needs a BLE-5
board — see [ble-transport.md §1](../design/ble-transport.md).

## 1. The governing decision

The physical hardware is **not** the load generator. It is the ecological-validity
instrument — exactly the role `ai/local-llm` plays against `ai/mock-llm`:

| Tier | Component | Role |
|---|---|---|
| **Controlled** | `ai/device-sim` | Deterministic, repeatable telemetry at any rate; owns ground truth; drives every measured run |
| **Ecological** | ESP32 + Raspberry Pi rig | Real sensors, real noise, real network — appendix runs that show the controlled model is not a fiction |

Both speak the **identical wire protocol** (`device-protocol.md`). Nothing downstream of the
MQTT broker can tell them apart.

Consequence for purchasing: you need **few sensors, chosen for decision-richness**, not a
warehouse. The experiment matrix (≥10 reps × request class × failure mode × load × LLM
profile) is physically impossible to run by hand — the simulator runs it; the rig validates it.

## 2. Tier architecture

```
Tier 0 — Device (ESP32, C++/ESP-IDF)
   sense → calibrate → envelope → MQTT publish (QoS 1, LWT)
   store-and-forward ring buffer  ← this is what produces authentic reconnect-storm bursts
        │ MQTT 5 (WiFi)
        ▼
Tier 1 — Edge (Raspberry Pi)
   mosquitto (ACLs, TLS)  →  edge-agent (Python, hexagonal)
   triage / aggregate / dedupe / enrich from device registry
        │ MQTT bridge or HTTP
        ▼
Tier 2 — Core (existing 17-container stack, unchanged topology)
   iot-ingest (Java, 8087) → Kafka telemetry.raw
        → discrepancy detector
        → C0: deterministic rule ──────────────┐
        → C1: llm-gateway → RAG → decision ────┤  (choke point preserved — invariant #2)
                                               ▼
                          inventory-service / order-service write
```

**Invariant #2 is load-bearing here.** `iot-ingest` and `edge-agent` MUST call `llm-gateway`,
never `rag-service` directly. The IoT tier adds services *around* the choke point, never a
second one.

## 3. Repository layout

```
devices/                          # NEW tier — firmware and edge, versioned with the system
  firmware/
    shelf-node/                   # ESP32: load cell + RFID gate
      lib/domain/                 # PURE logic: calibration, tare, debounce, envelope, backoff
      lib/hal/                    # port interfaces (Scale, Reader, Clock, Transport)
      src/                        # ESP32 adapters + main
      test/test_domain/           # Unity tests, run natively (`pio test -e native`)
      platformio.ini
    cold-chain-node/              # ESP32: BME280 / DS18B20
  edge/
    edge-agent/                   # Python 3.12 — domain/ application/ infrastructure/, pytest
    mosquitto/                    # mosquitto.conf, aclfile, certs/ (gitignored)
    provision/                    # reproducible Pi setup (script or ansible)
  registry/
    devices.yaml                  # device_id → sensors, calibration constants, site/zone
    calibration/<device_id>.yaml  # per-device coefficients + date + method
services/
  iot-ingest/                     # NEW Java service :8087 — hexagonal, same shape as llm-gateway
ai/
  device-sim/                     # NEW — controlled telemetry generator + ground-truth oracle
docs/iot/                         # this directory
data/knowledge/
  inventory-tolerance.md          # NEW corpus — so C1's RAG answers are truthful
  cold-chain.md                   # NEW corpus
benchmarks/k6/ or benchmarks/iot/
  b7_actuation.js                 # C0 vs C1 paired comparison
  b8_ambient_load.js              # telemetry as background-load factor
```

Firmware lives **in this repo**, not a side project. A result is attributable to a firmware
version or it is not reproducible — `fw_version` travels in every envelope and lands as a span
attribute, exactly as `model.version` does today.

## 4. Conventions

**Kafka topics** — match the existing `assist.requests` / `assist.responses` style:
`telemetry.raw` · `telemetry.discrepancy` · `actuation.commands` · `actuation.results`

**MQTT topics** — `erp/{site}/{zone}/{device_id}/{stream}`, e.g. `erp/hq/wh1/shelf-a1/weight`.
Status/LWT on `.../status`, downlink on `erp/{site}/{zone}/{device_id}/cmd/{name}`.

**Service ports** — `iot-ingest` **8087** (continues 8080–8086), `device-sim` **8005**
(continues the AI-layer 8001–8004), Mosquitto **1883** / **8883** TLS.

**New `.env` keys**

```bash
MQTT_URL=mqtt://mosquitto:1883
IOT_RATE=0                  # ambient telemetry msgs/s — the new experimental factor
IOT_DISCREPANCY_RATE=0.05   # fraction of readings the simulator makes divergent
IOT_TOLERANCE_UNITS=0.5     # C0 rule threshold; C1 retrieves the policy instead
AI_FAILURE_MODE=fail_open   # extended: fail_open | fail_closed | shed
```

**New Make targets** — `iot-up`, `iot-sim`, `bench-b7`, `bench-b8`, `iot-flash`, `iot-calibrate`.

**Java** — `iot-ingest` follows the migrated hexagonal shape (`domain/model`, `domain/port`,
`application`, `infrastructure/{web,mqtt,kafka}`), test-first per `.claude/skills/tdd`.

**Python** — `edge-agent` and `device-sim` keep FastAPI/paho as thin adapters over a pure
domain module, matching `ai/rag-service`'s `pipeline.py` pattern.

**Firmware** — hexagonal too. Calibration math, tare logic, envelope building, and backoff go
in `lib/domain/` with no Arduino/ESP-IDF includes, so they compile and unit-test on the host.
Only `src/` touches hardware. This is the same ports-and-adapters discipline the services use,
and it is what makes firmware testable in CI without a board attached.

## 5. Delivery phases

Each phase has an exit criterion. Do not start the next one until it is met.

| Phase | Scope | Exit criterion |
|---|---|---|
| **0. Contracts** ✅ | This directory. Envelope schema v1 pinned; metric rows drafted | Schema frozen; rows reviewed against `docs/metrics.md` |
| **1. Controlled spine (no AI)** ✅ | `device-sim`, `iot-ingest`, `telemetry.raw`, C0 rule path | *Code + tests done.* Still to verify on a running stack: a simulated discrepancy produces an ERP write visible as **one connected trace** in Tempo, device→write |
| **2. AI actuation** ✅ | C1 via llm-gateway, IoT knowledge corpus, oracle scoring | *Code + tests done.* Still to run: C0 vs C1 paired comparison, ≥10 reps, accuracy reported |
| **3. Physical rig** | ESP32 firmware, Pi edge, Mosquitto ACLs/TLS, calibration | Rig emits schema-v1 envelopes indistinguishable downstream; appendix run completed |
| **4. Stress factors** | `IOT_RATE` ambient load; reconnect-storm bursts; `shed` mode | B1/B4/B6 re-run under ambient load; backpressure results |

The `shed` outage policy is implemented in the domain (`OutagePolicy.SHED`) but is not yet
driven by an actual backpressure signal — it currently behaves as a manual setting. Wiring
it to consumer lag is Phase 4 work.

Hardware arrives in Phase 3 **on purpose**. The simulator defines the contract; the hardware
conforms to it. Buying and wiring first inverts the dependency and produces a rig that the
software has to be bent around.

## 6. Measurement integrity

Four things a reviewer will attack. Address them in the paper, not after.

**Two telemetry planes must never merge.** Device data is *product* data; OTel is the
*instrument*. They look identical and conflating them destroys the framing invariant. Enforce
physically: device data travels MQTT→Kafka→Postgres and is never scraped into Prometheus;
instrument data travels OTLP→collector→Tempo/Prometheus and never enters a Kafka product topic.

**Clock domains.** ESP32 clock drift will corrupt end-to-end latency. Devices carry a monotonic
`seq` and a best-effort `sent_at`; **all reported latency is measured from the edge Pi's clock
onward** (one clock domain), with device→edge time reported separately and explicitly bounded
by SNTP sync error. State the uncertainty in threats to validity.

**RF environment.** A shared 2.4 GHz band makes your latency tail a measurement of the
building. Wire the Pi over Ethernet and give the ESP32s a dedicated AP; report the setup.

**Baseline contamination.** AI-driven inventory writes mutate the same stock the Class-A saga
reads. Partition: Class C operates on a **disjoint SKU range** (e.g. `SKU-9xx`), or A drifts
between repetitions and every prior baseline number becomes suspect.

## 7. Explicitly out of scope

OTA firmware update · LoRaWAN/NB-IoT (adds a radio-stack variable outside the scope of this testbed) ·
computer-vision item recognition · a production device-management plane · UHF bulk RFID
(noted as an upgrade path in `hardware.md`, not a phase).
