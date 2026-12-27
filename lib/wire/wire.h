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

constexpr uint8_t kProtocolVersion = 5;

enum class Type : uint8_t {
    Hello = 1,  // version (1), device time us (8)
    Frame = 2,  // device time us (8), RSSI (1, signed), channel (1), rate (1), flags (1),
                // 802.11 frame without FCS
    Stats = 3,  // frames received (4), frames dropped (4), current channel or 0 while Wi-Fi is
                // off (1), advertisements received (4), advertisements dropped (4)
    Handshake = 4,  // a complete 4-way handshake was heard: BSSID (6), client (6)
    Advert = 5,     // Bluetooth LE: device time us (8), RSSI (1, signed), kind (1),
                    // address type (1), address (6), data (0 to 31)
    Spectrum = 6,   // nRF24L01+: device time us (8), how often it looked, or 0 if the module does
                    // not answer (2), then for each MHz from 2400 on: how often there was a
                    // signal (2)
    Sdr = 7,        // the ESP32's own radio as a receiver: device time us (8), first frequency
                    // in kHz (4), distance between two points in Hz (4), gain (1), snapshots (2),
                    // snapshots with a signal that was too strong (2), then for each point the
                    // average (1), then for each point the strongest (1). Both are half decibels
                    // below the largest possible value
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

constexpr size_t kMaxAdvertLen = 31;

struct Advert {
    uint64_t timeUs;      // when we were told about it
    int8_t rssi;          // dBm, 127 if unknown
    uint8_t kind;         // 0 can be connected to, 1 directed, 2 can be asked for more,
                          // 3 neither, 4 the answer to such a question
    uint8_t addressType;  // 0 public, 1 random
    uint8_t address[6];   // in the order in which it is written
    uint8_t length;       // bytes in data[]
    uint8_t data[kMaxAdvertLen];
};

constexpr size_t kAdvertHeaderLen = 17;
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
                   uint32_t advertsReceived, uint32_t advertsDropped, uint8_t* out,
                   size_t capacity);
size_t encodeHandshake(uint32_t sequence, const uint8_t* bssid, const uint8_t* station, uint8_t* out,
                       size_t capacity);
size_t encodeAdvert(uint32_t sequence, const Advert& advert, uint8_t* out, size_t capacity);
size_t encodeSpectrum(uint32_t sequence, uint64_t timeUs, uint16_t sweeps, const uint16_t* busy,
                      size_t channels, uint8_t* out, size_t capacity);

struct SdrHeader {
    uint64_t timeUs;
    uint32_t firstKhz, stepHz;
    uint8_t gain;
    uint16_t looks, clipped;
};
size_t encodeSdr(uint32_t sequence, const SdrHeader& header, const uint8_t* average,
                 const uint8_t* strongest, size_t points, uint8_t* out, size_t capacity);

}  // namespace wire
