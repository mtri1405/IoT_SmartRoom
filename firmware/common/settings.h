#pragma once
#include <Arduino.h>
namespace settings {
constexpr uint8_t channel = 6;
constexpr uint8_t nodeMac[6] = {0xF0,0xF5,0xBD,0x45,0x1B,0x44};    // STA MAC printed by YoloUNO
constexpr uint8_t bridgeMac[6] = {0x10,0x20,0xBA,0x06,0x56,0x20};  // STA MAC in bridge startup event
constexpr int sda = 11, scl = 12;
constexpr uint8_t lcdAddress = 0x21; // Decimal 33 in the YoloUNO LCD lab.
constexpr int lampLed = 48, fanOut = 6, pumpOut = 7;
constexpr int fanButton = 4, pumpButton = 5; // Active low with INPUT_PULLUP.
constexpr char device[] = "room-01";
}
