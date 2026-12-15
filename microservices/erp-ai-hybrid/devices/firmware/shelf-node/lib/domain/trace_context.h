#pragma once

#include <cstdint>
#include <cstdio>
#include <string>

namespace domain {

/**
 * W3C trace context, carried in the envelope BODY rather than in MQTT 5 user
 * properties — see docs/iot/device-protocol.md §3 for why: the common ESP32 MQTT
 * clients are 3.1.1 only and cannot emit user properties, so putting the context in
 * the schema makes it work on every client and keeps the simulator and the rig
 * byte-identical.
 *
 * The device is the ROOT of a Class-C trace, the way api-gateway is for A/A'/B.
 * Entropy must come from the hardware RNG (esp_random(), once WiFi is up) — a
 * predictable trace id collides across a fleet and quietly merges unrelated traces.
 */
struct TraceIds {
  uint8_t traceId[16] = {0};
  uint8_t spanId[8] = {0};
};

/** A trace id of all zeroes is invalid per the W3C spec; so is an all-zero span id. */
inline bool isValid(const TraceIds &ids) {
  bool traceNonZero = false;
  for (unsigned char b : ids.traceId) traceNonZero = traceNonZero || b != 0;
  bool spanNonZero = false;
  for (unsigned char b : ids.spanId) spanNonZero = spanNonZero || b != 0;
  return traceNonZero && spanNonZero;
}

/**
 * `00-<32 hex trace id>-<16 hex span id>-01`
 *
 * The trailing `01` is the sampled flag: the device samples everything, because a
 * telemetry envelope that is not sampled cannot be joined to the ERP write it caused,
 * and that join is the measurement.
 */
inline std::string formatTraceparent(const TraceIds &ids) {
  char buf[64];
  char *p = buf;
  p += std::snprintf(p, 4, "00-");
  for (unsigned char b : ids.traceId) p += std::snprintf(p, 3, "%02x", b);
  p += std::snprintf(p, 2, "-");
  for (unsigned char b : ids.spanId) p += std::snprintf(p, 3, "%02x", b);
  std::snprintf(p, 4, "-01");
  return std::string(buf);
}

}  // namespace domain
