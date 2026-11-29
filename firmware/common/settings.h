#pragma once
#include <Arduino.h>
namespace settings {
constexpr uint8_t channel = 6;
constexpr uint8_t nodeMac[6] = {};    // STA MAC printed by YoloUNO
constexpr uint8_t bridgeMac[6] = {};  // STA MAC in bridge startup event
constexpr int sda = 11, scl = 12;
constexpr uint8_t lcdAddress = 0x21; // Decimal 33 in the YoloUNO LCD lab.
constexpr int lampLed = 48, fanOut = 6, pumpOut = 7;
constexpr int fanButton = 4, pumpButton = 5; // Active low with INPUT_PULLUP.
constexpr char device[] = "room-01";
}
