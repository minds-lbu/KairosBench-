#pragma once

#include <cstdint>

namespace domain {

/**
 * Exponential backoff with jitter for broker reconnects
 * (docs/iot/device-protocol.md §5 item 2).
 *
 * The jitter is not politeness. Without it a fleet that loses the broker reconnects
 * in lockstep, and the resulting thundering herd is a load pattern the experiment
 * accidentally built rather than one it set out to measure.
 *
 * Equal jitter — half the window fixed, half random — keeps a floor under the delay
 * so a node cannot hot-loop, which full jitter allows.
 */
class Backoff {
 public:
  Backoff(uint32_t baseMs, uint32_t maxMs) : baseMs_(baseMs), maxMs_(maxMs) {}

  /**
   * @param randomValue any value from the platform RNG; only its low bits are used.
   */
  uint32_t nextDelayMs(uint32_t randomValue) {
    const uint32_t window = windowMs();
    if (attempt_ < 31) attempt_++;
    const uint32_t half = window / 2;
    return half + (half == 0 ? 0 : randomValue % (half + 1));
  }

  /** Call on a successful connect, or the next outage starts at the previous ceiling. */
  void reset() { attempt_ = 0; }

  uint32_t attempt() const { return attempt_; }

 private:
  uint32_t windowMs() const {
    uint64_t window = static_cast<uint64_t>(baseMs_) << (attempt_ > 20 ? 20 : attempt_);
    if (window > maxMs_) window = maxMs_;
    return static_cast<uint32_t>(window);
  }

  uint32_t baseMs_;
  uint32_t maxMs_;
  uint32_t attempt_ = 0;
};

}  // namespace domain
