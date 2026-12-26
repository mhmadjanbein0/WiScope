#include "nrf24.h"

namespace nrf24 {
namespace {

// Commands and registers of the nRF24L01+, from its product specification, chapters 8 and 9.
constexpr uint8_t kWrite = 0x20;  // added to the number of the register
constexpr uint8_t kFlushTx = 0xE1;
constexpr uint8_t kFlushRx = 0xE2;

enum Register : uint8_t {
    kConfig = 0x00,
    kAutoAck = 0x01,
    kPipes = 0x02,
    kRetransmit = 0x04,
    kChannel = 0x05,
    kSetup = 0x06,
    kPowerDetector = 0x09,
    kPipe0Length = 0x11,
    kDynamicLength = 0x1C,
    kFeatures = 0x1D,
};

// No interrupts, 2 bytes of CRC, power on, receive. The other direction would be bit 0 = 0.
constexpr uint8_t kReceive = 0x7F;
constexpr uint8_t kPowerDown = 0x7D;
constexpr uint8_t kSlowAndQuiet = 0x00;  // 1 Mbit/s: less than 1 MHz wide. Lowest TX power.

constexpr uint32_t kPowerUpUs = 5000;  // 4.5 ms with the slowest crystal
// The bit is valid 130 us + 40 us after the receiver was switched on.
constexpr uint32_t kLookUs = 175;

uint8_t read(Bus& bus, uint8_t reg) {
    uint8_t data[2] = {reg, 0};
    bus.transfer(data, sizeof(data));
    return data[1];
}

void write(Bus& bus, uint8_t reg, uint8_t value) {
    uint8_t data[2] = {static_cast<uint8_t>(kWrite | reg), value};
    bus.transfer(data, sizeof(data));
}

void command(Bus& bus, uint8_t code) { bus.transfer(&code, 1); }

// Without a chip the wire reads as all zeros or all ones, and neither passes.
bool ready(Bus& bus) {
    return read(bus, kConfig) == kReceive && read(bus, kAutoAck) == 0;
}

}  // namespace

bool begin(Bus& bus) {
    bus.setCe(false);
    // The chip keeps its settings when only the ESP32 restarts, so set all that matter.
    write(bus, kAutoAck, 0);
    write(bus, kRetransmit, 0);
    write(bus, kFeatures, 0);
    write(bus, kDynamicLength, 0);
    write(bus, kPipes, 1);
    write(bus, kPipe0Length, 32);
    write(bus, kSetup, kSlowAndQuiet);
    write(bus, kConfig, kReceive);
    command(bus, kFlushTx);
    command(bus, kFlushRx);
    bus.waitUs(kPowerUpUs);
    return ready(bus) && read(bus, kSetup) == kSlowAndQuiet;
}

bool sweep(Bus& bus, uint16_t (&busy)[kChannels]) {
    if (!ready(bus)) return false;
    bool heard[kChannels];
    for (uint8_t channel = 0; channel < kChannels; ++channel) {
        write(bus, kChannel, channel);
        bus.setCe(true);
        bus.waitUs(kLookUs);
        bus.setCe(false);  // this also freezes the bit
        heard[channel] = read(bus, kPowerDetector) & 1;
    }
    // Asked again, because a wire can come loose in between.
    if (!ready(bus) || read(bus, kChannel) != kChannels - 1) return false;
    for (size_t channel = 0; channel < kChannels; ++channel) busy[channel] += heard[channel];
    return true;
}

void end(Bus& bus) {
    bus.setCe(false);
    write(bus, kConfig, kPowerDown);
}

}  // namespace nrf24
