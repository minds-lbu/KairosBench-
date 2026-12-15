#pragma once

#include <cstdint>
#include <cstdio>
#include <string>

namespace domain {

/**
 * Fleet-safe defaults derived from the factory MAC.
 *
 * The point is **one binary for the whole fleet**. Baking DEVICE_ID in at compile time
 * means N nodes need N builds, a swapped board needs a rebuild, and per-device
 * calibration constants make every binary unique — which is unworkable past a handful
 * of nodes and contradicts the registry design in docs/iot/README.md §3, where
 * devices.yaml already owns device_id → calibration, site/zone.
 *
 * So an unprovisioned node names itself from its MAC and says so; provisioning later
 * overwrites that in NVS.
 */

/** Only the last three octets: ESP32 MACs share an OUI, so the prefix says nothing. */
inline std::string deviceIdFromMac(const uint8_t mac[6], const std::string &prefix = "shelf") {
  char suffix[8];
  std::snprintf(suffix, sizeof(suffix), "%02x%02x%02x", mac[3], mac[4], mac[5]);
  return prefix + "-" + suffix;
}

/**
 * A topic segment that cannot break out of this device's subtree.
 *
 * Defence in depth. The broker ACL is meant to confine a node to its own subtree
 * (device-protocol §4), but a device id containing `/`, `+` or `#` would let a
 * mis-provisioned node publish outside it — so the device refuses the id rather than
 * trusting the broker to catch it.
 */
inline bool isValidTopicSegment(const std::string &segment) {
  if (segment.empty() || segment.size() > 32) return false;
  for (char c : segment) {
    if (c == '/' || c == '+' || c == '#') return false;
    if (static_cast<unsigned char>(c) <= 0x20 || static_cast<unsigned char>(c) >= 0x7f) return false;
  }
  return true;
}

}  // namespace domain
