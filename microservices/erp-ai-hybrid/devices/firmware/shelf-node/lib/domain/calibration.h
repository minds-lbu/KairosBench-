#pragma once

#include <cmath>
#include <cstdint>
#include <string>

#include "quality.h"

namespace domain {

/**
 * Converts a raw HX711 count into grams, using the two constants produced by the
 * calibration protocol in docs/iot/hardware.md §4 and stored in
 * devices/registry/calibration/<device_id>.yaml.
 *
 *     grams = (raw - offset_raw) / scale_raw_per_gram
 *
 * The device publishes GRAMS, never units. Deriving a unit count needs the material
 * master's unit mass, which lives in the ERP (product-service's UoM conversion), not
 * on the shelf — so one shelf can hold a different SKU tomorrow without reflashing.
 */
struct Calibration {
  double offsetRaw = 0.0;
  double scaleRawPerGram = 0.0;

  /** A node with no scale factor cannot weigh, and must say so rather than guess. */
  bool calibrated() const {
    return std::isfinite(scaleRawPerGram) && scaleRawPerGram != 0.0;
  }

  double grams(double raw) const {
    if (!calibrated()) return 0.0;
    return (raw - offsetRaw) / scaleRawPerGram;
  }

  /** Quality to report for a reading taken with these constants. */
  Quality qualityOr(Quality whenCalibrated) const {
    return calibrated() ? whenCalibrated : Quality::Uncalibrated;
  }
};

/** Outcome of a re-tare or re-calibrate, so a bad one can be refused with a reason. */
struct CalibrationUpdate {
  bool ok = false;
  Calibration calibration;
  std::string error;
};

/**
 * Re-zero against an empty platform. Keeps the existing scale factor: taring moves the
 * origin, it does not change how many counts a gram is worth.
 */
inline CalibrationUpdate applyTare(const Calibration &current, double rawMean) {
  CalibrationUpdate update;
  if (!std::isfinite(rawMean)) {
    update.error = "tare average is not a finite number";
    return update;
  }
  update.calibration = current;
  update.calibration.offsetRaw = rawMean;
  update.ok = true;
  return update;
}

/**
 * Two-point calibration against a known mass (hardware.md §4 step 3).
 *
 * Refuses a span too small to be real. Without that guard, a calibration run with
 * nothing on the platform — or with the load cell bolted flat so it deflects nowhere —
 * produces a huge scale factor and a node that reports confident nonsense forever.
 */
inline CalibrationUpdate applyKnownMass(const Calibration &current, double rawMean,
                                        double knownGrams, double minimumSpanCounts = 1.0) {
  CalibrationUpdate update;
  if (!std::isfinite(rawMean) || !std::isfinite(knownGrams)) {
    update.error = "calibration inputs are not finite";
    return update;
  }
  if (knownGrams <= 0.0) {
    update.error = "known mass must be > 0 g";
    return update;
  }
  const double span = rawMean - current.offsetRaw;
  if (std::fabs(span) < minimumSpanCounts) {
    update.error = "no measurable span — is the mass on the platform, and is the cell free at one end?";
    return update;
  }
  update.calibration = current;
  update.calibration.scaleRawPerGram = span / knownGrams;
  update.ok = true;
  return update;
}

}  // namespace domain
