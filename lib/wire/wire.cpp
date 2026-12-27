#include "wire.h"

namespace wire {
namespace {

// Standard CRC-32 (as in zlib), four bits at a time.
uint32_t crcUpdate(uint32_t crc, uint8_t byte) {
    static const uint32_t kTable[16] = {
        0x00000000, 0x1db71064, 0x3b6e20c8, 0x26d930ac, 0x76dc4190, 0x6b6b51f4,
        0x4db26158, 0x5005713c, 0xedb88320, 0xf00f9344, 0xd6d6a3e8, 0xcb61b38c,
        0x9b64c2b0, 0x86d3d2d4, 0xa00ae278, 0xbdbdf21c};
    crc ^= byte;
    crc = (crc >> 4) ^ kTable[crc & 0x0f];
    return (crc >> 4) ^ kTable[crc & 0x0f];
}

// Builds one packet. `out` must hold the worst case, which packetLimit() gives.
class Writer {
public:
    Writer(Type type, uint32_t sequence, uint8_t* out) : out_(out) {
        out_[0] = 0;
        u8(static_cast<uint8_t>(type));
        u32(sequence);
    }
    void u8(uint8_t byte) {
        crc_ = crcUpdate(crc_, byte);
        cobs(byte);
    }
    void u16(uint16_t v) {
        u8(static_cast<uint8_t>(v));
        u8(static_cast<uint8_t>(v >> 8));
    }
    void u32(uint32_t v) {
        for (int i = 0; i < 4; ++i) u8(static_cast<uint8_t>(v >> (8 * i)));
    }
    void u64(uint64_t v) {
        u32(static_cast<uint32_t>(v));
        u32(static_cast<uint32_t>(v >> 32));
    }
    size_t finish() {
        const uint32_t crc = ~crc_;
        for (int i = 0; i < 4; ++i) cobs(static_cast<uint8_t>(crc >> (8 * i)));
        out_[codeAt_] = code_;
        out_[pos_++] = 0;
        return pos_;
    }

private:
    // Each block starts with a code: the distance to the next zero byte.
    void cobs(uint8_t byte) {
        if (byte != 0) {
            out_[pos_++] = byte;
            if (++code_ != 0xff) return;
        }
        out_[codeAt_] = code_;
        codeAt_ = pos_++;
        code_ = 1;
    }

    uint8_t* out_;
    size_t codeAt_ = 1;
    size_t pos_ = 2;
    uint8_t code_ = 1;
    uint32_t crc_ = 0xffffffff;
};

size_t packetLimit(size_t payload) {
    const size_t message = 1 + 4 + payload + 4;
    return message + message / 254 + 1 + 2;
}

}  // namespace

size_t encodeHello(uint32_t sequence, uint64_t timeUs, uint8_t* out, size_t capacity) {
    if (capacity < packetLimit(9)) return 0;
    Writer w(Type::Hello, sequence, out);
    w.u8(kProtocolVersion);
    w.u64(timeUs);
    return w.finish();
}

size_t encodeFrame(uint32_t sequence, const RadioInfo& radio, const uint8_t* frame, size_t length,
                   uint8_t* out, size_t capacity) {
    if (length > kMaxFrameLen || capacity < packetLimit(kFrameHeaderLen + length)) return 0;
    Writer w(Type::Frame, sequence, out);
    w.u64(radio.timeUs);
    w.u8(static_cast<uint8_t>(radio.rssi));
    w.u8(radio.channel);
    w.u8(radio.rate);
    w.u8(radio.flags);
    for (size_t i = 0; i < length; ++i) w.u8(frame[i]);
    return w.finish();
}

size_t encodeStats(uint32_t sequence, uint32_t received, uint32_t dropped, uint8_t channel,
                   uint32_t advertsReceived, uint32_t advertsDropped, uint8_t* out,
                   size_t capacity) {
    if (capacity < packetLimit(17)) return 0;
    Writer w(Type::Stats, sequence, out);
    w.u32(received);
    w.u32(dropped);
    w.u8(channel);
    w.u32(advertsReceived);
    w.u32(advertsDropped);
    return w.finish();
}

size_t encodeHandshake(uint32_t sequence, const uint8_t* bssid, const uint8_t* station, uint8_t* out,
                       size_t capacity) {
    if (capacity < packetLimit(12)) return 0;
    Writer w(Type::Handshake, sequence, out);
    for (int i = 0; i < 6; ++i) w.u8(bssid[i]);
    for (int i = 0; i < 6; ++i) w.u8(station[i]);
    return w.finish();
}

size_t encodeAdvert(uint32_t sequence, const Advert& advert, uint8_t* out, size_t capacity) {
    if (advert.length > kMaxAdvertLen || capacity < packetLimit(kAdvertHeaderLen + advert.length)) {
        return 0;
    }
    Writer w(Type::Advert, sequence, out);
    w.u64(advert.timeUs);
    w.u8(static_cast<uint8_t>(advert.rssi));
    w.u8(advert.kind);
    w.u8(advert.addressType);
    for (int i = 0; i < 6; ++i) w.u8(advert.address[i]);
    for (size_t i = 0; i < advert.length; ++i) w.u8(advert.data[i]);
    return w.finish();
}

size_t encodeSpectrum(uint32_t sequence, uint64_t timeUs, uint16_t sweeps, const uint16_t* busy,
                      size_t channels, uint8_t* out, size_t capacity) {
    if (capacity < packetLimit(10 + 2 * channels)) return 0;
    Writer w(Type::Spectrum, sequence, out);
    w.u64(timeUs);
    w.u16(sweeps);
    for (size_t i = 0; i < channels; ++i) w.u16(busy[i]);
    return w.finish();
}

size_t encodeSdr(uint32_t sequence, const SdrHeader& header, const uint8_t* average,
                 const uint8_t* strongest, size_t points, uint8_t* out, size_t capacity) {
    if (capacity < packetLimit(21 + 2 * points)) return 0;
    Writer w(Type::Sdr, sequence, out);
    w.u64(header.timeUs);
    w.u32(header.firstKhz);
    w.u32(header.stepHz);
    w.u8(header.gain);
    w.u16(header.looks);
    w.u16(header.clipped);
    for (size_t i = 0; i < points; ++i) w.u8(average[i]);
    for (size_t i = 0; i < points; ++i) w.u8(strongest[i]);
    return w.finish();
}

}  // namespace wire
