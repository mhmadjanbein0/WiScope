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
    TEST_ASSERT_TRUE(parse(beacon({61, 2, 9, 0}), f));
    TEST_ASSERT_EQUAL_UINT8(9, f.apChannel);
    TEST_ASSERT_TRUE(parse(beacon({61, 2, 9, 0, 3, 1, 6}), f));
    TEST_ASSERT_EQUAL_UINT8(6, f.apChannel);
}

static void test_40_mhz_side() {
    using ieee80211::Secondary;
    Frame f;
    TEST_ASSERT_TRUE(parse(beacon({3, 1, 8, 61, 2, 8, 0x05}), f));
    TEST_ASSERT_TRUE(f.secondary == Secondary::Above);
    TEST_ASSERT_TRUE(parse(beacon({3, 1, 8, 61, 2, 8, 0x07}), f));
    TEST_ASSERT_TRUE(f.secondary == Secondary::Below);
    TEST_ASSERT_TRUE(parse(beacon({3, 1, 8, 61, 2, 8, 0x01}), f));  // 40 MHz not allowed
    TEST_ASSERT_TRUE(f.secondary == Secondary::None);
    TEST_ASSERT_TRUE(parse(beacon({3, 1, 8}), f));
    TEST_ASSERT_TRUE(f.secondary == Secondary::None);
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

// Beacon whose capabilities have the privacy bit set, as every encrypted network does.
static ieee80211::Security securityOf(const Bytes& elements, bool privacy = true) {
    Bytes b = beacon(elements);
    if (privacy) b[34] |= 0x10;
    Frame f;
    TEST_ASSERT_TRUE(parse(b, f));
    return f.security;
}

static Bytes rsn(const Bytes& akms) {
    Bytes e = {48, static_cast<uint8_t>(14 + 4 * akms.size()), 1, 0, 0, 0x0f, 0xac, 4,
               1, 0, 0, 0x0f, 0xac, 4, static_cast<uint8_t>(akms.size()), 0};
    for (uint8_t akm : akms) {
        const uint8_t suite[] = {0, 0x0f, 0xac, akm};
        e.insert(e.end(), suite, suite + 4);
    }
    return e;
}

static void test_security() {
    using ieee80211::Security;
    TEST_ASSERT_TRUE(securityOf({0, 0}, false) == Security::Open);
    TEST_ASSERT_TRUE(securityOf({0, 0}) == Security::Wep);
    TEST_ASSERT_TRUE(securityOf(rsn({2})) == Security::Wpa2);
    TEST_ASSERT_TRUE(securityOf(rsn({8})) == Security::Wpa3);
    TEST_ASSERT_TRUE(securityOf(rsn({2, 8})) == Security::Wpa2Wpa3);
    TEST_ASSERT_TRUE(securityOf(rsn({1})) == Security::Enterprise);
    TEST_ASSERT_TRUE(securityOf(rsn({18})) == Security::Owe);
    const Bytes wpa = {221, 6, 0, 0x50, 0xf2, 1, 1, 0};
    TEST_ASSERT_TRUE(securityOf(wpa) == Security::Wpa);
    Bytes both = rsn({2});
    both.insert(both.end(), wpa.begin(), wpa.end());
    TEST_ASSERT_TRUE(securityOf(both) == Security::Wpa2);
    // Claims 255 ciphers in a short element.
    TEST_ASSERT_TRUE(securityOf({48, 8, 1, 0, 0, 0x0f, 0xac, 4, 255, 255}) == Security::Wpa2);
}

static Bytes eapolKey(bool fromAp, uint16_t info, uint8_t keyDataLen, bool qos) {
    Bytes b = fromAp ? header(qos ? 0x88 : 0x08, 0x02, kClient, kAp, kAp)
                     : header(qos ? 0x88 : 0x08, 0x01, kAp, kClient, kAp);
    if (qos) b.insert(b.end(), 2, 0);
    const uint8_t start[] = {0xaa, 0xaa, 3, 0, 0, 0, 0x88, 0x8e, 2, 3, 0,
                             static_cast<uint8_t>(95 + keyDataLen), 2,
                             static_cast<uint8_t>(info >> 8), static_cast<uint8_t>(info), 0, 16,
                             0, 0, 0, 0, 0, 0, 1, 5};
    b.insert(b.end(), start, start + sizeof(start));
    b.insert(b.end(), 80, 0);
    b.push_back(0);
    b.push_back(keyDataLen);
    b.insert(b.end(), keyDataLen, 0x30);
    return b;
}

static void test_handshake_messages() {
    const struct { bool fromAp; uint16_t info; uint8_t dataLen; uint8_t message; } cases[] = {
        {true, 0x008a, 0, 1}, {false, 0x010a, 22, 2}, {true, 0x13ca, 56, 3}, {false, 0x030a, 0, 4},
        {true, 0x1382, 40, 0}};  // the last one is a group key update
    for (const auto& c : cases) {
        for (int qos = 0; qos < 2; ++qos) {
            const Bytes b = eapolKey(c.fromAp, c.info, c.dataLen, qos != 0);
            Frame f;
            TEST_ASSERT_TRUE(parse(b, f));
            TEST_ASSERT_EQUAL_UINT8(c.message, f.handshakeMessage);
            if (c.message != 0) TEST_ASSERT_EQUAL_UINT32(0x105, static_cast<uint32_t>(f.replayCounter));
            TEST_ASSERT_EQUAL_MEMORY(kClient, f.station, 6);
        }
    }
    const Bytes full = eapolKey(true, 0x008a, 0, true);
    for (size_t n = 24; n < full.size(); ++n) {
        const Bytes cut(full.begin(), full.begin() + n);
        Frame f;
        TEST_ASSERT_TRUE(parse(cut, f));
        TEST_ASSERT_EQUAL_UINT8(0, f.handshakeMessage);
    }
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
    RUN_TEST(test_40_mhz_side);
    RUN_TEST(test_bssid_follows_direction);
    RUN_TEST(test_ack_has_no_transmitter);
    RUN_TEST(test_security);
    RUN_TEST(test_handshake_messages);
    RUN_TEST(test_truncated_frames_are_safe);
    RUN_TEST(test_unknown_version_is_rejected);
    return UNITY_END();
}
