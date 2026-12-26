// The nRF24L01+ as a second radio that only measures: how often is each MHz of the 2.4 GHz
// band in use? It hears any strong signal, not only Wi-Fi.
//
// The chip has no signal meter. It has one bit, "stronger than about -64 dBm right now". One
// look says little, but the share of many looks in which the bit was set tells how busy the
// frequency is. An amplifier in front of the chip makes it react to weaker signals.
//
// This driver never transmits: the chip is always in receive mode, and the automatic
// acknowledgement, which would make it answer, is switched off and checked.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace nrf24 {

constexpr uint16_t kFirstMhz = 2400;
constexpr size_t kChannels = 84;  // one per MHz, 2400 to 2483. The chip goes on to 2525.

// What the driver needs from the hardware. The tests put a pretend chip behind it.
class Bus {
  public:
    // Sends the bytes over SPI, with CSN low, and replaces them with the answer.
    virtual void transfer(uint8_t* data, size_t length) = 0;
    virtual void setCe(bool high) = 0;  // high: the receiver is on
    virtual void waitUs(uint32_t us) = 0;

  protected:
    ~Bus() = default;
};

// Sets the chip up. False if it does not answer as it should: missing, or a loose wire.
bool begin(Bus& bus);

// Looks once at every channel, and adds 1 to busy[channel] where there was a signal. False if
// the chip did not answer. Then `busy` is unchanged.
bool sweep(Bus& bus, uint16_t (&busy)[kChannels]);

// Switches the radio off. begin() starts it again.
void end(Bus& bus);

}  // namespace nrf24
