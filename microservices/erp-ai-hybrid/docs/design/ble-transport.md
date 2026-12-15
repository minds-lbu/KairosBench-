# BLE Device Tier — Fleet, Binding, Protocol v1c

Design for 10–50 ESP32 nodes reporting to one Raspberry Pi over Bluetooth Low Energy, without
breaking the governing decision in [docs/iot/README.md §1](../iot/README.md): the rig is the
**ecological-validity instrument**, not the load generator. `device-sim` still generates every
measured run; the fleet exists to prove the simulated model is not a fiction.

## 1. "BLE MQTT" is two things, and only one of them is BLE

MQTT is an application protocol over TCP. BLE has no TCP. There is no such thing as MQTT over
BLE without something in the middle translating. So the real question is which BLE binding
carries the uplink, and where MQTT starts.

**Decision: connectionless BLE 5 extended advertising as the primary uplink; GATT connect-on-
demand for backfill and downlink; MQTT starts at the Pi, in a new `ble-bridge` process.**

| Binding | Nodes per gateway | Usable payload | Downlink | Verdict |
|---|---|---|---|---|
| GATT connection per node | **~7–10** (BlueZ practical ceiling; ESP32 peripheral side is fine) | MTU-negotiable to 247+ B | native | Does not reach 50. Rejected as primary |
| Legacy advertising (BLE 4.2) | hundreds | **26 B** after flags + manufacturer-data header | none | Too small for the envelope. Kept as a degraded arm |
| **Extended advertising (BLE 5.0)** | hundreds | up to 254 B per PDU, coded PHY for range | none | **Primary** |
| WiFi + MQTT (today) | AP-limited | unbounded | native | **Keep.** Comparison arm |

The connection ceiling is the whole argument. A GATT-per-node design hits a hard wall at
single-digit device counts on the gateway side — the Pi's controller schedules every
connection event, and past ~8 links the connection intervals stretch until latency is
unusable. Advertising has no connection state at all, so the ceiling moves from *links* to
*channel airtime*, which at lab scale is not close to binding (§5).

### BOM consequence — the current board cannot do this

`hardware.md` Tier-1 item 1 specifies **ESP32-WROOM-32**, which is **Bluetooth 4.2**. No
extended advertising, no coded PHY, no 2 Mbps PHY. The BLE arm needs a BLE-5 part:

| Board | BLE | WiFi | Note |
|---|---|---|---|
| ESP32-WROOM-32 (current BOM) | 4.2 | ✓ | Legacy-adv arm only |
| **ESP32-C3** | **5.0** | ✓ | Cheapest BLE-5 path, RISC-V, ~same price |
| **ESP32-S3** | **5.0** | ✓ | More RAM for the ring buffer; recommended if budget allows |

Pick a part that has **both radios**, because that is what makes `TRANSPORT` a software factor
on identical hardware. Comparing BLE on a C3 against WiFi on a WROOM-32 confounds transport
with SoC, and the comparison is worthless. Buy 3 × ESP32-C3 (or S3) and flash both arms to the
same boards.

## 2. Protocol v1c — the constrained profile

`device-protocol.md` v1 is ~400 bytes of JSON. The `traceparent` string alone is 55 characters.
Neither fits an advert. v1c is a **binary re-encoding of the same information**, not a new
contract.

**The losslessness rule: `ble-bridge` emits byte-identical protocol-v1 JSON.** Everything from
Mosquitto northward — edge-agent, iot-ingest, Kafka, the decision path — is unchanged and
cannot tell BLE from WiFi from `device-sim`. The governing indistinguishability property is
preserved by moving the translation into the bridge rather than relaxing the schema.

CBOR with integer keys, sized to fit a **legacy** advert so the degraded arm also works:

| Field | Bytes | Encoding |
|---|---|---|
| Manufacturer ID | 2 | `0xFFFF` (BT SIG value reserved for testing) |
| Profile / schema | 1 | `0x1C` = protocol v1c |
| `device_ordinal` | 2 | uint16 → `device_id` via `devices/registry/devices.yaml` |
| `seq` | 3 | uint24, rolling, NVS-backed, monotonic |
| Flags | 1 | `quality` (2 b) · stream mask (3 b) · `fw_version` index (3 b) |
| Reading ×2 | 8 | stream id (1) + int24 scaled by a per-stream fixed exponent |
| MIC | 4 | AES-CCM over `(ordinal, seq, payload)`, `seq` as nonce |
| **Total** | **21** | 5 B spare in a legacy advert |

`fw_version` compresses to a 3-bit index into a registry table rather than a string, because
`fw_version` must survive into the span attributes (device-protocol §1) and a build id is a
deployment fact, not per-message data. Same for `site`/`zone`/`device_id`: all resolved by the
bridge from `device_ordinal`. **The registry becomes load-bearing** — a wrong ordinal mapping
silently mislabels every reading, so `devices.yaml` gets a checksum that the bridge logs at
startup and stamps on its spans.

