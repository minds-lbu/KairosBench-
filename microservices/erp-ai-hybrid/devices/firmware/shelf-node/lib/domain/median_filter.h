#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>

namespace domain {

/**
 * Median of the last N samples — required of every telemetry source by
 * docs/iot/device-protocol.md §5 item 4, and reported as `samples` in the envelope
 * so a reader knows how much filtering produced the number.
 *
 * Median rather than mean on purpose: the HX711 shift is read without holding off
 * interrupts on a node that is also running WiFi, so an occasional sample is
 * corrupted wholesale. A mean smears that across the answer; a median discards it.
 */
template <std::size_t N>
class MedianFilter {
  static_assert(N >= 1, "median needs at least one sample");

 public:
  void push(int32_t sample) {
    buffer_[next_] = sample;
    next_ = (next_ + 1) % N;
    if (count_ < N) count_++;
  }

  void clear() { count_ = 0; next_ = 0; }

  bool full() const { return count_ == N; }
  std::size_t size() const { return count_; }
  static constexpr std::size_t capacity() { return N; }

  /**
   * Median of the samples held. For an even count this is the mean of the two middle
   * values, so a two-sample window does not silently favour the older reading.
   * Returns 0 when empty — callers check size() first.
   */
  double median() const {
    if (count_ == 0) return 0.0;
    std::array<int32_t, N> sorted{};
    std::copy(buffer_.begin(), buffer_.begin() + count_, sorted.begin());
    std::sort(sorted.begin(), sorted.begin() + count_);
    const std::size_t mid = count_ / 2;
    if (count_ % 2 == 1) return static_cast<double>(sorted[mid]);
    return (static_cast<double>(sorted[mid - 1]) + static_cast<double>(sorted[mid])) / 2.0;
  }

 private:
  std::array<int32_t, N> buffer_{};
  std::size_t count_ = 0;
  std::size_t next_ = 0;
};

}  // namespace domain
