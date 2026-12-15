# Hardware — Bill of Materials, Wiring, Calibration

Read [README.md](README.md) §1 first: this rig is the **ecological-validity instrument**, not
the load generator. It is deliberately small. Buying more sensors does not buy more findings.

## 1. The sensing design (why these sensors)

The research needs a physical quantity that (a) maps onto an existing ERP field, (b) can
**diverge from ERP belief on demand and repeatably**, and (c) is noisy enough that deciding
what to do about a divergence is a genuine judgement rather than a comparison.

The chosen pairing does all three with two cheap sensors:

| Modality | Sensor | Plays the role of |
|---|---|---|
| **Authoritative movement ledger** | RFID gate — every item scanned as it enters/leaves the shelf | *Truth.* Mirrors the existing `StockMovement` ledger in inventory-service |
| **Noisy on-hand estimate** | Load cell under the shelf — weight ÷ unit mass | *Belief-check.* Drifts with temperature, creep, and vibration |

**Divergence = ledger count − weight-derived count.**

This gives you a discrepancy-injection protocol that is physical, instant, and perfectly
repeatable: **remove one item without scanning it out.** That is shrinkage. Scan an item out
and put it back unscanned — that is a misplacement. No manual bookkeeping, no spreadsheet of
what you think is on the shelf.

And it makes the AI's job real. A −0.7-unit divergence could be shrinkage, a miscount, or
30 minutes of thermal drift on the load cell. C0 (the rule) can only compare against a fixed
threshold. C1 retrieves the tolerance policy and the recent reading history and decides. That
gap is the measurement.

Cold chain is the **second decision shape** (cumulative exposure over a time window, not an
instantaneous threshold), included to show the finding generalises across decision types
rather than being an artefact of one.

## 2. Bill of materials

Prices are indicative USD for typical hobby-market parts; expect lower via AliExpress/local.

### Tier 1 — required (Phase 3 minimum)

| # | Item | Qty | Purpose | Notes |
|---|---|---|---|---|
| 1 | **ESP32-C3 or -S3 dev board** | **3** | 2 shelf nodes + 1 cold-chain node | **None held — all three must be bought.** Three lets you test multi-device fan-in and keep one node as an undisturbed control. Buy C3/S3 rather than WROOM-32 even if BLE is deferred: same price bracket, and §7 explains why mixing families later invalidates the transport comparison |
| 2 | **Load cell, straight bar, 1 kg** + **HX711** amplifier | **2–3** | Shelf weight → unit count | 1 kg gives better resolution than 5 kg for small items. HX711 has its own 24-bit ADC — **never** use the ESP32's ADC for this |
| 3 | **Calibration weight set** (e.g. 100 g + 200 g + 500 g, or 10 × 50 g) | 1 | Two-point calibration + drift checks | Non-negotiable. Uncalibrated load cells make every number indefensible |
| 4 | **MFRC522** RFID reader (13.56 MHz, SPI) | **2** | Gate scan in / gate scan out | ~2–5 cm range, one tag at a time — correct for a gate, wrong for bulk shelf reads (see §5) |
| 5 | **MIFARE Classic 1K tags/cards** | **25–30** | One per stock item | Buy the sticker form factor for boxes |
| 6 | **Identical dummy items of known mass** | ~20 | The "stock" | Identical M8 bolts, sealed boxes, anything uniform. Weigh 10 and use the mean as unit mass |
| 7 | **Raspberry Pi 4 or 5, ≥4 GB** + ≥32 GB microSD (or SSD) | 1 | Edge tier: Mosquitto + edge-agent | You have this. 4 GB is enough for broker + agent; 8 GB if you want the Phase-6 edge model |
| 8 | Breadboards, Dupont jumpers, USB cables, powered USB hub | — | | Mains-power the ESP32s — battery duty-cycling is a confound you do not want |
| 9 | Rigid mounting plate + spacers for the load cell | 1 set | Mechanical | See §4 — this is the #1 source of bad weight data |

**Approx. total: $60–90.** That is the whole required spend.

### Tier 2 — strongly recommended

| # | Item | Qty | Purpose |
|---|---|---|---|
| 10 | **BME280** (temp/humidity/pressure, I²C) | 2 | Cold-chain excursion → cumulative-exposure decision |
| 11 | **DS18B20** waterproof probe (1-Wire) | 2 | Probe-in-package temperature; more realistic than ambient |
| 12 | **VL53L0X** time-of-flight distance sensor (I²C) | 2 | Bin fill level — a **second, independent estimate of the same quantity** as the load cell |
| 13 | **MPU6050** IMU (I²C) | 1 | Shock/drop → damage-claim decision; also the natural source of impulse event bursts |

Item 12 is the sleeper. Two sensors that disagree gives you **RAG over conflicting evidence** —
a decision shape the current testbed cannot produce at all, and one no LLM-in-microservices
paper has measured.

### Tier 3 — optional, only if a specific RQ needs it

| Item | Adds | Cost of adding |
|---|---|---|
| Reed switch / magnetic door sensors ×2 | Zone-entry events, near-free event volume | Trivial |
| Relay module + LED stack light / buzzer | Visible actuation feedback — excellent for demo video and defence | Trivial |
| UHF RFID module (YRM100 / M100, UART) | True **bulk** shelf reads; replaces the load cell as primary counter | ~$25–40, and it changes the sensing design — see §5 |
| Pi Camera / USB webcam | Barcode or vision-based identification; multimodal RAG | Large scope increase — out of scope per README §7 |
| PZEM-004T energy meter | Machine utilisation / OEE for a production-ERP angle | **Mains voltage. Do not wire this unless you are qualified to.** |

