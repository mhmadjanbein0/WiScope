// Who is on the air: networks, their clients, and completed 4-way handshakes.
//
// Fixed-size tables, so a crowded place cannot use up the memory: when one is full,
// the entry that was silent for longest makes room.
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "ieee80211.h"

namespace discovery {

struct AccessPoint {
    uint8_t bssid[6];
    char ssid[ieee80211::kMaxSsidLen + 1];  // empty while the name is hidden
    uint8_t channel;
    int8_t rssi;
    ieee80211::Secondary secondary;
    ieee80211::Security security;
    uint32_t seenMs;
};

struct Client {
    uint8_t mac[6];
    uint8_t bssid[6];  // the network it last exchanged data with
    uint32_t seenMs;

    // Progress of the current handshake: the last message seen in order, and its counter.
    uint8_t handshakeStep;
    uint64_t replayCounter;
};

class Table {
public:
    static constexpr size_t kMaxAccessPoints = 64;
    static constexpr size_t kMaxClients = 128;

    // Learns from one frame. True if the frame completed a 4-way handshake between
    // frame.bssid and frame.station.
    bool observe(const ieee80211::Frame& frame, int8_t rssi, uint8_t radioChannel, uint32_t nowMs);

    size_t accessPointCount() const { return accessPointCount_; }
    const AccessPoint& accessPoint(size_t i) const { return accessPoints_[i]; }
    const AccessPoint* findAccessPoint(const uint8_t* bssid) const;
    // Where to widen the radio to 40 MHz on this channel: the side that the strongest
    // 40 MHz network uses. A 20 MHz radio misses the data frames of such a network.
    ieee80211::Secondary secondaryFor(uint8_t channel) const;
    size_t clientCount() const { return clientCount_; }
    const Client& client(size_t i) const { return clients_[i]; }

private:
    AccessPoint accessPoints_[kMaxAccessPoints] = {};
    Client clients_[kMaxClients] = {};
    size_t accessPointCount_ = 0;
    size_t clientCount_ = 0;
};

}  // namespace discovery
