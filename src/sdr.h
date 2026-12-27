// The radio of the ESP32-S3 as a receiver for the whole band, whoever sends: an SDR
// (software-defined radio). lib/receiver turns its raw samples into levels.
//
// The chip has a test circuit that copies what the radio hears into memory, before anything is
// decoded. Espressif does not document it. The registers were found by the eSpDR project
// (https://github.com/h0m3us3r/eSpDR, Zero-Clause BSD). Nothing here transmits.
//
// Levels can only be compared if the radio always amplifies the same. Then it hears almost no
// Wi-Fi frames, so this and capturing take turns.
#pragma once

#include <stdint.h>

#include "receiver.h"

namespace sdr {

constexpr uint8_t kDefaultGain = 20;
constexpr uint8_t kMaxGain = 76;  // beyond it the steps repeat

struct Report {
    uint64_t timeUs;  // when it was finished
    receiver::Picture picture;
};

// The radio must be on (capture::listen), without Bluetooth, and nobody else may tune it until
// listen(false) has returned. False (and logs why) if it cannot start.
bool listen(bool on);

void setGain(uint8_t gain);

// Waits up to timeoutMs for the next report. About eight per second.
bool next(Report& report, uint32_t timeoutMs);

}  // namespace sdr
