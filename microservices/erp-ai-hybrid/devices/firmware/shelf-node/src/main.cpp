/*
 * shelf-node — ESP32 smart-shelf firmware, protocol v1 over WiFi/MQTT.
 *
 * Composition root and nothing else. Every decision this file appears to make is
 * actually made in lib/domain and tested on the host; what lives here is wiring,
 * which is why it is the one part with no unit tests.
 *
 * ONE IMAGE FOR THE FLEET. Identity and calibration live in NVS, not in the binary, so
 * fifty nodes are fifty `cmd/identify` messages rather than fifty builds — and a
 * re-tare is a downlink command rather than a trip to the shelf with a laptop.
 *
 * Loop shape:
 *   sample -> median-of-N -> calibrate -> publish policy -> envelope -> MQTT
 *                                                        \-> ring buffer when offline
 *   downlink cmd/+ -> parsed in the callback, EXECUTED IN THE LOOP
 */

#include <Arduino.h>
#include <WiFi.h>

#include "backoff.h"
#include "calibration.h"
#include "commands.h"
#include "config.h"
#include "device_naming.h"
#include "envelope.h"
#include "esp_platform.h"
#include "hx711_scale.h"
#include "median_filter.h"
#include "mfrc522_reader.h"
#include "mqtt_transport.h"
#include "node_settings.h"
#include "nvs_settings.h"
#include "provisioning.h"
#include "publish_policy.h"
#include "running_stats.h"
#include "sample_buffer.h"
#include "sequence_counter.h"
#include "startup_phase.h"
#include "topics.h"
#include "trace_context.h"

using namespace domain;

// ---------------------------------------------------------------- adapters

static Hx711Scale scale(PIN_HX711_DT, PIN_HX711_SCK);
static Mfrc522Reader gate(PIN_RFID_SS, PIN_RFID_RST);
static SystemClock clockSource;
static EspRandom entropy;
static NvsSequenceStore sequenceStore;
static NvsSettingsStore settingsStore;
static MqttTransport transport(MQTT_HOST, MQTT_PORT);   // identity set after NVS is read

// ------------------------------------------------------------------ domain

static NodeSettings settings;                 // resolved at boot: NVS > defaults > MAC
static DeviceAddress address;
// Secrets are kept out of NodeSettings so the domain type stays free of credentials.
static std::string wifiSsid, wifiPassword, mqttPassword;
static MedianFilter<SAMPLE_WINDOW> filter;
static PublishPolicy publishPolicy(PUBLISH_DEADBAND_G, PUBLISH_INTERVAL_MS);
static SampleBuffer<BUFFER_CAPACITY> pending;
static SequenceCounter sequence(32);
static Backoff backoff(BACKOFF_BASE_MS, BACKOFF_MAX_MS);

static uint32_t nextSampleAt = 0;
static uint32_t nextConnectAttemptAt = 0;

// Downlink commands are parsed in the MQTT callback and run here, in the loop. Doing
// the work in the callback would stall the client for the length of a tare average —
// the same mistake the edge tier made by POSTing inside its own callback.
static Command pendingCommand;
static bool hasPendingCommand = false;

// ----------------------------------------------------------------- helpers

static TraceIds mintTrace() {
  TraceIds ids;
  do {
    entropy.fill(ids.traceId, sizeof(ids.traceId));
    entropy.fill(ids.spanId, sizeof(ids.spanId));
  } while (!isValid(ids));   // all-zero ids are invalid per the W3C spec
  return ids;
}

static EnvelopeHeader headerFor(uint32_t seq, uint64_t sentAt, const TraceIds &trace) {
  EnvelopeHeader h;
  h.deviceId = settings.deviceId;
  h.fwVersion = FW_VERSION;
  h.site = settings.site;
  h.zone = settings.zone;
  h.seq = seq;
  h.sentAtMillis = sentAt;
  h.traceparent = formatTraceparent(trace);
  return h;
}

static Reading weightReading(double grams, uint16_t samples, Quality quality) {
  Reading r;
  r.stream = "weight";
  r.unit = "g";
  r.value = grams;
  r.decimals = 1;
  r.quality = quality;
  r.samples = samples;
  return r;
}

static void publishStatus(const std::string &reason) {
  const EnvelopeHeader header =
      headerFor(sequence.current(), clockSource.epochMillis(), TraceIds{});
  transport.publish(address.status(), buildStatus(header, true, reason), /*retain=*/true);
}

