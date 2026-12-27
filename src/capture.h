// Capture core: puts the radio in promiscuous mode and queues every frame it hears.
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "ieee80211.h"
#include "wire.h"

namespace capture {

struct FrameRecord {
    wire::RadioInfo radio;  // its time counts from boot
    uint16_t length;        // bytes in data[], without the FCS
    uint8_t data[];
};

struct Stats {
    uint32_t received;  // frames the radio handed us
    uint32_t dropped;   // frames lost because the queue was full
};

// Starts the radio, receive only. Returns false (and logs why) on failure.
bool begin();

// Turns listening on or off. begin() turns it on.
bool listen(bool on);

// Leaves the radio on but ignores what it hears, for when sdr.h uses it.
void ignore(bool on);

// With a secondary channel the radio hears 40 MHz frames as well as 20 MHz ones.
bool setChannel(uint8_t channel, ieee80211::Secondary secondary);

// Waits up to timeoutMs for the next frame. Null if none came.
// Give every non-null record back with release().
const FrameRecord* next(uint32_t timeoutMs);
void release(const FrameRecord* record);

Stats stats();

}  // namespace capture
