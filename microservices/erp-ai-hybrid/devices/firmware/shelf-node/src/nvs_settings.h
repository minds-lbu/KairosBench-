#pragma once

#include <Preferences.h>

#include "ports.h"

/**
 * Identity and calibration in NVS.
 *
 * A separate namespace from the sequence counter so that wiping a node's provisioning
 * cannot disturb `seq` — reusing a sequence number would look downstream like a
 * duplicate rather than a reprovision, and `seq` gaps are a reported loss metric.
 *
 * NVS keys are capped at 15 characters, hence the abbreviations.
 */
class NvsSettingsStore : public hal::SettingsStore {
 public:
  static constexpr const char *KEY_DEVICE_ID = "dev_id";
  static constexpr const char *KEY_SITE = "site";
  static constexpr const char *KEY_ZONE = "zone";
  static constexpr const char *KEY_CAL_OFFSET = "cal_off";
  static constexpr const char *KEY_CAL_SCALE = "cal_scale";
  // Secrets. These arrive over serial, never over an MQTT downlink — see
  // domain/provisioning.h. Note NVS is not encrypted unless flash encryption is
  // enabled at the bootloader; state that in the write-up rather than implying more.
  static constexpr const char *KEY_WIFI_SSID = "wifi_ssid";
  static constexpr const char *KEY_WIFI_PASSWORD = "wifi_pw";
  static constexpr const char *KEY_MQTT_PASSWORD = "mqtt_pw";

  void begin() { prefs_.begin("shelf-cfg", /*readOnly=*/false); }

  std::string readString(const char *key, const std::string &fallback) override {
    return std::string(prefs_.getString(key, String(fallback.c_str())).c_str());
  }

  void writeString(const char *key, const std::string &value) override {
    prefs_.putString(key, value.c_str());
  }

  double readDouble(const char *key, double fallback) override {
    return prefs_.getDouble(key, fallback);
  }

  void writeDouble(const char *key, double value) override { prefs_.putDouble(key, value); }

 private:
  Preferences prefs_;
};
