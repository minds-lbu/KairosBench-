#pragma once

#include <cmath>
#include <cstdlib>
#include <string>
#include <vector>

#include "device_naming.h"
#include "topics.h"

namespace domain {

/**
 * Downlink commands on `erp/{site}/{zone}/{device_id}/cmd/{name}`
 * (docs/iot/device-protocol.md §2).
 *
 * The verb is the last topic segment and the payload carries only arguments, so
 * parsing needs no JSON library and stays pure — which means the security rules below
 * are unit-tested on the host rather than hoped for on a board.
 *
 * Commands exist mainly so a node can be re-tared and re-identified without a reflash.
 * Without them, "one binary for the fleet" is only half true: you would still need
 * physical access and a rebuild every time the amplifier drifted.
 */
enum class CommandType { Unknown, Tare, Calibrate, Identify, Publish };

struct Command {
  CommandType type = CommandType::Unknown;
  bool valid = false;
  std::string error;

  double knownMassGrams = 0.0;   // Calibrate
  std::string deviceId;          // Identify
  std::string site;
  std::string zone;
};

namespace detail {

inline std::vector<std::string> splitWhitespace(const std::string &in) {
  std::vector<std::string> tokens;
  std::string current;
  for (char c : in) {
    if (c == ' ' || c == '\t' || c == '\r' || c == '\n') {
      if (!current.empty()) {
        tokens.push_back(current);
        current.clear();
      }
    } else {
      current += c;
    }
  }
  if (!current.empty()) tokens.push_back(current);
  return tokens;
}

inline bool parsePositiveDouble(const std::string &in, double &out) {
  if (in.empty()) return false;
  char *end = nullptr;
  const double value = std::strtod(in.c_str(), &end);
  if (end == in.c_str() || *end != '\0') return false;   // trailing junk is a typo, not a number
  if (!std::isfinite(value) || value <= 0.0) return false;
  out = value;
  return true;
}

inline Command reject(const std::string &reason) {
  Command cmd;
  cmd.error = reason;
  return cmd;
}

}  // namespace detail

/**
 * Parse a downlink message addressed to {@code self}.
 *
 * **Rejects anything not on this device's own cmd subtree.** The broker ACL is
 * supposed to make that impossible, but a device that would re-tare itself on someone
 * else's command is one broker misconfiguration away from a fleet-wide outage — and
 * the check costs a string compare.
 */
inline Command parseCommand(const std::string &topic, const std::string &payload,
                            const DeviceAddress &self) {
  const std::string prefix = self.base() + "/cmd/";
  if (topic.size() <= prefix.size() || topic.compare(0, prefix.size(), prefix) != 0) {
    return detail::reject("command is not addressed to this device");
  }

  const std::string verb = topic.substr(prefix.size());
  if (verb.empty() || verb.find('/') != std::string::npos) {
    return detail::reject("malformed command topic");
  }

  Command cmd;
  if (verb == "tare") {
    cmd.type = CommandType::Tare;
    cmd.valid = true;
    return cmd;
  }
  if (verb == "publish") {
    cmd.type = CommandType::Publish;
    cmd.valid = true;
    return cmd;
  }
  if (verb == "calibrate") {
    cmd.type = CommandType::Calibrate;
    if (!detail::parsePositiveDouble(payload, cmd.knownMassGrams)) {
      cmd.error = "calibrate needs a positive known mass in grams";
      return cmd;
    }
    cmd.valid = true;
    return cmd;
  }
  if (verb == "identify") {
    cmd.type = CommandType::Identify;
    const std::vector<std::string> tokens = detail::splitWhitespace(payload);
    if (tokens.size() != 3) {
      cmd.error = "identify needs: <device_id> <site> <zone>";
      return cmd;
    }
    for (const std::string &token : tokens) {
      if (!isValidTopicSegment(token)) {
        cmd.error = "identify argument is not a usable topic segment: " + token;
        return cmd;
      }
    }
    cmd.deviceId = tokens[0];
    cmd.site = tokens[1];
    cmd.zone = tokens[2];
    cmd.valid = true;
    return cmd;
  }

  return detail::reject("unknown command: " + verb);
}

}  // namespace domain
