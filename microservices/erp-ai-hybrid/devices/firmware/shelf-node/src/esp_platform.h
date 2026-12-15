#pragma once

#include <Arduino.h>
#include <Preferences.h>
#include <esp_random.h>   // Arduino-ESP32 core 2.x+ (IDF 4.4+); older cores: esp_system.h
#include <sys/time.h>
#include <time.h>

#include "ports.h"

/**
 * Clock. `uptimeMillis()` is the only safe basis for intervals; `epochMillis()` is
 * best-effort wall time from SNTP and must never be used for latency arithmetic
 * (docs/iot/README.md §6 — device clock drift would corrupt every end-to-end figure,
 * which is why all reported latency is measured from the edge Pi onward).
 */
class SystemClock : public hal::Clock {
 public:
  uint64_t epochMillis() override {
    struct timeval tv;
    gettimeofday(&tv, nullptr);
    return static_cast<uint64_t>(tv.tv_sec) * 1000ULL + tv.tv_usec / 1000ULL;
  }

  uint32_t uptimeMillis() override { return millis(); }

  /** Anything before 2020 means SNTP has not landed yet. */
  bool synchronised() override { return epochMillis() > 1577836800000ULL; }
};

/**
 * Hardware entropy. esp_random() is only a true RNG once the RF subsystem is up —
 * before WiFi starts it degrades to a PRNG, which would hand a whole fleet
 * correlated trace ids. main() waits for WiFi before minting any.
 */
class EspRandom : public hal::RandomSource {
 public:
  void fill(uint8_t *buffer, std::size_t length) override {
    esp_fill_random(buffer, length);
  }
  uint32_t next() override { return esp_random(); }
};

/** Sequence high-water mark in NVS. See domain::SequenceCounter for the block scheme. */
class NvsSequenceStore : public hal::SequenceStore {
 public:
  void begin() { prefs_.begin("shelf", false); }

  uint32_t load() override { return prefs_.getUInt("seq_hw", 0); }

  void save(uint32_t highWater) override { prefs_.putUInt("seq_hw", highWater); }

 private:
  Preferences prefs_;
};
