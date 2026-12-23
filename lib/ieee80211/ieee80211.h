// 802.11 MAC frame parser.
//
// Plain C++ with no ESP32 headers, so the same code runs on the board and in
// the tests on a PC. Every byte it reads came from an unknown radio, so each
// read is checked against the length first.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace ieee80211 {

enum class FrameType : uint8_t { Management = 0, Control = 1, Data = 2, Extension = 3 };

constexpr uint8_t kSubtypeProbeResponse = 5;
constexpr uint8_t kSubtypeBeacon = 8;
constexpr size_t kMaxSsidLen = 32;

struct Frame {
    FrameType type;
    uint8_t subtype;
    bool toDs;       // client -> AP
    bool fromDs;     // AP -> client
    bool retry;
    bool isProtected;  // body is encrypted

    // Pointers into the buffer given to parse(); null when the frame has no such field.
    const uint8_t* receiver;     // addr1
    const uint8_t* transmitter;  // addr2 (ACK and CTS do not carry one)
    const uint8_t* bssid;

    // Beacons and probe responses only.
    bool hasSsid;
    char ssid[kMaxSsidLen + 1];  // printable text; other bytes become '?'
    bool hiddenSsid;
    uint8_t apChannel;  // channel the AP says it is on, 0 = not given
};

// Parses a frame that starts at Frame Control and has no FCS at the end.
// Returns false if it is too short or malformed.
bool parse(const uint8_t* data, size_t len, Frame& out);

const char* subtypeName(FrameType type, uint8_t subtype);

// Writes "aa:bb:cc:dd:ee:ff", or "-" for a null address.
void formatMac(const uint8_t* mac, char (&out)[18]);

}  // namespace ieee80211
