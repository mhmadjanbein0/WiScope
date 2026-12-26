// The driver against a pretend nRF24L01+, which also watches that nothing could transmit.
#include <string.h>
#include <unity.h>

#include <initializer_list>

#include "nrf24.h"

class PretendChip : public nrf24::Bus {
  public:
    uint8_t registers[32];
    bool present = true, ce = false, transmitted = false;
    uint32_t onUs = 0, looks = 0, shortestLookUs = 0xFFFFFFFF, sleptUs = 0;
    uint8_t absent = 0;      // what the wire reads without a chip
    int failsAtChannel = -1;  // the wire comes loose here

    PretendChip() {
        memset(registers, 0, sizeof(registers));
        // As after switching on, and worse: another program left it as a transmitter.
        registers[0x00] = 0x0A;
        registers[0x01] = 0x3F;
        registers[0x04] = 0xFF;
        registers[0x06] = 0x0F;
        registers[0x1C] = 0x3F;
        registers[0x1D] = 0x07;
    }
    bool signalAt(uint8_t channel) const { return channel >= 26 && channel <= 48; }

    void transfer(uint8_t* data, size_t length) override {
        if (!present) {
            memset(data, absent, length);
            return;
        }
        const uint8_t code = data[0];
        TEST_ASSERT_FALSE_MESSAGE(code == 0xA0 || code == 0xB0, "data to send was written");
        if (length == 2 && code < 0x20) {
            data[1] = code == 0x09 ? latched_ : registers[code];
        } else if (length == 2 && code < 0x40) {
            const uint8_t reg = code & 0x1F;
            TEST_ASSERT_FALSE_MESSAGE(reg == 0x05 && ce, "channel changed while receiving");
            registers[reg] = data[1];
            if (reg == 0x05 && data[1] == failsAtChannel) present = false;
        }
        data[0] = 0x0E;  // status
    }
    void setCe(bool high) override {
        if (high && !ce) {
            const bool receiving = (registers[0] & 3) == 3;
            if (present && (!receiving || registers[1] != 0)) transmitted = true;
            onUs = 0;
        } else if (!high && ce) {
            looks++;
            if (onUs < shortestLookUs) shortestLookUs = onUs;
            latched_ = onUs >= 170 && signalAt(registers[5]);
        }
        ce = high;
    }
    void waitUs(uint32_t us) override { (ce ? onUs : sleptUs) += us; }

  private:
    uint8_t latched_ = 0;
};

void setUp() {}
void tearDown() {}

static void test_finds_the_busy_part_of_the_band() {
    PretendChip chip;
    uint16_t busy[nrf24::kChannels] = {};
    TEST_ASSERT_TRUE(nrf24::begin(chip));
    TEST_ASSERT_TRUE(chip.sleptUs >= 4500);  // the crystal needs this time
    for (int i = 0; i < 3; ++i) TEST_ASSERT_TRUE(nrf24::sweep(chip, busy));
    for (size_t c = 0; c < nrf24::kChannels; ++c) {
        TEST_ASSERT_EQUAL_UINT16(chip.signalAt(c) ? 3 : 0, busy[c]);
    }
    TEST_ASSERT_EQUAL_UINT32(3 * nrf24::kChannels, chip.looks);
    TEST_ASSERT_TRUE(chip.shortestLookUs >= 170);
    TEST_ASSERT_FALSE(chip.ce);
}

static void test_can_never_transmit() {
    PretendChip chip;
    uint16_t busy[nrf24::kChannels] = {};
    TEST_ASSERT_FALSE(nrf24::sweep(chip, busy));  // not set up yet: must not switch it on
    TEST_ASSERT_EQUAL_UINT32(0, chip.looks);
    TEST_ASSERT_TRUE(nrf24::begin(chip));
    TEST_ASSERT_TRUE(nrf24::sweep(chip, busy));
    TEST_ASSERT_FALSE(chip.transmitted);
    TEST_ASSERT_EQUAL_HEX8(0, chip.registers[0x01]);  // no automatic answers
    TEST_ASSERT_EQUAL_HEX8(0, chip.registers[0x1D]);
    chip.registers[0x01] = 0x3F;  // the chip lost power for a moment and is back at its defaults
    TEST_ASSERT_FALSE(nrf24::sweep(chip, busy));
    TEST_ASSERT_FALSE(chip.transmitted);
}

static void test_a_missing_chip_is_noticed() {
    for (int absent : {0x00, 0xFF}) {
        PretendChip chip;
        chip.present = false;
        chip.absent = absent;
        uint16_t busy[nrf24::kChannels] = {};
        TEST_ASSERT_FALSE(nrf24::begin(chip));
        TEST_ASSERT_FALSE(nrf24::sweep(chip, busy));
    }
}

static void test_a_loose_wire_spoils_no_numbers() {
    PretendChip chip;
    chip.absent = 0xFF;  // would read as "busy" everywhere
    uint16_t busy[nrf24::kChannels] = {};
    TEST_ASSERT_TRUE(nrf24::begin(chip));
    chip.failsAtChannel = 40;
    TEST_ASSERT_FALSE(nrf24::sweep(chip, busy));
    for (uint16_t count : busy) TEST_ASSERT_EQUAL_UINT16(0, count);
    TEST_ASSERT_FALSE(chip.ce);
    chip.present = true;  // connected again
    chip.failsAtChannel = -1;
    TEST_ASSERT_TRUE(nrf24::begin(chip));
    TEST_ASSERT_TRUE(nrf24::sweep(chip, busy));
}

static void test_end_switches_the_radio_off() {
    PretendChip chip;
    uint16_t busy[nrf24::kChannels] = {};
    TEST_ASSERT_TRUE(nrf24::begin(chip));
    nrf24::end(chip);
    TEST_ASSERT_FALSE(chip.registers[0] & 2);
    TEST_ASSERT_FALSE(nrf24::sweep(chip, busy));
    TEST_ASSERT_TRUE(nrf24::begin(chip));
}

int main() {
    UNITY_BEGIN();
    RUN_TEST(test_finds_the_busy_part_of_the_band);
    RUN_TEST(test_can_never_transmit);
    RUN_TEST(test_a_missing_chip_is_noticed);
    RUN_TEST(test_a_loose_wire_spoils_no_numbers);
    RUN_TEST(test_end_switches_the_radio_off);
    return UNITY_END();
}
