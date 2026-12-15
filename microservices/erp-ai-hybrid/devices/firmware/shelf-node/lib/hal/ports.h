#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <string>

/**
 * Hardware ports — the boundary between decisions and devices.
 *
 * Pure virtual, and pure C++: no Arduino, no ESP-IDF, no WiFi. That is what lets the
 * domain be exercised on the host with fakes, and it is the same ports-and-adapters
 * discipline the Java services use (docs/iot/README.md §4). Only `src/` implements
 * these against real silicon.
 */
namespace hal {

/** A load cell behind its amplifier. */
struct Scale {
  virtual ~Scale() = default;
  /** True when a conversion is waiting. */
  virtual bool ready() = 0;
  /** One raw count; false if the amplifier did not answer. */
  virtual bool read(int32_t &raw) = 0;
};

/** An RFID gate. One tag at a time — correct for a gate, wrong for bulk shelf reads. */
struct TagReader {
  virtual ~TagReader() = default;
  /** True when a tag was presented; `uidHex` is its UID as uppercase hex. */
  virtual bool poll(std::string &uidHex) = 0;
};

struct Clock {
  virtual ~Clock() = default;
  /** Wall clock, best-effort (SNTP). Never use for latency arithmetic — README §6. */
  virtual uint64_t epochMillis() = 0;
  /** Monotonic since boot; the only safe basis for intervals and timeouts. */
  virtual uint32_t uptimeMillis() = 0;
  /** False until the clock has been set, so envelopes are not stamped with 1970. */
  virtual bool synchronised() = 0;
};

/** MQTT, viewed as the only thing the domain needs from it. */
struct Transport {
  /** Downlink: `(topic, payload)`. */
  using MessageHandler = std::function<void(const std::string &, const std::string &)>;

  virtual ~Transport() = default;
  virtual bool connected() = 0;
  /** Connect, registering the retained Last Will on `willTopic`. */
  virtual bool connect(const std::string &willTopic, const std::string &willPayload) = 0;
  virtual bool publish(const std::string &topic, const std::string &payload, bool retain) = 0;
  /** Subscribe to a downlink filter, e.g. this device's `cmd/+` subtree. */
  virtual bool subscribe(const std::string &topicFilter) = 0;
  virtual void onMessage(MessageHandler handler) = 0;
  /** Service the client; call often. */
  virtual void loop() = 0;
};

/**
 * Non-volatile settings — identity and calibration.
 *
 * The reason this port exists at all: with those baked in at compile time, a fleet of
 * N nodes needs N firmware images, and re-taring (which hardware.md §4 asks for at the
 * start of every session) means reflashing. In NVS, one image serves the fleet and a
 * downlink command is enough.
 */
struct SettingsStore {
  virtual ~SettingsStore() = default;
  virtual std::string readString(const char *key, const std::string &fallback) = 0;
  virtual void writeString(const char *key, const std::string &value) = 0;
  virtual double readDouble(const char *key, double fallback) = 0;
  virtual void writeDouble(const char *key, double value) = 0;
};

/**
 * Persistence for the monotonic sequence number. `seq` must survive reboot, because
 * it — not `sent_at` — is the ordering and loss-detection key downstream
 * (device-protocol §1).
 */
struct SequenceStore {
  virtual ~SequenceStore() = default;
  virtual uint32_t load() = 0;
  virtual void save(uint32_t seq) = 0;
};

/** Hardware entropy. Trace ids and backoff jitter both depend on this being real. */
struct RandomSource {
  virtual ~RandomSource() = default;
  virtual void fill(uint8_t *buffer, std::size_t length) = 0;
  virtual uint32_t next() = 0;
};

}  // namespace hal
