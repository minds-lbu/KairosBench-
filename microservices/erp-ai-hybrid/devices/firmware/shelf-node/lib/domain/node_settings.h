#pragma once

#include <cstdint>
#include <string>

#include "calibration.h"
#include "device_naming.h"
#include "topics.h"

namespace domain {

/**
 * Everything about a node that differs between nodes: who it is, and what its load
 * cell reads. All of it lives in NVS so the firmware image is identical across the
 * fleet, and so a re-tare does not need a reflash.
 *
 * That last part is not a convenience. hardware.md §4 says to re-tare at the start of
 * every measurement session, because the amplifier drifts; with compile-time constants
 * every session would begin with fifty reflashes.
 */
struct NodeSettings {
  std::string deviceId;
  std::string site;
  std::string zone;
  Calibration calibration;

  bool identified() const {
    return isValidTopicSegment(deviceId) && isValidTopicSegment(site) && isValidTopicSegment(zone);
  }

  DeviceAddress address() const { return DeviceAddress{site, zone, deviceId}; }
};

/**
 * Precedence: what NVS holds wins, then the compiled-in default, then a MAC-derived
 * name so a brand-new board still has a usable identity and can announce itself.
 *
 * Calibration deliberately does NOT fall back: an unprovisioned node reports
 * `uncalibrated` rather than borrowing another node's constants, because a plausible
 * wrong weight is far more damaging here than an obviously missing one.
 */
inline NodeSettings resolveSettings(const NodeSettings &stored, const NodeSettings &defaults,
                                    const uint8_t mac[6]) {
  NodeSettings resolved;
  resolved.deviceId = isValidTopicSegment(stored.deviceId)   ? stored.deviceId
                      : isValidTopicSegment(defaults.deviceId) ? defaults.deviceId
                                                               : deviceIdFromMac(mac);
  resolved.site = isValidTopicSegment(stored.site) ? stored.site : defaults.site;
  resolved.zone = isValidTopicSegment(stored.zone) ? stored.zone : defaults.zone;
  resolved.calibration = stored.calibration.calibrated() ? stored.calibration : defaults.calibration;
  return resolved;
}

}  // namespace domain