/** Persist the sequence high-water mark only when the reserved block runs out. */
static void persistSequenceIfNeeded() {
  if (!sequence.needsPersist()) return;
  const uint32_t mark = sequence.highWaterToPersist();
  sequenceStore.save(mark);
  sequence.markPersisted(mark);
}

static bool publishSample(const BufferedSample &sample) {
  const EnvelopeHeader header = headerFor(sample.seq, sample.sentAtMillis, sample.trace);
  const std::string payload =
      buildEnvelope(header, {weightReading(sample.grams, sample.samples, sample.quality)});
  return transport.publish(address.stream("weight"), payload, /*retain=*/false);
}

/**
 * Drain the store-and-forward ring, oldest first, preserving seq.
 *
 * Capped per loop so replay cannot starve the MQTT keepalive and drop the link that is
 * being used to drain. The burst this produces is not incidental — it is how the rig
 * generates an authentic reconnect storm for the backpressure experiments
 * (device-protocol §5), and device-sim must reproduce its shape.
 */
static void replayPending() {
  for (int i = 0; i < REPLAY_BATCH && !pending.empty(); i++) {
    BufferedSample sample;
    pending.peek(sample);
    if (!publishSample(sample)) return;   // link died again; keep it buffered
    pending.pop(sample);
  }
}

// ------------------------------------------------------------ provisioning

static void loadSettings() {
  // WiFi.macAddress() reads through the WiFi driver, so the mode must be set first or
  // a blank board names itself "shelf-000000" — and a whole batch would collide.
  WiFi.mode(WIFI_STA);
  uint8_t mac[6] = {0};
  WiFi.macAddress(mac);

  NodeSettings stored;
  stored.deviceId = settingsStore.readString(NvsSettingsStore::KEY_DEVICE_ID, "");
  stored.site = settingsStore.readString(NvsSettingsStore::KEY_SITE, "");
  stored.zone = settingsStore.readString(NvsSettingsStore::KEY_ZONE, "");
  stored.calibration.offsetRaw = settingsStore.readDouble(NvsSettingsStore::KEY_CAL_OFFSET, 0.0);
  stored.calibration.scaleRawPerGram =
      settingsStore.readDouble(NvsSettingsStore::KEY_CAL_SCALE, 0.0);

  NodeSettings defaults;
  defaults.deviceId = DEVICE_ID;
  defaults.site = SITE;
  defaults.zone = ZONE;
  defaults.calibration = Calibration{CAL_OFFSET_RAW, CAL_SCALE_RAW_PER_GRAM};

  settings = resolveSettings(stored, defaults, mac);
  address = settings.address();

  // Credentials: NVS first, compiled default as a fallback so a fresh board still joins.
  wifiSsid = settingsStore.readString(NvsSettingsStore::KEY_WIFI_SSID, WIFI_SSID);
  wifiPassword = settingsStore.readString(NvsSettingsStore::KEY_WIFI_PASSWORD, WIFI_PASSWORD);
  mqttPassword = settingsStore.readString(NvsSettingsStore::KEY_MQTT_PASSWORD, MQTT_PASSWORD);
}

static void persistCalibration() {
  settingsStore.writeDouble(NvsSettingsStore::KEY_CAL_OFFSET, settings.calibration.offsetRaw);
  settingsStore.writeDouble(NvsSettingsStore::KEY_CAL_SCALE, settings.calibration.scaleRawPerGram);
}

/**
 * Average raw counts, keeping the broker link alive while it runs.
 *
 * Returns false on timeout rather than looping forever on a dead amplifier — a node
 * wedged inside a tare is indistinguishable from a crashed one.
 */
static bool sampleRawMean(uint32_t wanted, double &mean, double &sd) {
  RunningStats stats;
  const uint32_t deadline = clockSource.uptimeMillis() + wanted * SAMPLE_PERIOD_MS * 3 + 5000;
  while (stats.count() < wanted) {
    if (static_cast<int32_t>(clockSource.uptimeMillis() - deadline) >= 0) return false;
    int32_t raw = 0;
    if (scale.read(raw)) {
      stats.add(static_cast<double>(raw));
    } else {
      delay(5);
    }
    transport.loop();
  }
  mean = stats.mean();
  sd = stats.standardDeviation();
  return true;
}

