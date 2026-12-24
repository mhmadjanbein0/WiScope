#include <string.h>
#include <unity.h>

#include "discovery.h"

using discovery::Table;
using ieee80211::Frame;
using ieee80211::FrameType;

static uint8_t ap1[6] = {2, 0, 0, 0, 0, 1};
static uint8_t ap2[6] = {2, 0, 0, 0, 0, 2};
static uint8_t phone[6] = {2, 0, 0, 0, 1, 1};

void setUp() {}
void tearDown() {}

static Frame beacon(const uint8_t* bssid, const char* ssid, uint8_t channel) {
    Frame f = {};
    f.type = FrameType::Management;
    f.subtype = ieee80211::kSubtypeBeacon;
    f.bssid = bssid;
    f.hasSsid = true;
    f.hiddenSsid = ssid[0] == '\0';
    strcpy(f.ssid, ssid);
    f.apChannel = channel;
    f.security = ieee80211::Security::Wpa2;
    return f;
}

static Frame data(const uint8_t* bssid, const uint8_t* station, uint8_t message = 0,
                  uint64_t counter = 0) {
    Frame f = {};
    f.type = FrameType::Data;
    f.bssid = bssid;
    f.station = station;
    f.handshakeMessage = message;
    f.replayCounter = counter;
    return f;
}

static void test_networks() {
    Table t;
    t.observe(beacon(ap1, "Lab", 6), -40, 5, 100);
    t.observe(beacon(ap1, "", 6), -50, 7, 200);
    t.observe(beacon(ap2, "", 0), -60, 11, 300);
    TEST_ASSERT_EQUAL_UINT32(2, t.accessPointCount());
    TEST_ASSERT_EQUAL_STRING("Lab", t.accessPoint(0).ssid);  // name kept
    TEST_ASSERT_EQUAL_UINT8(6, t.accessPoint(0).channel);
    TEST_ASSERT_EQUAL_INT8(-50, t.accessPoint(0).rssi);
    TEST_ASSERT_EQUAL_UINT8(11, t.accessPoint(1).channel);
}

static void test_width_follows_the_strongest_40_mhz_network() {
    using ieee80211::Secondary;
    Table t;
    Frame above = beacon(ap1, "A", 8), below = beacon(ap2, "B", 8);
    TEST_ASSERT_TRUE(t.secondaryFor(8) == Secondary::None);
    above.secondary = Secondary::Above;
    below.secondary = Secondary::Below;
    t.observe(above, -80, 8, 100);
    TEST_ASSERT_TRUE(t.secondaryFor(8) == Secondary::Above);
    TEST_ASSERT_TRUE(t.secondaryFor(7) == Secondary::None);
    t.observe(below, -40, 8, 200);
    TEST_ASSERT_TRUE(t.secondaryFor(8) == Secondary::Below);

    Table edge;  // a beacon that claims a half outside channels 1-13
    Frame high = beacon(ap1, "A", 10), low = beacon(ap2, "B", 4);
    high.secondary = Secondary::Above;
    low.secondary = Secondary::Below;
    edge.observe(high, -40, 10, 100);
    edge.observe(low, -40, 4, 100);
    TEST_ASSERT_TRUE(edge.secondaryFor(10) == Secondary::None);
    TEST_ASSERT_TRUE(edge.secondaryFor(4) == Secondary::None);
}

static void test_client_follows_its_network() {
    Table t;
    t.observe(data(ap1, phone), -40, 6, 100);
    t.observe(data(ap2, phone), -40, 6, 200);
    TEST_ASSERT_EQUAL_UINT32(1, t.clientCount());
    TEST_ASSERT_EQUAL_MEMORY(ap2, t.client(0).bssid, 6);
    TEST_ASSERT_FALSE(t.observe(data(ap1, nullptr), -40, 6, 300));  // group traffic
    TEST_ASSERT_EQUAL_UINT32(1, t.clientCount());
}

static void test_full_table_replaces_the_longest_silent() {
    Table t;
    uint8_t mac[6] = {2, 0, 0, 9, 0, 0};
    for (size_t i = 0; i < Table::kMaxClients; ++i) {
        mac[5] = static_cast<uint8_t>(i);
        t.observe(data(ap1, mac), -40, 6, 100 + i);
    }
    mac[5] = 0;
    t.observe(data(ap1, mac), -40, 6, 1000);  // client 0 speaks again; client 1 is now oldest
    t.observe(data(ap1, phone), -40, 6, 1001);
    TEST_ASSERT_EQUAL_UINT32(Table::kMaxClients, t.clientCount());
    TEST_ASSERT_EQUAL_MEMORY(mac, t.client(0).mac, 6);
    TEST_ASSERT_EQUAL_MEMORY(phone, t.client(1).mac, 6);
}

static bool play(Table& t, uint8_t message, uint64_t counter, const uint8_t* bssid = ap1) {
    return t.observe(data(bssid, phone, message, counter), -40, 6, 100);
}

static void test_handshake() {
    Table t;
    TEST_ASSERT_FALSE(play(t, 1, 1));
    TEST_ASSERT_FALSE(play(t, 2, 1));
    TEST_ASSERT_FALSE(play(t, 3, 2));
    TEST_ASSERT_TRUE(play(t, 4, 2));
    TEST_ASSERT_FALSE(play(t, 4, 2));  // a repeat is not a second handshake
}

static void test_handshake_with_retries() {
    Table t;
    play(t, 1, 1);
    play(t, 1, 2);
    TEST_ASSERT_FALSE(play(t, 2, 2));
    play(t, 3, 3);
    play(t, 3, 4);
    TEST_ASSERT_TRUE(play(t, 4, 4));
}

static void test_incomplete_or_mixed_handshakes_do_not_count() {
    Table missing;
    play(missing, 1, 1);
    play(missing, 3, 2);
    TEST_ASSERT_FALSE(play(missing, 4, 2));

    Table mixed;
    play(mixed, 1, 5);
    play(mixed, 2, 1);  // answer to an older attempt
    play(mixed, 3, 6);
    TEST_ASSERT_FALSE(play(mixed, 4, 6));

    Table moved;
    play(moved, 1, 1);
    play(moved, 2, 1);
    play(moved, 3, 2, ap2);
    TEST_ASSERT_FALSE(play(moved, 4, 2, ap2));
}

int main() {
    UNITY_BEGIN();
    RUN_TEST(test_networks);
    RUN_TEST(test_width_follows_the_strongest_40_mhz_network);
    RUN_TEST(test_client_follows_its_network);
    RUN_TEST(test_full_table_replaces_the_longest_silent);
    RUN_TEST(test_handshake);
    RUN_TEST(test_handshake_with_retries);
    RUN_TEST(test_incomplete_or_mixed_handshakes_do_not_count);
    return UNITY_END();
}
