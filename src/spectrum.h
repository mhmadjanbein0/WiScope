// The nRF24L01+ module: how busy each MHz of the 2.4 GHz band is.
//
// It is a radio of its own, so it covers the whole band while the ESP32 stays on one Wi-Fi
// channel. It works in a task of its own, because each look takes 0.2 ms of waiting.
//
// Wiring: VCC 3V3 (never 5 V), GND, CE 9, CSN 10, MOSI 11, SCK 12, MISO 13. IRQ is not used.
#pragma once

#include <stdint.h>

#include "nrf24.h"

namespace spectrum {

struct Report {
    uint64_t timeUs;  // when it was finished
    uint16_t sweeps;  // 0: the module does not answer
    uint16_t busy[nrf24::kChannels];  // in how many of the sweeps there was a signal
};

// Returns false (and logs why) if the task cannot start. The module may be missing or
// connected later: the reports say so.
bool listen(bool on);

// The latest report, one per second. False if there is no new one.
bool next(Report& report);

}  // namespace spectrum
