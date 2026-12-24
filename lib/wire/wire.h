// Binary packets from the ESP32 to the capture program on the computer.
//
//   packet  = 0x00, COBS(message), 0x00
//   message = type (1), sequence (4), payload, CRC-32 of all of that (4)
//
// COBS rewrites the message so that it contains no zero byte, which makes 0x00 a
// certain packet boundary. After a lost byte the reader skips to the next one. The
// CRC catches damaged packets. Numbers are little-endian. tools/wiscope.py is the reader.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace wire {

constexpr uint8_t kProtocolVersion = 2;

enum class Type : uint8_t {
    Hello = 1,  // version (1), device time us (8)
    Frame = 2,  // device time us (8), RSSI (1, signed), channel (1), rate (1), flags (1),
                // 802.11 frame without FCS
    Stats = 3,  // frames received (4), frames dropped (4), current channel (1)
    Handshake = 4,  // a complete 4-way handshake was heard: BSSID (6), client (6)
};

// How a frame was sent. With its length, this gives the time it took on the air.
enum RadioFlags : uint8_t {
    kHt = 1,             // 802.11n: `rate` is the MCS number
    k40Mhz = 2,          // HT only
    kShortGuard = 4,     // HT only
    kShortPreamble = 8,  // 802.11b only
};

struct RadioInfo {
    uint64_t timeUs;  // when the frame began
    int8_t rssi;      // dBm
    uint8_t channel;
    uint8_t rate;     // in units of 500 kbit/s, or the MCS. 0 without kHt: unknown
    uint8_t flags;    // RadioFlags
};

constexpr size_t kFrameHeaderLen = 12;
constexpr size_t kMaxFrameLen = 4095;  // the radio reports lengths in 12 bits
constexpr size_t kMaxMessageLen = 1 + 4 + kFrameHeaderLen + kMaxFrameLen + 4;
// COBS adds one byte, plus one per 254; then the two zero bytes around the packet.
constexpr size_t kMaxPacketLen = kMaxMessageLen + kMaxMessageLen / 254 + 1 + 2;

// Each returns the packet length, or 0 if it does not fit in `capacity`.
size_t encodeHello(uint32_t sequence, uint64_t timeUs, uint8_t* out, size_t capacity);
size_t encodeFrame(uint32_t sequence, const RadioInfo& radio, const uint8_t* frame, size_t length,
                   uint8_t* out, size_t capacity);
size_t encodeStats(uint32_t sequence, uint32_t received, uint32_t dropped, uint8_t channel,
                   uint8_t* out, size_t capacity);
size_t encodeHandshake(uint32_t sequence, const uint8_t* bssid, const uint8_t* station, uint8_t* out,
                       size_t capacity);

}  // namespace wire