static void runTare() {
  Serial.printf("tare: averaging %d samples\n", TARE_SAMPLES);
  double mean = 0, sd = 0;
  if (!sampleRawMean(TARE_SAMPLES, mean, sd)) {
    publishStatus("tare failed: HX711 not responding");
    return;
  }
  const CalibrationUpdate update = applyTare(settings.calibration, mean);
  if (!update.ok) {
    publishStatus("tare rejected: " + update.error);
    return;
  }
  settings.calibration = update.calibration;
  persistCalibration();
  filter.clear();   // the window holds pre-tare counts; keeping them would smear the step

  char detail[96];
  std::snprintf(detail, sizeof(detail), "tared: offset=%.1f raw_sd=%.1f n=%d", mean, sd,
                TARE_SAMPLES);
  Serial.println(detail);
  // A large raw SD is mechanical, not electrical: a loose mount, not a bad tare.
  publishStatus(detail);
}

static void runCalibrate(double knownGrams) {
  Serial.printf("calibrate: %.1f g over %d samples\n", knownGrams, TARE_SAMPLES);
  double mean = 0, sd = 0;
  if (!sampleRawMean(TARE_SAMPLES, mean, sd)) {
    publishStatus("calibrate failed: HX711 not responding");
    return;
  }
  const CalibrationUpdate update = applyKnownMass(settings.calibration, mean, knownGrams);
  if (!update.ok) {
    publishStatus("calibrate rejected: " + update.error);
    return;
  }
  settings.calibration = update.calibration;
  persistCalibration();
  filter.clear();

  char detail[96];
  std::snprintf(detail, sizeof(detail), "calibrated: scale=%.4f raw/g",
                settings.calibration.scaleRawPerGram);
  Serial.println(detail);
  publishStatus(detail);
}

/**
 * Renaming changes every topic this node uses, including the retained status and the
 * Last Will already registered with the broker. Reboot rather than re-plumb: a live
 * rename would strand a retained `online` status on the old topic that nothing will
 * ever clear.
 */
static void runIdentify(const Command &cmd) {
  publishStatus("reprovisioning as " + cmd.site + "/" + cmd.zone + "/" + cmd.deviceId);
  settingsStore.writeString(NvsSettingsStore::KEY_DEVICE_ID, cmd.deviceId);
  settingsStore.writeString(NvsSettingsStore::KEY_SITE, cmd.site);
  settingsStore.writeString(NvsSettingsStore::KEY_ZONE, cmd.zone);
  Serial.println("identity written to NVS; restarting");
  delay(250);
  ESP.restart();
}

static void executePendingCommand() {
  const Command cmd = pendingCommand;
  hasPendingCommand = false;

  switch (cmd.type) {
    case CommandType::Tare:      runTare(); break;
    case CommandType::Calibrate: runCalibrate(cmd.knownMassGrams); break;
    case CommandType::Identify:  runIdentify(cmd); break;
    case CommandType::Publish:
      publishPolicy = PublishPolicy(PUBLISH_DEADBAND_G, PUBLISH_INTERVAL_MS);  // force next
      publishStatus("publish forced");
      break;
    case CommandType::Unknown:
      break;
  }
}

static void onDownlink(const std::string &topic, const std::string &payload) {
  const Command cmd = parseCommand(topic, payload, address);
  if (!cmd.valid) {
    Serial.printf("command refused (%s): %s\n", topic.c_str(), cmd.error.c_str());
    return;   // never acknowledge a command aimed at another device
  }
  if (hasPendingCommand) {
    Serial.println("command dropped: one is already queued");
    return;
  }
  pendingCommand = cmd;
  hasPendingCommand = true;
}

// ------------------------------------------------------------------ startup

// ------------------------------------------------- serial provisioning console

static std::string serialLine;

/**
 * Secrets arrive here and only here. An MQTT downlink is a plaintext broadcast to
 * anyone with the topic; the serial port needs physical possession of the board.
 * Values flagged secret are acknowledged but never echoed, because a serial log is a
 * file like any other.
 */
