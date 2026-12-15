#pragma once

#include <MQTT.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>

#include "ports.h"

/**
 * MQTT adapter over 256dpi/arduino-mqtt.
 *
 * QoS 1 on every uplink, per docs/iot/device-protocol.md §2. That is a deliberate
 * methodology choice, not a robustness preference: at-least-once means duplicates,
 * duplicates are what the edge dedupes on `(device_id, seq)`, and QoS 2 would
 * configure away a real distributed-systems property the study wants to exhibit.
 * A QoS-0 client would leave the dedupe path permanently untested.
 *
 * The Last Will is registered before connect and retained, so the edge learns about
 * an ungraceful drop rather than waiting for a heartbeat to go missing.
 */
class MqttTransport : public hal::Transport {
 public:
  MqttTransport(const char *host, uint16_t port)
      : client_(1024),   // a protocol-v1 envelope is ~400 bytes; the 256-byte default truncates
        host_(host),
        port_(port) {}

  /**
   * Set after settings are resolved from NVS, never at construction.
   *
   * The client id MUST be the node's real identity. A broker disconnects the older
   * session when a second client presents the same id, so a fleet flashed from one
   * image with a hardcoded client id would sit in a permanent connect/kick loop —
   * every node knocking the previous one off, forever.
   */
  void setIdentity(const std::string &clientId, const std::string &user,
                   const std::string &password) {
    clientId_ = clientId;
    user_ = user;
    password_ = password;
  }

  /**
   * @param caCert PEM of the CA that signed the broker certificate. A self-signed lab
   *               CA is fine (device-protocol §4) — but it must exist.
   *
   * If TLS is requested without a CA, this refuses to connect rather than falling back
   * to {@code setInsecure()}. An unverified TLS session is strictly worse than plaintext
   * here: it costs the same handshake, still lets any host that can answer on port 8883
   * impersonate the broker, and unlike plaintext it *looks* secure in the write-up.
   */
  void begin(bool tls, const char *caCert) {
    instance_ = this;
    tls_ = tls;
    if (tls_) {
      if (caCert == nullptr || caCert[0] == '\0') {
        misconfigured_ = true;
        Serial.println("! MQTT_TLS is on but no CA certificate is configured — refusing to connect.");
        Serial.println("  Put the broker CA PEM in MQTT_CA_CERT (src/secrets.h) or set MQTT_TLS 0.");
      } else {
        secure_.setCACert(caCert);
        client_.begin(host_, port_, secure_);
      }
    } else {
      client_.begin(host_, port_, plain_);
    }
    client_.setKeepAlive(30);
    client_.setTimeout(2000);
    client_.onMessage(&MqttTransport::trampoline);
  }

  bool usesTls() const { return tls_; }
  bool misconfigured() const { return misconfigured_; }

  bool subscribe(const std::string &topicFilter) override {
    return client_.subscribe(topicFilter.c_str(), /*qos=*/1);
  }

  void onMessage(MessageHandler handler) override { handler_ = std::move(handler); }

  bool connected() override { return client_.connected(); }

  bool connect(const std::string &willTopic, const std::string &willPayload) override {
    if (misconfigured_) return false;
    if (WiFi.status() != WL_CONNECTED) return false;
    client_.setWill(willTopic.c_str(), willPayload.c_str(), /*retained=*/true, /*qos=*/1);
    return client_.connect(clientId_.c_str(), user_.c_str(), password_.c_str());
  }

  bool publish(const std::string &topic, const std::string &payload, bool retain) override {
    return client_.publish(topic.c_str(), payload.c_str(), retain, /*qos=*/1);
  }

  void loop() override { client_.loop(); }

  int lastError() { return client_.lastError(); }

 private:
  /**
   * arduino-mqtt takes a plain function pointer, which cannot capture, so the callback
   * is bounced through the single transport instance. There is exactly one radio and
   * one broker link per node, so a singleton here is the shape of the hardware rather
   * than a shortcut.
   */
  static void trampoline(String &topic, String &payload) {
    if (instance_ != nullptr && instance_->handler_) {
      instance_->handler_(std::string(topic.c_str()), std::string(payload.c_str()));
    }
  }

  static inline MqttTransport *instance_ = nullptr;

  WiFiClient plain_;
  WiFiClientSecure secure_;   // ~30-45 KB of heap during the handshake
  bool tls_ = false;
  bool misconfigured_ = false;
  MQTTClient client_;
  const char *host_;
  uint16_t port_;
  std::string clientId_;
  std::string user_;
  std::string password_;
  MessageHandler handler_;
};
