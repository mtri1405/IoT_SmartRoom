#pragma once
#include "settings.h"
#include <ArduinoJson.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <esp_arduino_version.h>

namespace linkio {
constexpr size_t limit = 240;
struct Frame { char bytes[limit + 1]; size_t size; };
static QueueHandle_t inbox;
static const uint8_t *peer;
static bool ready;

inline void receive(const uint8_t *mac, const uint8_t *data, int n) {
  if (memcmp(mac, peer, 6) || n <= 0 || n > int(limit)) return;
  Frame frame{};
  frame.size = n;
  memcpy(frame.bytes, data, n);
  xQueueSend(inbox, &frame, 0);
}
#if ESP_ARDUINO_VERSION_MAJOR >= 3
inline void onReceive(const esp_now_recv_info_t *info, const uint8_t *data, int n) {
  receive(info->src_addr, data, n);
}
#else
inline void onReceive(const uint8_t *mac, const uint8_t *data, int n) { receive(mac, data, n); }
#endif

inline bool begin(const uint8_t *address) {
  peer = address;
  const uint8_t zero[6] = {};
  if (!memcmp(peer, zero, 6) || (peer[0] & 1)) return false;
  inbox = xQueueCreate(8, sizeof(Frame));
  if (!inbox || esp_wifi_set_channel(settings::channel, WIFI_SECOND_CHAN_NONE) != ESP_OK ||
      esp_now_init() != ESP_OK) return false;
  esp_now_peer_info_t endpoint{};
  memcpy(endpoint.peer_addr, peer, 6);
  endpoint.channel = settings::channel;
  endpoint.ifidx = WIFI_IF_STA;
  ready = esp_now_add_peer(&endpoint) == ESP_OK && esp_now_register_recv_cb(onReceive) == ESP_OK;
  return ready;
}
inline bool take(Frame &f) { return ready && xQueueReceive(inbox, &f, 0) == pdTRUE; }
inline bool send(const char *bytes, size_t n) {
  return ready && n && n <= limit && esp_now_send(peer, (const uint8_t *)bytes, n) == ESP_OK;
}
inline bool send(const JsonDocument &doc) {
  char bytes[limit + 1];
  if (measureJson(doc) > limit) return false;
  return send(bytes, serializeJson(doc, bytes));
}
inline void header(JsonDocument &doc, const char *type) {
  doc["v"] = 1;
  doc["type"] = type;
  doc["device_id"] = settings::device;
}
inline bool parse(const Frame &f, JsonDocument &doc) {
  // ArduinoJson stops after one object. Check that it consumed the whole frame.
  struct Reader {
    const char *p; size_t left;
    int read() { if (!left) return -1; --left; return (uint8_t)*p++; }
    size_t readBytes(char *out, size_t n) {
      n = std::min(n,left); memcpy(out,p,n); p+=n; left-=n; return n;
    }
  } reader{f.bytes,f.size};
  if (memchr(f.bytes,0,f.size) || deserializeJson(doc,reader)) return false;
  while (reader.left) { int c=reader.read(); if (c!=' ' && c!='\t' && c!='\r') return false; }
  return doc["v"].is<int>() && doc["v"] == 1 && doc["device_id"] == settings::device;
}
}
