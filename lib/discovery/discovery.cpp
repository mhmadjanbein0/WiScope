#include "discovery.h"

#include <string.h>

namespace discovery {
namespace {

using ieee80211::Frame;

const uint8_t* key(const AccessPoint& ap) { return ap.bssid; }
const uint8_t* key(const Client& client) { return client.mac; }

template <typename Entry>
Entry* find(Entry* entries, size_t count, const uint8_t* mac) {
    for (size_t i = 0; i < count; ++i) {
        if (memcmp(key(entries[i]), mac, 6) == 0) return &entries[i];
    }
    return nullptr;
}

// A blank entry: a free one, or the one that was silent for longest.
template <typename Entry>
Entry& makeRoom(Entry* entries, size_t& count, size_t capacity, uint32_t nowMs) {
    Entry* entry = &entries[0];
    if (count < capacity) {
        entry = &entries[count++];
    } else {
        for (size_t i = 1; i < count; ++i) {
            if (nowMs - entries[i].seenMs > nowMs - entry->seenMs) entry = &entries[i];
        }
    }
    *entry = Entry();
    return *entry;
}

// The AP numbers its messages with a replay counter and the client's answer repeats the
// number. Checking it keeps us from joining messages of two different attempts.
bool advanceHandshake(Client& client, const Frame& frame) {
    const uint64_t counter = frame.replayCounter;
    switch (frame.handshakeMessage) {
        case 1:  // a new attempt, or a repeat of message 1
            client.handshakeStep = 1;
            client.replayCounter = counter;
            break;
        case 2:
            if (client.handshakeStep == 1 && counter == client.replayCounter) client.handshakeStep = 2;
            break;
        case 3:  // sent again with a higher number if the answer was lost
            if (client.handshakeStep >= 2 && counter > client.replayCounter) {
                client.handshakeStep = 3;
                client.replayCounter = counter;
            }
            break;
        case 4:
            if (client.handshakeStep == 3 && counter == client.replayCounter) {
                client.handshakeStep = 0;
                return true;
            }
            break;
        default: break;
    }
    return false;
}

}  // namespace

constexpr size_t Table::kMaxAccessPoints;
constexpr size_t Table::kMaxClients;

const AccessPoint* Table::findAccessPoint(const uint8_t* bssid) const {
    return find(accessPoints_, accessPointCount_, bssid);
}

ieee80211::Secondary Table::secondaryFor(uint8_t channel) const {
    using ieee80211::Secondary;
    const AccessPoint* best = nullptr;
    for (size_t i = 0; i < accessPointCount_; ++i) {
        const AccessPoint& ap = accessPoints_[i];
        // Both halves must be inside channels 1-13, whatever the beacon claims.
        const bool usable = (ap.secondary == Secondary::Above && channel + 4 <= 13) ||
                            (ap.secondary == Secondary::Below && channel >= 1 + 4);
        if (ap.channel != channel || !usable) continue;
        if (best == nullptr || ap.rssi > best->rssi) best = &ap;
    }
    return best != nullptr ? best->secondary : Secondary::None;
}

bool Table::observe(const Frame& frame, int8_t rssi, uint8_t radioChannel, uint32_t nowMs) {
    const bool announcesNetwork = frame.type == ieee80211::FrameType::Management &&
                                  !frame.isProtected &&
                                  (frame.subtype == ieee80211::kSubtypeBeacon ||
                                   frame.subtype == ieee80211::kSubtypeProbeResponse);
    if (announcesNetwork) {
        AccessPoint* ap = find(accessPoints_, accessPointCount_, frame.bssid);
        if (ap == nullptr) {
            ap = &makeRoom(accessPoints_, accessPointCount_, kMaxAccessPoints, nowMs);
            memcpy(ap->bssid, frame.bssid, 6);
        }
        // A hidden network gives its name only in probe responses. Do not forget it again.
        if (frame.hasSsid && !frame.hiddenSsid) memcpy(ap->ssid, frame.ssid, sizeof(ap->ssid));
        // Neighbouring channels overlap, so trust the AP over where our radio was.
        ap->channel = frame.apChannel != 0 ? frame.apChannel : radioChannel;
        ap->rssi = rssi;
        ap->secondary = frame.secondary;
        ap->security = frame.security;
        ap->seenMs = nowMs;
        return false;
    }

    // Only data frames prove that a client is on a network. Probe and authentication
    // frames are also sent by devices that never join.
    if (frame.station == nullptr) return false;
    Client* client = find(clients_, clientCount_, frame.station);
    if (client == nullptr) {
        client = &makeRoom(clients_, clientCount_, kMaxClients, nowMs);
        memcpy(client->mac, frame.station, 6);
        memcpy(client->bssid, frame.bssid, 6);
    } else if (memcmp(client->bssid, frame.bssid, 6) != 0) {
        memcpy(client->bssid, frame.bssid, 6);
        client->handshakeStep = 0;
    }
    client->seenMs = nowMs;
    return frame.handshakeMessage != 0 && advanceHandshake(*client, frame);
}

}  // namespace discovery
