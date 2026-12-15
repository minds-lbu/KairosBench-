#pragma once

#include <Arduino.h>

#include "ports.h"

/**
 * HX711 adapter. Hand-rolled rather than a library so the timing and the critical
 * section are visible — both matter here.
 *
 * The HX711 pulls DT low when a conversion is ready, then shifts 24 bits out MSB
 * first on each SCK rising edge; a 25th pulse selects channel A at gain 128.
 *
 * The shift runs inside a portMUX critical section (~100 us). A preempted read does
 * not fail, it returns a plausible wrong number — which is far worse. 100 us is short
 * enough not to disturb WiFi, and the median-of-N filter upstream absorbs whatever
 * does slip through. The calibration sketch can afford a full noInterrupts(); a node
 * with a radio cannot.
 */
class Hx711Scale : public hal::Scale {
 public:
  Hx711Scale(uint8_t pinDt, uint8_t pinSck) : pinDt_(pinDt), pinSck_(pinSck) {}

  void begin() {
    pinMode(pinSck_, OUTPUT);
    pinMode(pinDt_, INPUT);
    digitalWrite(pinSck_, LOW);   // LOW keeps the amplifier awake
  }

  bool ready() override { return digitalRead(pinDt_) == LOW; }

  bool read(int32_t &raw) override {
    if (!ready()) return false;

    uint32_t value = 0;
    portENTER_CRITICAL(&mux_);
    for (int i = 0; i < 24; i++) {
      digitalWrite(pinSck_, HIGH);
      delayMicroseconds(1);
      value = (value << 1) | (digitalRead(pinDt_) == HIGH ? 1UL : 0UL);
      digitalWrite(pinSck_, LOW);
      delayMicroseconds(1);
    }
    digitalWrite(pinSck_, HIGH);   // 25th pulse -> channel A, gain 128
    delayMicroseconds(1);
    digitalWrite(pinSck_, LOW);
    delayMicroseconds(1);
    portEXIT_CRITICAL(&mux_);

    if (value & 0x800000UL) value |= 0xFF000000UL;   // sign-extend 24-bit two's complement
    raw = static_cast<int32_t>(value);
    return true;
  }

 private:
  uint8_t pinDt_;
  uint8_t pinSck_;
  portMUX_TYPE mux_ = portMUX_INITIALIZER_UNLOCKED;
};
