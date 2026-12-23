#include "ieee80211.h"

#include <stdio.h>
#include <string.h>

namespace ieee80211 {
namespace {

constexpr size_t kMinFrameLen = 10;     // ACK/CTS: frame control, duration, addr1
constexpr size_t kTwoAddressLen = 16;   // ... + addr2
constexpr size_t kThreeAddressLen = 24; // ... + addr3, sequence control
constexpr size_t kHtControlLen = 4;
constexpr size_t kBeaconFixedLen = 12;  // timestamp 8, interval 2, capabilities 2

constexpr uint8_t kElementSsid = 0;
constexpr uint8_t kElementDsParameter = 3;
constexpr uint8_t kElementHtOperation = 61;

void copySsid(const uint8_t* data, size_t len, Frame& out) {
    out.hasSsid = true;
    // A hidden network sends an empty name, or its real length filled with zeros.
    out.hiddenSsid = true;
    for (size_t i = 0; i < len; ++i) {
        if (data[i] != 0) out.hiddenSsid = false;
        // An SSID is arbitrary bytes. Terminal escape codes must not get through.
        out.ssid[i] = (data[i] >= 0x20 && data[i] < 0x7f) ? static_cast<char>(data[i]) : '?';
    }
    out.ssid[len] = '\0';
    if (out.hiddenSsid) out.ssid[0] = '\0';
}

// Elements are a list of [id][length][length bytes].
void parseElements(const uint8_t* data, size_t len, Frame& out) {
    size_t pos = 0;
    while (len - pos >= 2) {
        const uint8_t id = data[pos];
        const size_t size = data[pos + 1];
        const uint8_t* body = data + pos + 2;
        if (size > len - pos - 2) return;  // claims more bytes than we received

        if (id == kElementSsid && size <= kMaxSsidLen && !out.hasSsid) {
            copySsid(body, size, out);
        } else if (id == kElementDsParameter && size == 1) {
            out.apChannel = body[0];
        } else if (id == kElementHtOperation && size >= 1 && out.apChannel == 0) {
            out.apChannel = body[0];
        }
        pos += 2 + size;
    }
}

}  // namespace

bool parse(const uint8_t* data, size_t len, Frame& out) {
    memset(&out, 0, sizeof(out));
    if (data == nullptr || len < kMinFrameLen) return false;

    // Frame Control, byte 0: version (2 bits), type (2), subtype (4). Byte 1: flags.
    if ((data[0] & 0x03) != 0) return false;
    out.type = static_cast<FrameType>((data[0] >> 2) & 0x03);
    out.subtype = data[0] >> 4;
    const uint8_t flags = data[1];
    out.toDs = flags & 0x01;
    out.fromDs = flags & 0x02;
    out.retry = flags & 0x08;
    out.isProtected = flags & 0x40;
    const bool order = flags & 0x80;

    if (out.type == FrameType::Extension) return true;  // different layout, not decoded
    out.receiver = data + 4;

    if (out.type == FrameType::Control) {
        // Only these carry a transmitter address in the usual place.
        const bool hasTransmitter = out.subtype == 8 || out.subtype == 9 ||
                                    out.subtype == 10 || out.subtype == 11 ||
                                    out.subtype == 14 || out.subtype == 15;
        if (hasTransmitter) {
            if (len < kTwoAddressLen) return false;
            out.transmitter = data + 10;
        }
        return true;
    }

    if (len < kThreeAddressLen) return false;
    const uint8_t* addr1 = data + 4;
    const uint8_t* addr2 = data + 10;
    const uint8_t* addr3 = data + 16;
    out.transmitter = addr2;

    // Which address is the BSSID depends on the direction of the frame.
    if (out.type == FrameType::Management || (!out.toDs && !out.fromDs)) {
        out.bssid = addr3;
    } else if (out.toDs && !out.fromDs) {
        out.bssid = addr1;
    } else if (!out.toDs && out.fromDs) {
        out.bssid = addr2;
    }  // both set: AP-to-AP link (WDS), which has no single BSSID

    if (out.type == FrameType::Management && !out.isProtected &&
        (out.subtype == kSubtypeBeacon || out.subtype == kSubtypeProbeResponse)) {
        const size_t body = kThreeAddressLen + (order ? kHtControlLen : 0) + kBeaconFixedLen;
        if (len < body) return false;
        parseElements(data + body, len - body, out);
    }
    return true;
}

const char* subtypeName(FrameType type, uint8_t subtype) {
    static const char* const kManagement[16] = {
        "assoc-req", "assoc-resp", "reassoc-req", "reassoc-resp",
        "probe-req", "probe-resp", "timing-adv", "mgmt-7",
        "beacon", "atim", "disassoc", "auth",
        "deauth", "action", "action-noack", "mgmt-15"};
    static const char* const kControl[16] = {
        "ctrl-0", "ctrl-1", "trigger", "tack",
        "bf-poll", "ndp-announce", "ctrl-ext", "ctrl-wrapper",
        "block-ack-req", "block-ack", "ps-poll", "rts",
        "cts", "ack", "cf-end", "cf-end-ack"};
    subtype &= 0x0f;
    switch (type) {
        case FrameType::Management: return kManagement[subtype];
        case FrameType::Control: return kControl[subtype];
        case FrameType::Data:
            if (subtype & 0x04) return (subtype & 0x08) ? "qos-null" : "null";
            return (subtype & 0x08) ? "qos-data" : "data";
        default: return "extension";
    }
}

void formatMac(const uint8_t* mac, char (&out)[18]) {
    if (mac == nullptr) {
        strcpy(out, "-");
        return;
    }
    snprintf(out, sizeof(out), "%02x:%02x:%02x:%02x:%02x:%02x",
             mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

}  // namespace ieee80211