Extended advertising (254 B) carries the full reading set uncompressed and optionally a trace
seed; the wire format is the same CBOR map with more entries.

## 3. Store-and-forward without acknowledgements

Advertising is fire-and-forget. The node cannot know whether the bridge heard it, which
removes the retry mechanism the v1 contract assumes. Three replacements:

**Redundant advertising.** Repeat each envelope N times across a window (N configurable and
reported, as the median-of-N filter already is). Duplicate suppression falls out for free:
`edge-agent`'s existing `SeqTracker` deduplicates on `(device_id, seq)` — the same mechanism
that exists for MQTT QoS 1 handles redundant adverts unchanged. The bridge deduplicates too,
so the redundancy never reaches MQTT.

**GATT backfill for gaps.** The bridge watches `seq` continuity per device. On a gap it
connects to that node's GATT server, reads the NVS ring buffer over a characteristic, and
disconnects. This is the store-and-forward path, and it is also **where the authentic replay
burst comes from** — device-protocol §5 requires the rig to generate one, and on the WiFi arm
that means physically pulling the network. On BLE the burst is produced deliberately and
repeatably by triggering a backfill, which is strictly better for the backpressure and
`shed`-mode experiments.

Connect-on-demand also keeps the connection budget intact: at most one or two links are open
at any moment, well inside the ~8 ceiling, while 50 nodes advertise concurrently.

**No LWT.** BLE has no Last Will. Substitute bridge-side liveness: a node unheard for
`3 × adv_interval` is marked `stale` and the bridge synthesises the retained
`erp/{site}/{zone}/{device_id}/status` message that the LWT would have produced. The
downstream contract is identical; the detection latency is not, and it is bounded by the
advertising interval rather than the MQTT keepalive. Report both.

## 4. Trace context — the root moves, and that is a finding

A W3C `traceparent` is 25 bytes binary (version + 16-byte trace id + 8-byte span id + flags).
In a 26-byte advert that leaves one byte for data. The device **cannot** root the trace on the
legacy-adv arm.

| Option | Mechanism | Verdict |
|---|---|---|
| (a) Device roots the trace | Full trace id in the advert | Impossible on legacy adv; feasible on extended adv |
| **(b) Bridge roots the trace** | Device sends `(ordinal, seq)`; bridge starts the trace and records `device.uplink_gap_ms` bounded by the adv interval | **Chosen** |
| (c) Device sends a 4-byte seed, bridge expands | Preserves device-rooting semantically | Rejected — 32 bits collide at ~77 k traces |

Consequence, stated plainly rather than hidden: **on the BLE arm the Class-C trace root sits at
Tier 1, not Tier 0.** Trace depth and hop count for Class C therefore differ between
transports. That is not a defect to paper over — it is the RQ1 result: *transport selection
changes the observable dependency graph of a cyber-physical ERP*, and a study that measures
dependency complexity from traces has to say so.

It is also already consistent with the measurement stance the project committed to: docs/iot
§6 states that all reported latency is measured from the edge Pi's clock onward, precisely
because device clocks drift. Option (b) makes the trace agree with the clock domain.

On the extended-adv arm, run option (a) as a second level of `TRANSPORT` and report the
depth/hop delta. That single table is the cleanest evidence for the claim.

**`transport` never enters the envelope.** It is a property of the deployment, so it lives as
an OTel resource attribute on `ble-bridge` spans and as a field in the run manifest — the
instrument plane. Putting it in the product envelope would both break indistinguishability
from `device-sim` and merge the two telemetry planes.

## 5. Capacity budget — 10–50 nodes, one Pi

| Quantity | Value | Source |
|---|---|---|
| Advertising channels | 3 (37/38/39) | BLE core |
| Legacy adv event airtime | ~0.38 ms (3 channels) | 3 × ~128 µs |
| Fleet at 50 nodes × 1 Hz | 19 ms/s | **1.9 % channel occupancy** |
| HCI adv reports at the Pi | 150/s | 50 × 1 Hz × 3 channels |
| BlueZ practical report ceiling (Pi 4) | low thousands/s | — |

Airtime is ~50× oversubscribed relative to need, and the HCI path has ~10× headroom. **The
binding constraint at this scale is neither** — it is *capture rate*: a single-radio scanner
dwells on one channel at a time, so some adverts are missed even at 100 % scan duty. Expect
90 %+ per-envelope capture with 3-channel advertising and continuous scanning; measure it,
report it, and let redundant advertising close the gap.

