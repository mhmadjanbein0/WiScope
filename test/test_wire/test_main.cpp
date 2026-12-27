// tools/test_wiscope.py reads the same .inc files, so the C++ writer and the Python
// reader are held to the same bytes.
#include <string.h>
#include <unity.h>

#include <vector>

#include "wire.h"

void setUp() {}
void tearDown() {}

static void test_known_packet() {
    const uint8_t frame[] = {0xd4, 0x00, 0x00, 0x00, 1, 2, 3, 4, 5, 6};
    const uint8_t expected[] = {
#include "golden_packet.inc"
    };
    uint8_t out[64];
    const size_t n = wire::encodeFrame(7, {1000000, -42, 6, 48, wire::kShortPreamble}, frame,
                                       sizeof(frame), out, sizeof(out));
    TEST_ASSERT_EQUAL_UINT32(sizeof(expected), n);
    TEST_ASSERT_EQUAL_HEX8_ARRAY(expected, out, n);
}

static wire::Advert advert() {
    wire::Advert a = {1000000, -70, 3, 1, {0xc0, 1, 2, 3, 4, 5}, 12, {2, 1, 6, 8, 9}};
    memcpy(a.data + 5, "WiScope", 7);
    return a;
}

static void test_known_advertisement() {
    const uint8_t expected[] = {
#include "golden_advert.inc"
    };
    uint8_t out[64];
    const size_t n = wire::encodeAdvert(8, advert(), out, sizeof(out));
    TEST_ASSERT_EQUAL_UINT32(sizeof(expected), n);
    TEST_ASSERT_EQUAL_HEX8_ARRAY(expected, out, n);
}

static void test_known_spectrum() {
    const uint16_t busy[] = {0, 1, 54, 300};
    const uint8_t expected[] = {
#include "golden_spectrum.inc"
    };
    uint8_t out[64];
    const size_t n = wire::encodeSpectrum(9, 1000000, 54, busy, 4, out, sizeof(out));
    TEST_ASSERT_EQUAL_UINT32(sizeof(expected), n);
    TEST_ASSERT_EQUAL_HEX8_ARRAY(expected, out, n);
}

static void test_known_sdr() {
    const uint8_t average[] = {255, 130, 0}, strongest[] = {200, 90, 0};
    const uint8_t expected[] = {
#include "golden_sdr.inc"
    };
    uint8_t out[64];
    const size_t n = wire::encodeSdr(10, {1000000, 2402000, 156250, 20, 12, 1}, average, strongest,
                                     3, out, sizeof(out));
    TEST_ASSERT_EQUAL_UINT32(sizeof(expected), n);
    TEST_ASSERT_EQUAL_HEX8_ARRAY(expected, out, n);
}

// All lengths, worst case for COBS (no zeros): fits the promised size, and no zero
// byte appears except at the two ends.
static void test_every_length_fits_and_has_no_inner_zero() {
    std::vector<uint8_t> frame(wire::kMaxFrameLen, 0x55), out(wire::kMaxPacketLen + 1);
    for (size_t len = 0; len <= wire::kMaxFrameLen; ++len) {
        out[wire::kMaxPacketLen] = 0xa5;
        const size_t n = wire::encodeFrame(0x11111111, {0x1111111111111111ull, -1, 1, 1, 1},
                                           frame.data(), len, out.data(), wire::kMaxPacketLen);
        TEST_ASSERT_TRUE(n > 0 && n <= wire::kMaxPacketLen);
        TEST_ASSERT_EQUAL_HEX8(0xa5, out[wire::kMaxPacketLen]);
        TEST_ASSERT_EQUAL_HEX8(0, out[0]);
        TEST_ASSERT_TRUE(memchr(out.data() + 1, 0, n - 1) == out.data() + n - 1);
    }
}

static void test_refuses_what_does_not_fit() {
    uint8_t frame[100] = {0}, out[32];
    TEST_ASSERT_EQUAL_UINT32(0, wire::encodeFrame(0, {0, 0, 1, 0, 0}, frame, 100, out, sizeof(out)));
    TEST_ASSERT_EQUAL_UINT32(0, wire::encodeHello(0, 0, out, 5));
    TEST_ASSERT_EQUAL_UINT32(0, wire::encodeAdvert(0, advert(), out, sizeof(out)));
    const uint16_t busy[84] = {0};
    TEST_ASSERT_EQUAL_UINT32(0, wire::encodeSpectrum(0, 0, 0, busy, 84, out, sizeof(out)));
    TEST_ASSERT_EQUAL_UINT32(0, wire::encodeSdr(0, {0, 0, 0, 0, 0, 0}, frame, frame, 3, out, sizeof(out)));
    wire::Advert tooLong = advert();
    tooLong.length = wire::kMaxAdvertLen + 1;
    uint8_t large[100];
    TEST_ASSERT_EQUAL_UINT32(0, wire::encodeAdvert(0, tooLong, large, sizeof(large)));
}

int main() {
    UNITY_BEGIN();
    RUN_TEST(test_known_packet);
    RUN_TEST(test_known_advertisement);
    RUN_TEST(test_known_spectrum);
    RUN_TEST(test_known_sdr);
    RUN_TEST(test_every_length_fits_and_has_no_inner_zero);
    RUN_TEST(test_refuses_what_does_not_fit);
    return UNITY_END();
}
