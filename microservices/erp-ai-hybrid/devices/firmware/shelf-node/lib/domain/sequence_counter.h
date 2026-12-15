#pragma once

#include <cstdint>

namespace domain {

/**
 * The per-device sequence number.
 *
 * `seq` — not `sent_at` — is the ordering and loss-detection key downstream
 * (docs/iot/device-protocol.md §1): a gap in `seq` IS the dropped-message count, and
 * that count is a reported metric. So it must be strictly monotonic and must survive
 * an unclean reboot, or the loss figure becomes an artefact of power cycling.
 *
 * Persisting every number would write NVS on every publish and wear the flash out
 * inside a long run. Instead a high-water mark is reserved a block ahead: on boot the
 * counter resumes AT the mark, which is guaranteed to be past every number the
 * previous run could have handed out. The cost is a visible gap in `seq` after a
 * reboot — deliberate, and preferable to a silently reused number, which would look
 * downstream like a duplicate rather than a restart.
 */
class SequenceCounter {
 public:
  explicit SequenceCounter(uint32_t reserveBlock = 32) : block_(reserveBlock) {}

  /** On boot, resume from the persisted high-water mark. */
  void restore(uint32_t persistedHighWater) {
    current_ = persistedHighWater;
    highWater_ = persistedHighWater;
  }

  uint32_t next() { return ++current_; }

  uint32_t current() const { return current_; }

  /** True once the counter has caught up with what was last written to NVS. */
  bool needsPersist() const { return current_ >= highWater_; }

  /** The value to write; reserves a fresh block ahead of the current number. */
  uint32_t highWaterToPersist() const { return current_ + block_; }

  void markPersisted(uint32_t highWater) { highWater_ = highWater; }

 private:
  uint32_t block_;
  uint32_t current_ = 0;
  uint32_t highWater_ = 0;
};

}  // namespace domain
