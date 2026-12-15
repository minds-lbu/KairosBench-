#pragma once

#include <MFRC522.h>
#include <SPI.h>

#include "ports.h"

/**
 * MFRC522 gate reader adapter.
 *
 * The gate is the AUTHORITATIVE movement ledger in the sensing design
 * (docs/iot/hardware.md §1): every item scanned in or out. The load cell is the noisy
 * estimate of the same quantity. Divergence between the two is the whole experiment,
 * so a missed gate scan does not merely lose an event — it manufactures a
 * discrepancy the decision path then has to resolve.
 *
 * Range is ~2-5 cm and one tag at a time, which is correct for a gate and wrong for
 * bulk shelf reads. Do not be tempted to sweep the shelf with it.
 */
class Mfrc522Reader : public hal::TagReader {
 public:
  Mfrc522Reader(uint8_t ssPin, uint8_t rstPin) : reader_(ssPin, rstPin) {}

  void begin() {
    SPI.begin();
    reader_.PCD_Init();
  }

  bool poll(std::string &uidHex) override {
    if (!reader_.PICC_IsNewCardPresent()) return false;
    if (!reader_.PICC_ReadCardSerial()) return false;

    uidHex.clear();
    char byteHex[3];
    for (byte i = 0; i < reader_.uid.size; i++) {
      snprintf(byteHex, sizeof(byteHex), "%02X", reader_.uid.uidByte[i]);
      uidHex += byteHex;
    }
    reader_.PICC_HaltA();
    reader_.PCD_StopCrypto1();
    return true;
  }

 private:
  MFRC522 reader_;
};
