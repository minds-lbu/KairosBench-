#pragma once

#include <string>

#include "device_naming.h"

namespace domain {

/**
 * Provisioning over the serial console.
 *
 * Identity can be set over MQTT (`cmd/identify`), but **secrets cannot**: pushing a
 * WiFi key or a broker password down a plaintext downlink hands it to anyone listening,
 * which is worse than the shared-password problem it would solve. So secrets arrive over
 * the wire that requires physical possession of the board.
 *
 * This is what completes "one image for the whole fleet": with identity, calibration,
 * WiFi credentials and the broker password all in non-volatile storage, nothing that
 * differs between two nodes lives in the binary.
 *
 * Grammar, deliberately tiny so it needs no parser library and stays pure:
 *
 * <pre>
 *   set device_id shelf-a1
 *   set site hq
 *   set zone wh1
 *   set wifi_ssid erp-lab
 *   set wifi_password correct horse battery staple
 *   set mqtt_password s3cret
 *   show
 *   reboot
 * </pre>
 */
enum class ProvisionVerb { Unknown, Set, Show, Reboot };

enum class ProvisionKey { Unknown, DeviceId, Site, Zone, WifiSsid, WifiPassword, MqttPassword };

struct ProvisionCommand {
  ProvisionVerb verb = ProvisionVerb::Unknown;
  ProvisionKey key = ProvisionKey::Unknown;
  std::string value;
  bool valid = false;
  /** True when {@link #value} must never be echoed back to the console or a log. */
  bool secret = false;
  std::string error;
};

namespace detail {

inline std::string trim(const std::string &in) {
  std::size_t first = in.find_first_not_of(" \t\r\n");
  if (first == std::string::npos) return "";
  std::size_t last = in.find_last_not_of(" \t\r\n");
  return in.substr(first, last - first + 1);
}

/** Splits off the first whitespace-delimited word, returning the untouched remainder. */
inline std::string takeWord(std::string &rest) {
  const std::string trimmed = trim(rest);
  const std::size_t space = trimmed.find_first_of(" \t");
  if (space == std::string::npos) {
    rest = "";
    return trimmed;
  }
  rest = trimmed.substr(space + 1);
  return trimmed.substr(0, space);
}

inline ProvisionCommand refuse(const std::string &reason) {
  ProvisionCommand cmd;
  cmd.error = reason;
  return cmd;
}

}  // namespace detail

inline ProvisionCommand parseProvisionLine(const std::string &line) {
  std::string rest = detail::trim(line);
  if (rest.empty()) return ProvisionCommand{};   // blank line: not an error, just nothing

  const std::string verb = detail::takeWord(rest);
  if (verb == "show") {
    ProvisionCommand cmd;
    cmd.verb = ProvisionVerb::Show;
    cmd.valid = true;
    return cmd;
  }
  if (verb == "reboot") {
    ProvisionCommand cmd;
    cmd.verb = ProvisionVerb::Reboot;
    cmd.valid = true;
    return cmd;
  }
  if (verb != "set") return detail::refuse("unknown command: " + verb);

  ProvisionCommand cmd;
  cmd.verb = ProvisionVerb::Set;
  const std::string key = detail::takeWord(rest);
  // Everything after the key is the value, so a WiFi passphrase may contain spaces.
  cmd.value = detail::trim(rest);

  if (key == "device_id")           cmd.key = ProvisionKey::DeviceId;
  else if (key == "site")           cmd.key = ProvisionKey::Site;
  else if (key == "zone")           cmd.key = ProvisionKey::Zone;
  else if (key == "wifi_ssid")      cmd.key = ProvisionKey::WifiSsid;
  else if (key == "wifi_password") { cmd.key = ProvisionKey::WifiPassword; cmd.secret = true; }
  else if (key == "mqtt_password") { cmd.key = ProvisionKey::MqttPassword; cmd.secret = true; }
  else return detail::refuse(key.empty() ? "set needs a key" : "unknown setting: " + key);

  if (cmd.value.empty()) {
    cmd.error = "set " + key + " needs a value";
    return cmd;
  }

  switch (cmd.key) {
    case ProvisionKey::DeviceId:
    case ProvisionKey::Site:
    case ProvisionKey::Zone:
      // These become topic segments, so the same rule applies as for cmd/identify:
      // an id containing / + or # could publish outside this device's own subtree.
      if (!isValidTopicSegment(cmd.value)) {
        cmd.error = "not a usable topic segment: " + cmd.value;
        return cmd;
      }
      break;
    case ProvisionKey::WifiSsid:
      if (cmd.value.size() > 32) {   // 802.11 SSID limit
        cmd.error = "ssid is longer than 32 characters";
        return cmd;
      }
      break;
    case ProvisionKey::WifiPassword:
      if (cmd.value.size() > 63) {   // WPA2 passphrase limit
        cmd.error = "wifi passphrase is longer than 63 characters";
        return cmd;
      }
      break;
    case ProvisionKey::MqttPassword:
      if (cmd.value.size() > 128) {
        cmd.error = "mqtt password is longer than 128 characters";
        return cmd;
      }
      break;
    case ProvisionKey::Unknown:
      break;
  }

  cmd.valid = true;
  return cmd;
}

}  // namespace domain
