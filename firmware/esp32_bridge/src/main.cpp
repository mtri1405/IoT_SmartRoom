#include <Arduino.h>
#include <WiFi.h>
#include "../../common/link.h"
using linkio::Frame;
Frame line{};
bool discard = false;
uint32_t started;

void event(const char *code) {
  JsonDocument doc;
  linkio::header(doc, "event");
  doc["event"] = code;
  doc["mac"] = WiFi.macAddress();
  serializeJson(doc, Serial);
  Serial.write('\n');
}

void uartInput() {
  if (line.size && millis() - started >= 1000) {
    line.size = 0;
    discard = true;
    event("line_timeout");
  }
  for (unsigned budget=0; budget<256 && Serial.available(); ++budget) {
    char c = Serial.read();
    if (c == '\n') {
      if (!discard && !line.size) event(linkio::ready ? "bridge_ready" : "peer_setup_failed");
      if (!discard && line.size) {
        if (line.bytes[line.size-1]=='\r') --line.size;
        JsonDocument doc;
        if (!linkio::parse(line,doc) || doc["type"] != "rpc") event("invalid_rpc");
        else if (!linkio::send(line.bytes,line.size)) event("send_failed");
      }
      line.size=0;
      discard=false;
    } else if (!discard) {
      if (!line.size) started=millis();
      if (line.size < linkio::limit || (line.size == linkio::limit && c=='\r')) line.bytes[line.size++]=c;
      else { discard=true; line.size=0; event("line_too_long"); }
    }
  }
}
void setup() {
  Serial.begin(115200);
  WiFi.mode(WIFI_STA);
  event(linkio::begin(settings::nodeMac) ? "bridge_ready" : "peer_setup_failed");
}
void loop() {
  uartInput();
  Frame frame;
  if (linkio::take(frame)) {
    JsonDocument doc;
    if (linkio::parse(frame, doc) && (doc["type"]=="ack" || doc["type"]=="telemetry" || doc["type"]=="event")) {
      Serial.write((const uint8_t*)frame.bytes,frame.size);
      Serial.write('\n');
    }
  }
  delay(1);
}
