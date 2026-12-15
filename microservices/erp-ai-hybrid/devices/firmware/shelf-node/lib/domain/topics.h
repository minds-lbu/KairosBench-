#pragma once

#include <string>

namespace domain {

/**
 * MQTT topic layout, per docs/iot/device-protocol.md §2:
 *
 *     erp/{site}/{zone}/{device_id}/{stream}
 *     erp/{site}/{zone}/{device_id}/status      (retained, and the LWT topic)
 *     erp/{site}/{zone}/{device_id}/cmd/{name}  (downlink)
 *
 * The subtree per device is what the broker ACL is written against — a compromised
 * shelf node must not be able to publish as another one (device-protocol §4). Build
 * topics here and nowhere else so a stray string concatenation cannot escape it.
 */
struct DeviceAddress {
  std::string site;
  std::string zone;
  std::string deviceId;

  std::string base() const { return "erp/" + site + "/" + zone + "/" + deviceId; }
  std::string stream(const std::string &name) const { return base() + "/" + name; }
  std::string status() const { return base() + "/status"; }
  std::string command(const std::string &name) const { return base() + "/cmd/" + name; }
};

}  // namespace domain