static void handleProvisionLine(const std::string &line) {
  const ProvisionCommand cmd = parseProvisionLine(line);

  if (cmd.verb == ProvisionVerb::Show) {
    Serial.printf("device_id=%s site=%s zone=%s\n", settings.deviceId.c_str(),
                  settings.site.c_str(), settings.zone.c_str());
    Serial.printf("wifi_ssid=%s  wifi_password=%s  mqtt_password=%s\n", wifiSsid.c_str(),
                  wifiPassword.empty() ? "(unset)" : "(set)",
                  mqttPassword.empty() ? "(unset)" : "(set)");
    Serial.printf("calibration offset=%.1f scale=%.4f (%s)\n", settings.calibration.offsetRaw,
                  settings.calibration.scaleRawPerGram,
                  settings.calibration.calibrated() ? "calibrated" : "UNCALIBRATED");
    Serial.printf("tls=%s port=%d\n", transport.usesTls() ? "on" : "off", MQTT_PORT);
    return;
  }
  if (cmd.verb == ProvisionVerb::Reboot) {
    Serial.println("restarting");
    delay(200);
    ESP.restart();
  }
  if (!cmd.valid) {
    if (!cmd.error.empty()) Serial.printf("? %s\n", cmd.error.c_str());
    return;
  }

  switch (cmd.key) {
    case ProvisionKey::DeviceId:
      settingsStore.writeString(NvsSettingsStore::KEY_DEVICE_ID, cmd.value); break;
    case ProvisionKey::Site:
      settingsStore.writeString(NvsSettingsStore::KEY_SITE, cmd.value); break;
    case ProvisionKey::Zone:
      settingsStore.writeString(NvsSettingsStore::KEY_ZONE, cmd.value); break;
    case ProvisionKey::WifiSsid:
      settingsStore.writeString(NvsSettingsStore::KEY_WIFI_SSID, cmd.value); break;
    case ProvisionKey::WifiPassword:
      settingsStore.writeString(NvsSettingsStore::KEY_WIFI_PASSWORD, cmd.value); break;
    case ProvisionKey::MqttPassword:
      settingsStore.writeString(NvsSettingsStore::KEY_MQTT_PASSWORD, cmd.value); break;
    case ProvisionKey::Unknown:
      return;
  }
  // Never print cmd.value for a secret.
  Serial.printf("stored (%s). 'reboot' to apply.\n", cmd.secret ? "hidden" : cmd.value.c_str());
}

static void pollSerialConsole() {
  while (Serial.available()) {
    const char c = static_cast<char>(Serial.read());
    if (c == '\n' || c == '\r') {
      if (!serialLine.empty()) {
        handleProvisionLine(serialLine);
        serialLine.clear();
      }
    } else if (serialLine.size() < 200) {
      serialLine += c;
    }
  }
}

// ------------------------------------------------------------------ startup

static void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(wifiSsid.c_str(), wifiPassword.c_str());
  Serial.print("wifi");
  for (int i = 0; i < 60 && WiFi.status() != WL_CONNECTED; i++) {
    delay(500);
    Serial.print('.');
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("wifi ok, ip ");
    Serial.println(WiFi.localIP());
  } else {
    Serial.println("wifi failed — sampling continues, envelopes buffer");
  }
}

static void syncClock() {
  configTime(0, 0, NTP_SERVER);   // UTC; sent_at is always Z
  for (int i = 0; i < 20 && !clockSource.synchronised(); i++) delay(250);
  Serial.println(clockSource.synchronised() ? "clock synced (SNTP)"
                                            : "clock NOT synced — sent_at will be wrong");
}

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println();

  scale.begin();
  gate.begin();
  sequenceStore.begin();
  settingsStore.begin();

  loadSettings();
  Serial.printf("shelf-node %s fw %s  site=%s zone=%s\n", settings.deviceId.c_str(), FW_VERSION,
                settings.site.c_str(), settings.zone.c_str());

  sequence.restore(sequenceStore.load());
  Serial.printf("seq resumes at %u\n", sequence.current());

  if (!settings.calibration.calibrated()) {
    Serial.println("! no calibration — readings publish as quality=uncalibrated.");
    Serial.printf("  Tare and calibrate over the air:\n");
    Serial.printf("    mosquitto_pub -t %s -m ''\n", address.command("tare").c_str());
    Serial.printf("    mosquitto_pub -t %s -m '500'\n", address.command("calibrate").c_str());
  }

  connectWifi();
  syncClock();   // esp_random() is only a true RNG once RF is up, so trace ids wait for this

  // Client id and broker user follow the RESOLVED identity, not the compiled default —
  // otherwise every node from one image presents the same client id and they kick each
  // other off the broker in a loop.
  const std::string mqttUser = std::string(MQTT_USER).empty() ? settings.deviceId : MQTT_USER;
  transport.setIdentity(settings.deviceId, mqttUser, mqttPassword);
  transport.begin(MQTT_TLS != 0, MQTT_CA_CERT);
  transport.onMessage(onDownlink);

  // Stagger this node within the fleet. Deterministic from the device id, so the node
  // holds the same slot on every boot and a repeated run reproduces the same arrival
  // pattern — see domain/startup_phase.h for why that beats per-boot randomness here.
  nextConnectAttemptAt = phaseOffsetMs(settings.deviceId, CONNECT_SPREAD_MS, phase::CONNECT);
  publishPolicy = PublishPolicy(PUBLISH_DEADBAND_G, PUBLISH_INTERVAL_MS,
                                phaseOffsetMs(settings.deviceId, PUBLISH_INTERVAL_MS,
                                              phase::HEARTBEAT));
  Serial.printf("phase: connect +%u ms, heartbeat +%u ms\n", nextConnectAttemptAt,
                publishPolicy.phaseMs());
  Serial.println("serial console ready: 'show', 'set <key> <value>', 'reboot'");
}

