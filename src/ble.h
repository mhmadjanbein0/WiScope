// Bluetooth Low Energy: queues every advertisement the radio hears.
//
// Scanning is passive. An active scan asks each device for more, such as its name, and that
// would make the board transmit. The controller and its memory are only set up when it is
// first switched on, so Wi-Fi alone works as if this file did not exist.
//
// The Bluetooth library that comes with Arduino is built without extended advertising, so
// only the classic advertisements of up to 31 bytes are heard.
#pragma once

#include <stdint.h>

#include "wire.h"

namespace ble {

struct Stats {
    uint32_t received;  // advertisements the radio handed us
    uint32_t dropped;   // of those, lost because the queue was full
};

// Listens all the time, or half of it to leave the radio to Wi-Fi in between.
enum class Share { Off, Half, Full };

// Returns false (and logs why) on failure.
bool listen(Share share);

// Waits up to timeoutMs for the next advertisement. False if none came.
bool next(wire::Advert& advert, uint32_t timeoutMs);

Stats stats();

}  // namespace ble
