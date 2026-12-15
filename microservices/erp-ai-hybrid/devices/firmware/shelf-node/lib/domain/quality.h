#pragma once

namespace domain {

/**
 * Reading quality, per docs/iot/device-protocol.md §1.
 *
 * A node that has lost its tare reports `uncalibrated` rather than silently lying.
 * The decision path downstream is required to handle that, which it can only do if
 * the device is honest about it.
 */
enum class Quality { Ok, Stale, Uncalibrated, Fault };

inline const char *toString(Quality q) {
  switch (q) {
    case Quality::Ok:           return "ok";
    case Quality::Stale:        return "stale";
    case Quality::Uncalibrated: return "uncalibrated";
    case Quality::Fault:        return "fault";
  }
  return "fault";
}

}  // namespace domain
