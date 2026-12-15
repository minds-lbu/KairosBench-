#pragma once

#include <cstdio>
#include <string>
#include <vector>

#include "iso8601.h"
#include "quality.h"

namespace domain {

/**
 * Protocol-v1 envelope builder — the contract in docs/iot/device-protocol.md §1.
 *
 * Hand-rolled rather than ArduinoJson so the codec stays pure C++ and testable on the
 * host. The output is compared against a golden string in the tests, because this is
 * a frozen wire contract: `ai/device-sim` emits the same shape, and nothing
 * downstream of the broker may be able to tell a simulated envelope from a real one.
 */
struct Reading {
  std::string stream;                  // weight | temp_c | rfid_out | ...
  std::string unit;                    // g | C | epc
  Quality quality = Quality::Ok;
  bool numeric = true;
  double value = 0.0;                  // when numeric
  int decimals = 1;
  std::string text;                    // when !numeric, e.g. an EPC
  int samples = 0;                     // 0 omits the field (median-of-N count)
};

struct EnvelopeHeader {
  std::string deviceId;
  std::string fwVersion;
  std::string site;
  std::string zone;
  uint32_t seq = 0;
  uint64_t sentAtMillis = 0;
  std::string traceparent;
};

namespace detail {

inline std::string escapeJson(const std::string &in) {
  std::string out;
  out.reserve(in.size() + 8);
  for (char c : in) {
    switch (c) {
      case '"':  out += "\\\""; break;
      case '\\': out += "\\\\"; break;
      case '\n': out += "\\n";  break;
      case '\r': out += "\\r";  break;
      case '\t': out += "\\t";  break;
      default:
        if (static_cast<unsigned char>(c) < 0x20) {
          char buf[8];
          std::snprintf(buf, sizeof(buf), "\\u%04x", c);
          out += buf;
        } else {
          out += c;
        }
    }
  }
  return out;
}

inline std::string field(const std::string &key, const std::string &value) {
  return "\"" + key + "\":\"" + escapeJson(value) + "\"";
}

inline std::string number(double value, int decimals) {
  char buf[32];
  std::snprintf(buf, sizeof(buf), "%.*f", decimals, value);
  return std::string(buf);
}

}  // namespace detail

inline std::string buildEnvelope(const EnvelopeHeader &header,
                                 const std::vector<Reading> &readings) {
  std::string json;
  json.reserve(256 + readings.size() * 96);

  json += "{\"schema_version\":1,";
  json += detail::field("device_id", header.deviceId) + ",";
  json += detail::field("fw_version", header.fwVersion) + ",";
  json += detail::field("site", header.site) + ",";
  json += detail::field("zone", header.zone) + ",";
  json += "\"seq\":" + std::to_string(header.seq) + ",";
  json += detail::field("sent_at", formatIso8601Millis(header.sentAtMillis)) + ",";
  json += detail::field("traceparent", header.traceparent) + ",";
  json += "\"readings\":[";

  for (std::size_t i = 0; i < readings.size(); i++) {
    const Reading &r = readings[i];
    if (i > 0) json += ",";
    json += "{";
    json += detail::field("stream", r.stream) + ",";
    json += "\"value\":";
    json += r.numeric ? detail::number(r.value, r.decimals)
                      : "\"" + detail::escapeJson(r.text) + "\"";
    json += ",";
    json += detail::field("unit", r.unit) + ",";
    json += detail::field("quality", toString(r.quality));
    if (r.samples > 0) json += ",\"samples\":" + std::to_string(r.samples);
    json += "}";
  }

  json += "]}";
  return json;
}

/**
 * The retained status payload published on connect, and registered as the Last Will
 * so the edge learns about an ungraceful drop (device-protocol §5 item 3).
 */
inline std::string buildStatus(const EnvelopeHeader &header, bool online,
                               const std::string &reason) {
  std::string json = "{\"schema_version\":1,";
  json += detail::field("device_id", header.deviceId) + ",";
  json += detail::field("fw_version", header.fwVersion) + ",";
  json += "\"seq\":" + std::to_string(header.seq) + ",";
  json += detail::field("status", online ? "online" : "offline") + ",";
  json += detail::field("reason", reason);
  json += "}";
  return json;
}

}  // namespace domain
