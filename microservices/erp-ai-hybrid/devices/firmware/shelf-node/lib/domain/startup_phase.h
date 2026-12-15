#pragma once

#include <cstdint>
#include <string>

namespace domain {

/**
 * Per-device phase offsets, so a fleet does not act in lockstep.
 *
 * The reconnect path already jitters (docs/iot/device-protocol.md §5 item 2, "without
 * jitter a fleet reconnects in lockstep and you measure a thundering herd you
 * accidentally built"). The same argument applies to steady state and was missed:
 * nodes powered from one rack boot together, share an identical publish interval, and
 * therefore heartbeat together forever. The periodic burst that produces is an artefact
 * of the rig, and it lands squarely in the tail-latency and queue-depth figures.
 *
 * <b>Deterministic, not random.</b> The offset is derived from the device id, so a node
 * occupies the same slot on every boot and a repeated run reproduces the same arrival
 * pattern. Randomising per boot would model real-world independence slightly better and
 * make every run a different experiment; for a testbed whose whole purpose is repeatable
 * measurement, reproducibility wins. Same reasoning as the FEFO tie-break.
 */

/**
 * FNV-1a, spelled out rather than {@code std::hash}.
 *
 * {@code std::hash<std::string>} is implementation-defined, and the domain is compiled
 * twice — once by the host toolchain for the tests, once by the Xtensa/RISC-V toolchain
 * for the board. A standard-library hash could differ between them, so the host test
 * would pass while the device silently chose different offsets. An explicit algorithm
 * with a pinned golden value cannot drift.
 */
inline uint32_t stableHash32(const std::string &value) {
  uint32_t hash = 2166136261u;             // FNV-1a 32-bit offset basis
  for (unsigned char c : value) {
    hash ^= c;
    hash *= 16777619u;                     // FNV prime
  }
  return hash;
}

/**
 * A stable offset in {@code [0, windowMs)} for this device.
 *
 * @param salt lets one device derive several independent offsets — one for its first
 *             broker connect, another for its heartbeat — without them correlating.
 */
inline uint32_t phaseOffsetMs(const std::string &deviceId, uint32_t windowMs, uint32_t salt = 0) {
  if (windowMs == 0) return 0;
  uint32_t hash = stableHash32(deviceId);
  for (int i = 0; i < 4; i++) {            // continue FNV-1a over the salt bytes
    hash ^= static_cast<unsigned char>((salt >> (8 * i)) & 0xffu);
    hash *= 16777619u;
  }
  return hash % windowMs;
}

/** Salts, named so the two uses cannot be confused at a call site. */
namespace phase {
constexpr uint32_t CONNECT = 1;
constexpr uint32_t HEARTBEAT = 2;
}  // namespace phase

}  // namespace domain
