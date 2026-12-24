// Capture core: puts the radio in promiscuous mode and queues every frame it hears.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace capture {

struct FrameRecord {
    int64_t timestampUs;  // time since boot
    uint16_t length;      // bytes in data[], without the FCS
    int8_t rssi;          // dBm
    uint8_t channel;      // channel the radio was on
    uint8_t data[];
};

struct Stats {
    uint32_t received;  // frames the radio handed us
    uint32_t dropped;   // frames lost because the queue was full
};

// Starts the radio, receive only. Returns false (and logs why) on failure.
bool begin();

bool setChannel(uint8_t channel);

// Waits up to timeoutMs for the next frame. Null if none came.
// Give every non-null record back with release().
const FrameRecord* next(uint32_t timeoutMs);
void release(const FrameRecord* record);

Stats stats();

}  // namespace capture