void loop() {
  transport.loop();
  pollSerialConsole();

  const uint32_t now = clockSource.uptimeMillis();

  // ---- WiFi first: without it there is nothing for MQTT to reconnect over. A node
  // that only joined in setup() stays dark forever after a router reboot.
  if (WiFi.status() != WL_CONNECTED) {
    static uint32_t nextWifiRetryAt = 0;
    if (static_cast<int32_t>(now - nextWifiRetryAt) >= 0) {
      Serial.println("wifi lost; reconnecting");
      WiFi.disconnect();
      WiFi.begin(wifiSsid.c_str(), wifiPassword.c_str());
      nextWifiRetryAt = now + 5000;
    }
  } else if (!transport.connected()) {
    // ---- reconnect, with jittered backoff so a fleet does not stampede
    if (static_cast<int32_t>(now - nextConnectAttemptAt) >= 0) {
      // A TLS handshake validates the broker certificate against the clock, so it
      // cannot succeed before SNTP lands — and it fails with an error indistinguishable
      // from a network fault, which is a genuinely hard afternoon if you do not expect it.
      if (transport.usesTls() && !clockSource.synchronised()) {
        configTime(0, 0, NTP_SERVER);
        nextConnectAttemptAt = now + 2000;
        Serial.println("waiting for SNTP before the TLS handshake");
      } else {
        const EnvelopeHeader header =
            headerFor(sequence.current(), clockSource.epochMillis(), TraceIds{});
        const std::string will = buildStatus(header, false, "lwt");
        if (transport.connect(address.status(), will)) {
          Serial.printf("mqtt connected (%s)\n", transport.usesTls() ? "tls" : "plaintext");
          backoff.reset();
          transport.subscribe(address.command("+"));   // this device's cmd subtree only
          publishStatus("connected");
        } else {
          const uint32_t wait = backoff.nextDelayMs(entropy.next());
          nextConnectAttemptAt = now + wait;
          Serial.printf("mqtt connect failed (err %d), retry in %u ms\n",
                        transport.lastError(), wait);
        }
      }
    }
  } else if (hasPendingCommand) {
    executePendingCommand();
    return;   // a tare consumed the sampling window; resume next tick
  } else if (!pending.empty()) {
    replayPending();
  }

  // ---- sample
  if (static_cast<int32_t>(now - nextSampleAt) < 0) return;
  nextSampleAt = now + SAMPLE_PERIOD_MS;

  int32_t raw = 0;
  if (!scale.read(raw)) return;   // amplifier not ready; try again next tick
  filter.push(raw);
  if (!filter.full()) return;

  const double grams = settings.calibration.grams(filter.median());
  if (!publishPolicy.shouldPublish(grams, now)) return;

  BufferedSample sample;
  sample.seq = sequence.next();
  sample.sentAtMillis = clockSource.epochMillis();
  sample.grams = grams;
  sample.samples = SAMPLE_WINDOW;
  sample.quality =
      settings.calibration.qualityOr(clockSource.synchronised() ? Quality::Ok : Quality::Stale);
  sample.trace = mintTrace();
  persistSequenceIfNeeded();

  publishPolicy.recordPublished(grams, now);

  // Offline, or the publish failed: buffer it. The observation is not thrown away just
  // because the network is down — that is the entire point of store-and-forward.
  if (!transport.connected() || !publishSample(sample)) {
    pending.push(sample);
  }
}
