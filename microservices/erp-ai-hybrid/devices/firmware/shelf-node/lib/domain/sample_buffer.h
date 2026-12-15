#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

#include "quality.h"
#include "trace_context.h"

namespace domain {

/**
 * One buffered observation, held while the broker is unreachable.
 *
 * Compact on purpose. The contract asks for a ring of at least 500
 * (docs/iot/device-protocol.md §5 item 1); buffering rendered JSON at ~400 bytes each
 * would cost 200 KB of a 320 KB device. Storing the observation and rebuilding the
 * envelope at replay time costs ~56 bytes.
 *
 * The trace ids are captured HERE, not at replay, so a replayed envelope carries the
 * trace of the moment the shelf actually changed rather than the moment the network
 * came back.
 */
struct BufferedSample {
  uint32_t seq = 0;
  uint64_t sentAtMillis = 0;
  double grams = 0.0;
  uint16_t samples = 0;
  Quality quality = Quality::Ok;
  TraceIds trace{};
};

/**
 * Store-and-forward ring. On overflow the OLDEST sample is dropped and counted —
 * never the newest, because the newest is the one that still describes the shelf.
 *
 * The drop count is telemetry in its own right: replayed against `seq` gaps at the
 * edge it separates "the device dropped this" from "the network lost this", which is
 * the difference between a device defect and a measurement of the network.
 */
template <std::size_t Capacity>
class SampleBuffer {
  static_assert(Capacity >= 1, "buffer needs capacity");

 public:
  bool empty() const { return count_ == 0; }
  bool full() const { return count_ == Capacity; }
  std::size_t size() const { return count_; }
  static constexpr std::size_t capacity() { return Capacity; }
  uint32_t dropped() const { return dropped_; }

  void push(const BufferedSample &sample) {
    if (full()) {
      head_ = (head_ + 1) % Capacity;  // evict oldest
      count_--;
      dropped_++;
    }
    buffer_[(head_ + count_) % Capacity] = sample;
    count_++;
  }

  /** Oldest first, so replay preserves `seq` order. */
  bool peek(BufferedSample &out) const {
    if (empty()) return false;
    out = buffer_[head_];
    return true;
  }

  bool pop(BufferedSample &out) {
    if (!peek(out)) return false;
    head_ = (head_ + 1) % Capacity;
    count_--;
    return true;
  }

  void clear() {
    head_ = 0;
    count_ = 0;
  }

 private:
  std::array<BufferedSample, Capacity> buffer_{};
  std::size_t head_ = 0;
  std::size_t count_ = 0;
  uint32_t dropped_ = 0;
};

}  // namespace domain