Capture rate is a **calibration constant, not a nuisance**. `device-sim` must reproduce it
(§7), or the controlled tier stops modelling the ecological tier and the whole two-tier
argument collapses.

Collision behaviour is the honest scaling limit: adv events are randomised by 0–10 ms, so loss
grows gracefully rather than cliffing. Extrapolating the budget above, one Pi stays healthy to
several hundred nodes on advertising alone — comfortably past the 50 this design targets, and
the reason the connectionless binding was chosen over GATT.

## 6. Security — BLE weakens device trust, the MIC restores most of it

`device-protocol.md` §4 anchors device identity in per-device Mosquitto credentials plus a
topic ACL restricting each device to its own subtree. Broadcast advertising has neither: the
adverts are in the clear and anyone with a $10 dongle can impersonate a shelf node.

That matters beyond the device tier. `iot-ingest` calls `llm-gateway` on the C1 path, so an
unauthenticated device tier is a path into the AI layer — see
[rbac-knowledge.md §4](rbac-knowledge.md) hazard 5.

Mitigation, in the 4 bytes budgeted in §2:

- **Per-device AES-128 key**, provisioned into NVS at flash time, recorded in
  `devices/registry/` (gitignored, like the Mosquitto certs).
- **AES-CCM MIC** over `(device_ordinal, seq, payload)` with `seq` as the nonce. This gives
  authentication *and* replay protection in one field, since `seq` is already monotonic and
  NVS-backed. A replayed advert reuses a nonce and is rejected on the `seq` window.
- Bridge verifies before republishing. Failures are counted and exposed on `/stats` as
  `mic_failures` — a non-zero rate under a clean rig means either a key mismatch or someone in
  the building, and both are worth an alert.
- Optional payload encryption costs nothing extra once CCM is in place; skip it unless a
  reading is itself sensitive. Reading values are not; the fleet topology is, mildly.

The device trust boundary now sits at the **bridge**, which authenticates to Mosquitto with a
single credential on behalf of the fleet. Say this in the paper rather than leaving it looking
like an oversight: BLE trades per-device broker identity for per-device cryptographic
identity, and the second is arguably stronger — a compromised broker credential no longer lets
an attacker publish as a device.

Rotation and revocation stay out of scope, as they already are for the WiFi arm.

## 7. Repository layout

```
devices/
  firmware/
    shelf-node/
      lib/domain/       calibration · tare · median-of-N · v1c codec · ring buffer · backoff
      lib/hal/          Scale · Reader · Clock · BleAdvertiser · GattServer · Nvs   (ports)
      src/              ESP-IDF adapters + main                                     (adapters)
      test/test_domain/ Unity, native — `pio test -e native`, no board attached
      platformio.ini
    cold-chain-node/    BME280 / DS18B20, same shape
  edge/
    ble-bridge/         NEW · Python 3.12 · bleak/BlueZ scanner
      scanning.py       pure: advert → v1c decode → MIC verify → dedupe
      inflate.py        pure: v1c + registry → protocol-v1 JSON
      main.py           thin adapter: BlueZ + paho + FastAPI /health /stats
      tests/
    edge-agent/         UNCHANGED
    mosquitto/
  registry/
    devices.yaml        device_id ↔ ordinal ↔ keys ↔ site/zone ↔ sensors  (+ checksum)
    calibration/<device_id>.yaml
```

Firmware stays hexagonal for the reason `docs/iot/README.md §4` already gives: the calibration
math, the v1c codec, the ring buffer and the backoff are the parts that can be wrong, and they
must be unit-testable on the host with no board attached. `lib/domain/` takes no ESP-IDF
include. The v1c codec in particular gets a **round-trip property test shared with the
bridge** — encode on the host with the firmware's C++ codec, decode with the bridge's Python
codec, assert equality. A silent encoder/decoder disagreement is the single most likely way
this tier produces plausible, wrong numbers.

## 8. device-sim parity

`device-sim` owns every measured run, so it has to model what BLE actually does to the data:

| Effect | Simulator knob |
|---|---|
| Advert capture rate | `IOT_BLE_CAPTURE=0.92` — drop envelopes, leaving `seq` gaps |
| Redundant advertising | `IOT_BLE_ADV_REPEAT=3` — emit duplicates for the dedupe path to absorb |
| Backfill burst | Trigger on demand; replay buffered envelopes oldest-first, preserving `seq` |
| Liveness timeout | Synthesised `status` message after `3 × adv_interval` silence |
| Trace root at Tier 1 | Do not emit `traceparent` when `TRANSPORT=ble_*` |

Calibrate `IOT_BLE_CAPTURE` from a measured rig session before any BLE-arm run, and record it
in the run manifest — the same discipline already applied to the mock-llm lognormal
parameters. An uncalibrated capture rate makes the BLE arm a guess wearing a number.
