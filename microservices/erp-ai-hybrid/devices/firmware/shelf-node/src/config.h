#pragma once

/*
 * Node configuration.
 *
 * Anything secret belongs in `src/secrets.h`, which is gitignored — this file only
 * carries defaults so the tree builds without it. Every value can also be overridden
 * with a -D build flag, which is how a fleet of otherwise identical nodes gets
 * distinct identities from one source tree.
 */

#if defined(__has_include)
#if __has_include("secrets.h")
#include "secrets.h"
#endif
#endif

// ---- identity ------------------------------------------------------------
// DEFAULTS ONLY. The live values come from NVS, so ONE FIRMWARE IMAGE SERVES THE WHOLE
// FLEET: a node is named with `cmd/identify`, not with a rebuild, and a board swap does
// not need a new binary. Precedence is NVS > these defaults > a MAC-derived name.
//
// DEVICE_ID is also the storage BIN code in the ERP: one instrumented shelf is one
// bin (docs/design/erp-domain.md). It must match ERP_DEFAULT_BIN in .env, or the
// counts this node triggers land against a bin nobody is looking at.
//
// Leave DEVICE_ID empty to force every node to name itself from its MAC — which is
// what you want when flashing a batch of blank boards.
#ifndef DEVICE_ID
#define DEVICE_ID "shelf-a1"
#endif
#ifndef SITE
#define SITE "hq"
#endif
#ifndef ZONE
#define ZONE "wh1"
#endif
// Travels in every envelope and becomes a span attribute, so a result is attributable
// to a build. Bump it whenever anything in lib/domain changes.
#ifndef FW_VERSION
#define FW_VERSION "0.3.1"
#endif

// ---- network -------------------------------------------------------------
#ifndef WIFI_SSID
#define WIFI_SSID "erp-lab"
#endif
#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD "change-me"
#endif
#ifndef MQTT_HOST
#define MQTT_HOST "192.168.4.1"   // the Raspberry Pi running Mosquitto
#endif
// 1883 plaintext, 8883 TLS (docs/iot/device-protocol.md §4).
#ifndef MQTT_PORT
#define MQTT_PORT 1883
#endif
// TLS is an EXPERIMENTAL FACTOR, not a free upgrade, so it defaults off:
//   * the handshake adds roughly a second to every reconnect, and reconnect time is
//     itself a reported metric (B5 recovery), so turning it on re-baselines that number;
//   * mbedTLS wants ~30-45 KB of heap on top of the WiFi stack and the 29 KB replay
//     ring, which is comfortable on an S3 and tight on a WROOM-32;
//   * certificate validity is checked against the clock, so SNTP must land BEFORE the
//     first connect or every handshake fails for a reason that looks like a network fault.
#ifndef MQTT_TLS
#define MQTT_TLS 0
#endif
// PEM of the CA that signed the broker certificate; a self-signed lab CA is fine.
// Belongs in src/secrets.h. With MQTT_TLS on and this empty, the node refuses to
// connect rather than silently skipping verification.
#ifndef MQTT_CA_CERT
#define MQTT_CA_CERT ""
#endif
// Per-device broker credentials, with an ACL restricting this node to its own topic
// subtree (docs/iot/device-protocol.md §4). A compromised shelf must not be able to
// publish as another one.
//
// Empty username means "use the resolved device id", which is what keeps one image
// working across a fleet with per-device broker users.
#ifndef MQTT_USER
#define MQTT_USER ""
#endif
// KNOWN GAP: the password is still shared across the fleet and the link is still
// plaintext 1883. Per-device secrets and TLS on 8883 are the next provisioning step —
// see devices/firmware/README.md §3.
#ifndef MQTT_PASSWORD
#define MQTT_PASSWORD "change-me"
#endif

// ---- wiring (docs/iot/hardware.md §3) ------------------------------------
#define PIN_HX711_DT 16
#define PIN_HX711_SCK 4
#define PIN_RFID_SS 5
#define PIN_RFID_RST 27
// MFRC522 SCK/MOSI/MISO use the ESP32 VSPI defaults: 18 / 23 / 19.
// GPIO 6-11 are the SPI flash. 0, 2, 12, 15 are strapping pins. Avoid both.

// ---- calibration ---------------------------------------------------------
// Also DEFAULTS ONLY — NVS wins, and `cmd/tare` / `cmd/calibrate` write NVS. That is
// what makes hardware.md §4 step 6 ("re-tare at the start of every measurement
// session") workable on a fleet instead of fifty reflashes.
//
// Leaving the scale at 0 is not a failure: the node runs and reports quality
// "uncalibrated", which the decision path is required to handle. Better an obviously
// missing weight than a plausible wrong one.
#ifndef CAL_OFFSET_RAW
#define CAL_OFFSET_RAW 0.0
#endif
#ifndef CAL_SCALE_RAW_PER_GRAM
#define CAL_SCALE_RAW_PER_GRAM 0.0
#endif
// Samples averaged by `cmd/tare` and `cmd/calibrate`. hardware.md §4 asks for 60 s
// (~600 samples at 10 SPS); this is lower because a remote tare blocks publishing
// while it runs, and a node silent for a minute mid-run looks like a failed node.
#ifndef TARE_SAMPLES
#define TARE_SAMPLES 300
#endif

// ---- sampling and publishing ---------------------------------------------
// Median-of-N before publish; N is reported as `samples` in the envelope.
#ifndef SAMPLE_WINDOW
#define SAMPLE_WINDOW 9
#endif
#ifndef SAMPLE_PERIOD_MS
#define SAMPLE_PERIOD_MS 100      // HX711 runs at 10 SPS by default
#endif
// Publish on change or on interval, whichever comes first (device-protocol §5 item 5).
// PUBLISH_INTERVAL_MS is what IOT_RATE scales in the ambient-load experiments.
#ifndef PUBLISH_DEADBAND_G
#define PUBLISH_DEADBAND_G 15.0
#endif
#ifndef PUBLISH_INTERVAL_MS
#define PUBLISH_INTERVAL_MS 30000
#endif

// ---- store and forward ---------------------------------------------------
// At least 500 required by device-protocol §5 item 1.
#ifndef BUFFER_CAPACITY
#define BUFFER_CAPACITY 512
#endif
#ifndef BACKOFF_BASE_MS
#define BACKOFF_BASE_MS 1000
#endif
#ifndef BACKOFF_MAX_MS
#define BACKOFF_MAX_MS 30000
#endif
// Window over which the fleet's FIRST broker connect is spread. Backoff only jitters
// RETRIES, so without this a rack powered up together still connects in one burst.
#ifndef CONNECT_SPREAD_MS
#define CONNECT_SPREAD_MS 5000
#endif
// Envelopes to replay per loop after a reconnect. Replaying the whole ring in one
// burst is the point (it is how the rig generates an authentic reconnect storm), but
// it must not starve the MQTT keepalive.
#ifndef REPLAY_BATCH
#define REPLAY_BATCH 20
#endif

// ---- clock ---------------------------------------------------------------
#ifndef NTP_SERVER
#define NTP_SERVER "pool.ntp.org"
#endif