## 3. Wiring — ESP32-WROOM-32

Avoid GPIO 6–11 (SPI flash). Avoid 0, 2, 12, 15 for anything driven at boot (strapping pins).

**Shelf node** (HX711 + MFRC522):

| Signal | ESP32 pin |
|---|---|
| HX711 `DT` | GPIO 16 |
| HX711 `SCK` | GPIO 4 |
| HX711 `VCC` / `GND` | 3V3 / GND |
| MFRC522 `SDA/SS` | GPIO 5 |
| MFRC522 `SCK` | GPIO 18 |
| MFRC522 `MOSI` | GPIO 23 |
| MFRC522 `MISO` | GPIO 19 |
| MFRC522 `RST` | GPIO 27 |
| MFRC522 `3.3V` / `GND` | 3V3 / GND |

**Cold-chain node** (BME280 I²C + DS18B20 1-Wire):

| Signal | ESP32 pin |
|---|---|
| BME280 `SDA` / `SCL` | GPIO 21 / GPIO 22 |
| DS18B20 `DQ` | GPIO 17, with a **4.7 kΩ pull-up to 3V3** |
| VL53L0X (if fitted) | shares I²C — GPIO 21 / 22 |

Notes: MFRC522 is a **3.3 V** part — do not feed it 5 V. If you add an HC-SR04 ultrasonic
instead of the VL53L0X, its echo pin is 5 V logic and needs a divider; the VL53L0X is 3.3 V
native and avoids the problem, which is why it is the recommendation.

## 4. Load-cell mechanics and calibration

Getting this wrong is the most common way a smart-shelf experiment produces unusable data.

**Mounting.** A straight-bar load cell must be mounted with **one end rigidly fixed and the
other end free**, with spacers so neither end touches the base. Bolted flat to a surface it
measures nothing useful. The shelf platform attaches to the free end only.

**Calibration protocol** (record in `devices/registry/calibration/<device_id>.yaml`):

1. Let the node run ≥30 min so the amplifier reaches thermal steady state.
2. Empty platform → record raw mean over 60 s → this is `offset` (tare).
3. Place a known mass (e.g. 500 g) → record raw mean over 60 s → `scale = (raw − offset) / mass`.
4. Verify with a second known mass; record the error. If it exceeds 1 %, remount and repeat.
5. Weigh 10 dummy items individually; record `unit_mass_g` mean **and standard deviation** —
   the SD sets the floor on how small a discrepancy is physically detectable, and belongs in
   the paper.
6. Record ambient temperature and the date. Re-tare at the start of every measurement session.

**Sampling.** HX711 runs at 10 SPS by default, or 80 SPS with the `RATE` pin pulled high.
10 SPS is plenty — publish a **median of N samples**, not raw readings, and note that the
median filter is part of the device contract, not an implementation detail.

**Drift is a feature.** Do not filter it away. Thermal drift is precisely what makes the
"is this shrinkage or is this the sensor?" decision non-trivial for C1.

## 5. If you switch to UHF RFID

A UHF module (YRM100 class) reads a whole shelf at once, which makes the load cell redundant
as a counter. It is tempting — but it removes the noisy modality, and with it the judgement
the AI is supposed to exercise. The divergence becomes a clean integer difference that any
`if` statement resolves correctly, and C1 has nothing to contribute over C0.

**Recommendation: keep the load cell as the primary counter.** If you buy a UHF module, use it
as a *third* modality (a periodic authoritative audit) rather than a replacement — that turns
it into a ground-truth oracle for the physical rig, which is genuinely useful.

## 6. Raspberry Pi role

Edge tier only. The 17-container core stack stays on the workstation — do not try to run it on
the Pi.

| Runs on the Pi | Not on the Pi |
|---|---|
| Mosquitto (MQTT 5, ACLs, TLS) | Any core ERP service |
| `edge-agent` (triage, aggregation, registry enrichment) | Kafka, Postgres, the observability stack |
| *Optional Phase 6:* a 1 B-parameter local model for edge-vs-central placement | rag-service / llm-gateway |

Wire the Pi over **Ethernet**. If it also acts as the AP for the ESP32s, you get a controlled RF
environment for free — otherwise your p99 latency is a measurement of the building's WiFi.

## 7. Purchase decision

If you buy exactly one thing today: **2 × (1 kg load cell + HX711) and a calibration weight
set.** That is the sensor the entire C0/C1 contribution rests on. RFID and the cold-chain
sensors can follow once Phase 1 proves the software spine.

**If a BLE fleet is planned** ([docs/design/ble-transport.md](../design/ble-transport.md)):
buy **ESP32-C3** or **ESP32-S3** boards instead of the WROOM-32 in item 1. The WROOM-32 is
Bluetooth 4.2 — no extended advertising, no coded PHY — and the connectionless design that
scales past ~8 nodes needs BLE 5.0. C3/S3 carry both radios, which is what keeps `TRANSPORT`
(WiFi vs BLE) a software factor on identical hardware; mixing board families would confound
transport with SoC and make the comparison worthless. Same price bracket, so this costs
nothing except buying the right part first.
