// Frames here are written by hand from the 802.11 layout, not recorded from the air.
#include <string.h>
#include <unity.h>

#include <vector>

#include "ieee80211.h"

using ieee80211::Frame;
using ieee80211::FrameType;
typedef std::vector<uint8_t> Bytes;

static const uint8_t kAp[6] = {0x02, 0xaa, 0xaa, 0xaa, 0xaa, 0x01};
static const uint8_t kClient[6] = {0x02, 0xbb, 0xbb, 0xbb, 0xbb, 0x02};
static const uint8_t kBroadcast[6] = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff};

void setUp() {}
void tearDown() {}

static void append(Bytes& out, const uint8_t* mac) { out.insert(out.end(), mac, mac + 6); }

static Bytes header(uint8_t fc0, uint8_t fc1, const uint8_t* a1, const uint8_t* a2,
                    const uint8_t* a3) {
    Bytes f = {fc0, fc1, 0, 0};
    append(f, a1);
    append(f, a2);
    append(f, a3);
    f.push_back(0);
    f.push_back(0);
    return f;
}

static Bytes beacon(const Bytes& elements) {
    Bytes f = header(0x80, 0x00, kBroadcast, kAp, kAp);
    f.insert(f.end(), 12, 0);
    f.insert(f.end(), elements.begin(), elements.end());
    return f;
}

static bool parse(const Bytes& b, Frame& f) { return ieee80211::parse(b.data(), b.size(), f); }

static void test_beacon() {
    const Bytes b = beacon({0, 3, 'L', 'a', 'b', 3, 1, 6});
    Frame f;
    TEST_ASSERT_TRUE(parse(b, f));
    TEST_ASSERT_TRUE(f.type == FrameType::Management);
    TEST_ASSERT_EQUAL_STRING("beacon", ieee80211::subtypeName(f.type, f.subtype));
    TEST_ASSERT_EQUAL_STRING("Lab", f.ssid);
    TEST_ASSERT_FALSE(f.hiddenSsid);
    TEST_ASSERT_EQUAL_UINT8(6, f.apChannel);
    TEST_ASSERT_EQUAL_MEMORY(kAp, f.bssid, 6);
}

static void test_hidden_ssid() {
    Frame f;
    TEST_ASSERT_TRUE(parse(beacon({0, 0}), f));
    TEST_ASSERT_TRUE(f.hiddenSsid);
    TEST_ASSERT_TRUE(parse(beacon({0, 4, 0, 0, 0, 0}), f));
    TEST_ASSERT_TRUE(f.hiddenSsid);
    TEST_ASSERT_EQUAL_STRING("", f.ssid);
}

static void test_ssid_escape_codes_are_replaced() {
    Frame f;
    TEST_ASSERT_TRUE(parse(beacon({0, 4, 0x1b, '[', '2', 'J'}), f));
    TEST_ASSERT_EQUAL_STRING("?[2J", f.ssid);
}

static void test_longest_ssid_fits_and_longer_is_ignored() {
    Bytes e = {0, 32};
    e.insert(e.end(), 32, 'x');
    Frame f;
    TEST_ASSERT_TRUE(parse(beacon(e), f));
    TEST_ASSERT_EQUAL_size_t(32, strlen(f.ssid));
    e = {0, 33};
    e.insert(e.end(), 33, 'x');
    TEST_ASSERT_TRUE(parse(beacon(e), f));
    TEST_ASSERT_FALSE(f.hasSsid);
}

static void test_element_longer_than_frame_is_ignored() {
    Frame f;
    TEST_ASSERT_TRUE(parse(beacon({3, 1, 11, 0, 20, 'a'}), f));
    TEST_ASSERT_FALSE(f.hasSsid);
    TEST_ASSERT_EQUAL_UINT8(11, f.apChannel);
}

static void test_ds_channel_wins_over_ht_operation() {
    Frame f;
    TEST_ASSERT_TRUE(parse(beacon({61, 1, 9}), f));
    TEST_ASSERT_EQUAL_UINT8(9, f.apChannel);
    TEST_ASSERT_TRUE(parse(beacon({61, 1, 9, 3, 1, 6}), f));
    TEST_ASSERT_EQUAL_UINT8(6, f.apChannel);
}

static void test_bssid_follows_direction() {
    Frame f;
    const Bytes up = header(0x88, 0x41, kAp, kClient, kBroadcast);  // QoS data, to AP, encrypted
    TEST_ASSERT_TRUE(parse(up, f));
    TEST_ASSERT_TRUE(f.type == FrameType::Data);
    TEST_ASSERT_TRUE(f.isProtected);
    TEST_ASSERT_EQUAL_MEMORY(kAp, f.bssid, 6);
    TEST_ASSERT_EQUAL_MEMORY(kClient, f.transmitter, 6);
    const Bytes down = header(0x08, 0x02, kClient, kAp, kBroadcast);
    TEST_ASSERT_TRUE(parse(down, f));
    TEST_ASSERT_EQUAL_MEMORY(kAp, f.bssid, 6);
    const Bytes wds = header(0x08, 0x03, kClient, kAp, kBroadcast);
    TEST_ASSERT_TRUE(parse(wds, f));
    TEST_ASSERT_NULL(f.bssid);
}

static void test_ack_has_no_transmitter() {
    Bytes ack = {0xd4, 0, 0, 0};
    append(ack, kClient);
    Frame f;
    TEST_ASSERT_TRUE(parse(ack, f));
    TEST_ASSERT_NULL(f.transmitter);
    TEST_ASSERT_EQUAL_MEMORY(kClient, f.receiver, 6);
    char text[18];
    ieee80211::formatMac(f.transmitter, text);
    TEST_ASSERT_EQUAL_STRING("-", text);
    ieee80211::formatMac(f.receiver, text);
    TEST_ASSERT_EQUAL_STRING("02:bb:bb:bb:bb:02", text);
}

// Every possible truncation, each in its own exact-size buffer.
static void test_truncated_frames_are_safe() {
    const Bytes full = beacon({0, 3, 'L', 'a', 'b', 3, 1, 6});
    for (size_t n = 0; n < full.size(); ++n) {
        const Bytes cut(full.begin(), full.begin() + n);
        Frame f;
        TEST_ASSERT_EQUAL(n >= 36, parse(cut, f));
    }
    Bytes rts = {0xb4, 0, 0, 0};
    append(rts, kAp);
    Frame f;
    TEST_ASSERT_FALSE(parse(rts, f));
}

static void test_unknown_version_is_rejected() {
    Bytes b = beacon({0, 0});
    b[0] |= 0x01;
    Frame f;
    TEST_ASSERT_FALSE(parse(b, f));
}

int main() {
    UNITY_BEGIN();
    RUN_TEST(test_beacon);
    RUN_TEST(test_hidden_ssid);
    RUN_TEST(test_ssid_escape_codes_are_replaced);
    RUN_TEST(test_longest_ssid_fits_and_longer_is_ignored);
    RUN_TEST(test_element_longer_than_frame_is_ignored);
    RUN_TEST(test_ds_channel_wins_over_ht_operation);
    RUN_TEST(test_bssid_follows_direction);
    RUN_TEST(test_ack_has_no_transmitter);
    RUN_TEST(test_truncated_frames_are_safe);
    RUN_TEST(test_unknown_version_is_rejected);
    return UNITY_END();
}
