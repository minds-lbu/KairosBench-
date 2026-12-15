# Firmware — Tier 0

Two artifacts, for two different jobs.

| | What | When |
|---|---|---|
| `tools/shelf_node_calibration/` | A single Arduino `.ino` sketch: tare, two-point calibration, verification, unit-mass measurement, and the registry YAML block | Bench bring-up, once per node |
| `shelf-node/` | The node firmware: PlatformIO, hexagonal, protocol v1 over WiFi/MQTT | Every measured run |

**Status: compiles clean and its logic tests pass; never flashed.** 83 host-side tests
green, zero warnings under `-Wall -Wextra`, and the firmware links for both boards:

| Target | RAM | Flash |
|---|---|---|
| `esp32-s3-devkitc-1` (the board in the equipment schedule) | 23.1 % (75.6 KB / 320 KB) | 27.2 % (909 KB / 3.2 MB) |
| `esp32dev` (WROOM-32 — kept as a fallback target) | 23.1 % (75.9 KB / 320 KB) | **72.4 %** (949 KB / 1.25 MB) |

The RAM figure is the static allocation, dominated by the 512-entry replay ring (~29 KB);
it leaves comfortable headroom for the TLS handshake on either board. Flash is the real
difference: the WROOM-32 is at 72 % of a 1.25 MB app partition, which is why OTA — two
app slots — would not fit there even if it were in scope.

Nothing has run on hardware, and no board is held — the WROOM-32 column is a fallback
target kept because the firmware still links for it, not a board on the bench. §4 is the
remaining checklist.

## 1. Calibration sketch

Open `tools/shelf_node_calibration/shelf_node_calibration.ino` in the Arduino IDE,
select an ESP32 board, flash, open the serial monitor at 115200.

No libraries to install — the HX711 driver is inline. Wiring is `docs/iot/hardware.md`
§3: `DT`→GPIO 16, `SCK`→GPIO 4.

```
t            tare (empty platform)      -> offset_raw
c 500        calibrate with 500 g       -> scale_raw_per_gram
v 200        verify with a second mass  -> error %   (remount if > 1 %)
u 10         weigh 10 items separately  -> unit mass mean + SD
y            print the YAML block
```

Paste the output into `devices/registry/calibration/<device_id>.yaml`, then copy
`offset_raw` and `scale_raw_per_gram` into `shelf-node/src/config.h`.

**Wait 30 minutes after power-on before taring.** The amplifier drifts until it is
thermally settled, and a cold tare is wrong by more than the divergences this rig
exists to detect. The sketch says so on boot; it is the step people skip.

The unit-mass **SD** is not bookkeeping. It is the floor on how small a divergence the
shelf can physically resolve, so it bounds every C0/C1 accuracy claim the study makes
— it belongs in the threats to validity.

## 2. Node firmware

```
shelf-node/
  platformio.ini
  lib/domain/     pure C++17, no Arduino headers — the part that can be silently wrong
  lib/hal/        port interfaces (Scale, TagReader, Clock, Transport, ...)
  src/            ESP32 adapters + composition root
  test/test_domain/   Unity tests, run on the host
```

```bash
pio test -e native      # domain tests, no board attached
pio run -e esp32dev     # build for the board
pio run -e esp32dev -t upload -t monitor
```

### One image for the whole fleet

Identity and calibration live in **NVS**, not in the binary. `src/config.h` carries
defaults only, and precedence is **NVS → compiled default → MAC-derived name**. So a
batch of blank boards can be flashed from one build, and each names itself
`shelf-<last 3 MAC octets>` until it is told otherwise.

That matters more than convenience. With compile-time constants, fifty nodes are fifty
builds, a swapped board needs a rebuild, and — because `hardware.md` §4 asks you to
re-tare at the start of **every** measurement session — each session would begin with
fifty reflashes.

Provisioning and maintenance are downlink commands on this node's own subtree
(`device-protocol.md` §2). The verb is the last topic segment; the payload is arguments:

```bash
B=erp/hq/wh1/shelf-a1/cmd
mosquitto_pub -t $B/tare      -m ''                  # re-zero, persists to NVS
mosquitto_pub -t $B/calibrate -m '500'               # known mass in grams
mosquitto_pub -t $B/identify  -m 'shelf-a2 hq wh1'   # rename, then reboots
mosquitto_pub -t $B/publish   -m ''                  # force the next publish
```

Each acknowledges on the retained `.../status` topic, including the raw SD of a tare —
a large SD there is mechanical (a loose mount), not electrical.

**Secrets do not travel that way.** A WiFi key or broker password pushed down a
plaintext downlink is handed to anyone listening, which is worse than the shared-password
problem it would solve. They arrive over the serial console instead, which requires
physical possession of the board:

```
set device_id shelf-a1
set wifi_ssid erp-lab
set wifi_password correct horse battery staple
set mqtt_password s3cret
show          # never prints a secret back — a serial log is a file like any other
reboot
```

With identity, calibration, WiFi credentials and the broker password all in NVS, nothing
that differs between two nodes lives in the binary.

### Staggering

