#pragma once

#include <cmath>
#include <cstdint>

namespace domain {

/**
 * Welford's online mean and variance.
 *
 * Used for the tare and calibration averages, which run over hundreds of samples —
 * the naive sum-of-squares loses precision at that length, and the whole point of a
 * 60-second average is that the last digit is meaningful.
 *
 * The standard deviation is not decoration: on a tare it reports mechanical noise (a
 * large SD means a loose mount, not a bad tare), and on the unit-mass measurement it
 * is the floor on how small a divergence the shelf can physically resolve.
 */
class RunningStats {
 public:
  void add(double sample) {
    n_++;
    const double delta = sample - mean_;
    mean_ += delta / static_cast<double>(n_);
    m2_ += delta * (sample - mean_);
  }

  void clear() {
    n_ = 0;
    mean_ = 0.0;
    m2_ = 0.0;
  }

  uint32_t count() const { return n_; }
  bool empty() const { return n_ == 0; }
  double mean() const { return mean_; }

  /** Sample standard deviation (n-1). Zero for fewer than two samples. */
  double standardDeviation() const {
    return n_ > 1 ? std::sqrt(m2_ / static_cast<double>(n_ - 1)) : 0.0;
  }

 private:
  uint32_t n_ = 0;
  double mean_ = 0.0;
  double m2_ = 0.0;
};

}  // namespace domain
