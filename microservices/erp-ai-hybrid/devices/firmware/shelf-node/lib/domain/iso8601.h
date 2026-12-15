#pragma once

#include <cstdint>
#include <cstdio>
#include <string>

namespace domain {

/**
 * Formats Unix epoch milliseconds as the `sent_at` field of a protocol-v1 envelope:
 * `2026-08-01T09:14:22.481Z`.
 *
 * Hand-rolled rather than strftime because the domain must build on the host with no
 * platform time library, and because `sent_at` is a contract field — its exact shape
 * is pinned by a test rather than by whatever the toolchain's locale does.
 *
 * Remember what this field is NOT for: the device clock is best-effort, and
 * docs/iot/README.md §6 forbids using `sent_at` for latency arithmetic. All reported
 * latency is measured from the edge Pi's clock onward.
 */
namespace detail {

/** Howard Hinnant's civil_from_days: days since 1970-01-01 -> y/m/d, proleptic Gregorian. */
inline void civilFromDays(int64_t z, int &y, unsigned &m, unsigned &d) {
  z += 719468;
  const int64_t era = (z >= 0 ? z : z - 146096) / 146097;
  const unsigned doe = static_cast<unsigned>(z - era * 146097);           // [0, 146096]
  const unsigned yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;  // [0, 399]
  const int64_t yr = static_cast<int64_t>(yoe) + era * 400;
  const unsigned doy = doe - (365 * yoe + yoe / 4 - yoe / 100);           // [0, 365]
  const unsigned mp = (5 * doy + 2) / 153;                                // [0, 11]
  d = doy - (153 * mp + 2) / 5 + 1;                                       // [1, 31]
  m = mp < 10 ? mp + 3 : mp - 9;                                          // [1, 12]
  y = static_cast<int>(yr + (m <= 2));
}

}  // namespace detail

inline std::string formatIso8601Millis(uint64_t epochMillis) {
  const int64_t totalSeconds = static_cast<int64_t>(epochMillis / 1000);
  const int millis = static_cast<int>(epochMillis % 1000);

  int64_t days = totalSeconds / 86400;
  int64_t secondOfDay = totalSeconds % 86400;
  if (secondOfDay < 0) {  // floor division for pre-epoch instants
    secondOfDay += 86400;
    days -= 1;
  }

  int year = 0;
  unsigned month = 0, day = 0;
  detail::civilFromDays(days, year, month, day);

  const int hour = static_cast<int>(secondOfDay / 3600);
  const int minute = static_cast<int>((secondOfDay % 3600) / 60);
  const int second = static_cast<int>(secondOfDay % 60);

  char buf[32];
  std::snprintf(buf, sizeof(buf), "%04d-%02u-%02uT%02d:%02d:%02d.%03dZ", year, month, day,
                hour, minute, second, millis);
  return std::string(buf);
}

}  // namespace domain