Nodes powered from one rack boot together, share an identical publish interval, and would
otherwise heartbeat together forever. The reconnect path already jitters — the protocol
doc warns about measuring "a thundering herd you accidentally built" — but the same
argument applies to steady state and had been missed. Both the first broker connect and
the heartbeat are now offset per device.

The offset is **deterministic**, derived from the device id rather than from randomness,
so a node holds the same slot on every boot and a repeated run reproduces the same
arrival pattern. Per-boot randomness would model real-world independence slightly better
and make every run a different experiment; for a testbed, reproducibility wins.

The hash is FNV-1a spelled out, not `std::hash`, and pinned by a golden test — the domain
is compiled by the host toolchain for the tests and by the Xtensa/RISC-V toolchain for the
board, and an implementation-defined hash could differ between them, so the test would
pass while the device chose different offsets.

Two rules the tests pin, both about not trusting the environment:

- **A command on another device's topic is refused**, even though the broker ACL is
  supposed to make that impossible. A node that would re-tare itself on someone else's
  command is one broker misconfiguration away from a fleet-wide mis-tare.
- **A device id that could escape its own subtree is refused** — anything containing
  `/`, `+`, `#` or whitespace — so a mis-provisioned node cannot publish as another.

`DEVICE_ID` doubles as the storage **bin** code in the ERP — one instrumented shelf is
one bin. It has to match `ERP_DEFAULT_BIN` in `.env`, or the counts this node triggers
land against a bin nobody is looking at.

### Why the layout

Calibration arithmetic, the envelope codec, replay ordering and backoff jitter are the
parts that fail *plausibly* rather than loudly — they produce believable wrong numbers.
Keeping them free of Arduino headers means they are tested on the host, in CI, with no
board attached, which is the same ports-and-adapters discipline the Java services use
(`docs/iot/README.md` §4). Only `src/` touches silicon, and it holds no decisions.

### Two choices worth knowing about

**MQTT client is `256dpi/arduino-mqtt`, not the more common `knolleary/PubSubClient`.**
PubSubClient publishes at QoS 0 only, and `device-protocol.md` §2 requires QoS 1
throughout. That is methodology, not robustness: at-least-once produces the duplicates
that `edge-agent` dedupes on `(device_id, seq)`, so a QoS-0 device would leave that
path permanently untested. PubSubClient also defaults to a 256-byte buffer against a
~400-byte envelope, and truncated publishes fail silently.

**`seq` is persisted as a reserved block, not per message.** Writing NVS on every
publish would wear the flash out inside a long run. The counter resumes at a high-water
mark reserved 32 ahead, so an unclean reboot skips numbers rather than reusing them.
The visible gap in `seq` after a restart is deliberate — a reused number would look
downstream like a duplicate instead of a reboot.

## 3. What is not here

**TLS is implemented but defaults off**, and that is deliberate rather than laziness.
`MQTT_TLS=1` with a CA certificate in `MQTT_CA_CERT` connects to 8883 and verifies the
broker as `device-protocol.md` §4 requires. It is off by default because it is an
**experimental factor, not a free upgrade**: the handshake adds roughly a second to every
reconnect, and reconnect time is itself a reported metric (B5 recovery), so switching it
on re-baselines that number. It also wants ~30–45 KB of heap on top of the WiFi stack and
the 29 KB replay ring — comfortable on an S3, tight on a WROOM-32.

Two traps worth knowing: with TLS on and no CA configured the node **refuses to connect**
rather than falling back to `setInsecure()`, because an unverified TLS session costs the
same handshake, still lets anything answering on 8883 impersonate the broker, and unlike
plaintext it *looks* secure in the write-up. And certificate validity is checked against
the clock, so the node waits for SNTP before its first handshake — attempted earlier it
fails with an error indistinguishable from a network fault.

**Still open:** no mutual TLS (the node verifies the broker, the broker authenticates the
node by per-device username and password, not a client certificate); and NVS is not
encrypted unless flash encryption is enabled at the bootloader, so a stolen board yields
its credentials to anyone with a flash reader. Both are worth a sentence in the threats to
validity rather than a silent omission.

No BLE. That is Phase 9 (`docs/design/ble-transport.md`) and needs an ESP32-C3/S3 —
the WROOM-32 in the current BOM is Bluetooth 4.2 with no extended advertising — plus
the `ble-bridge` process on the Pi, which does not exist yet.

No cold-chain node. The BME280/DS18B20 wiring is specified in `hardware.md` §3 but the
firmware here is the shelf node only.

## 4. Before trusting it

Steps 1 and 2 are done; the rest need hardware.

1. ~~`pio test -e native`~~ — 83 tests, green.
2. ~~`pio run`~~ — links clean for both boards.
3. Flash with no sensors attached; confirm it boots, joins WiFi, syncs SNTP, connects
   to Mosquitto and publishes a retained `status`.
4. `mosquitto_sub -t 'erp/#' -v` on the Pi and compare a real envelope byte-for-byte
   against one from `ai/device-sim`. Nothing downstream may be able to tell them apart
   — that is the governing decision in `docs/iot/README.md` §1.
5. Pull the WiFi mid-run and confirm the ring buffer fills, then replays oldest-first
   on reconnect with `seq` intact.
