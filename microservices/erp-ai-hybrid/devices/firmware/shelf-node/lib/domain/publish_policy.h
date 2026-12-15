#pragma once

#include <cmath>
#include <cstdint>

namespace domain {

/**
 * "Publish on change or on interval, whichever is configured"
 * (docs/iot/device-protocol.md §5 item 5).
 *
 * The interval is what `IOT_RATE` scales in the ambient-load experiments, so it is a
 * measurement knob, not a power optimisation. The deadband is the other half: it
 * suppresses the sensor noise floor so that ambient load is what the experiment sets
 * it to be, rather than whatever the load cell happened to drift by.
 *
 * Note this is the DEVICE-side deadband. The edge agent applies its own
 * (`EDGE_DEADBAND_G`); they are deliberately separate, because the device one shapes
 * radio traffic and the edge one shapes AI-call amplification.
 */
class PublishPolicy {
 public:
  /**
   * @param phaseMs shifts this node's heartbeat anchor back by up to one interval, so a
   *                fleet that booted together does not then heartbeat together. The
   *                first publish is unaffected — a node still announces itself promptly;
   *                only the periodic beat afterwards is staggered.
   */
  PublishPolicy(double deadbandGrams, uint32_t heartbeatMs, uint32_t phaseMs = 0)
      : deadbandGrams_(deadbandGrams), heartbeatMs_(heartbeatMs), phaseMs_(phaseMs) {}

  /** True when this reading is worth the radio: first ever, moved enough, or due. */
  bool shouldPublish(double grams, uint32_t nowMs) const {
    if (!published_) return true;
    if (std::fabs(grams - lastGrams_) >= deadbandGrams_) return true;
    return static_cast<uint32_t>(nowMs - lastPublishMs_) >= heartbeatMs_;
  }

  void recordPublished(double grams, uint32_t nowMs) {
    // Applying the phase once, on the first publish, spreads the heartbeat without
    // delaying the announcement. Unsigned wrap is fine and intended: the comparison in
    // shouldPublish() is a modular difference, so an anchor "before boot" still yields
    // the right elapsed time.
    lastPublishMs_ = published_ ? nowMs : nowMs - phaseMs_;
    published_ = true;
    lastGrams_ = grams;
  }

  bool hasPublished() const { return published_; }
  double lastGrams() const { return lastGrams_; }
  uint32_t phaseMs() const { return phaseMs_; }

 private:
  double deadbandGrams_;
  uint32_t heartbeatMs_;
  uint32_t phaseMs_;
  bool published_ = false;
  double lastGrams_ = 0.0;
  uint32_t lastPublishMs_ = 0;
};

}  // namespace domain
