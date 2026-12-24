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
constexpr uint8_t kElementRsn = 48;
constexpr uint8_t kElementHtOperation = 61;
constexpr uint8_t kElementVendor = 221;

uint16_t le16(const uint8_t* p) { return static_cast<uint16_t>(p[0] | p[1] << 8); }
uint16_t be16(const uint8_t* p) { return static_cast<uint16_t>(p[0] << 8 | p[1]); }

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

// The RSN element lists how clients may prove who they are (AKM suites):
// version 2, group cipher 4, count 2 + ciphers 4 each, count 2 + AKMs 4 each.
Security rsnSecurity(const uint8_t* data, size_t len) {
    size_t pos = 6;
    if (len < pos + 2) return Security::Wpa2;  // the standard's defaults apply
    pos += 2 + 4 * static_cast<size_t>(le16(data + pos));
    if (len < pos + 2) return Security::Wpa2;
    const size_t count = le16(data + pos);
    pos += 2;
    bool psk = false, sae = false, enterprise = false, owe = false;
    for (size_t i = 0; i < count && pos + 4 <= len; ++i, pos += 4) {
        if (data[pos] != 0x00 || data[pos + 1] != 0x0f || data[pos + 2] != 0xac) continue;
        switch (data[pos + 3]) {
            case 2: case 4: case 6: psk = true; break;
            case 8: case 9: case 24: case 25: sae = true; break;
            case 1: case 3: case 5: case 11: case 12: case 13: enterprise = true; break;
            case 18: owe = true; break;
            default: break;
        }
    }
    if (psk && sae) return Security::Wpa2Wpa3;
    if (sae) return Security::Wpa3;
    if (psk) return Security::Wpa2;
    if (enterprise) return Security::Enterprise;
    return owe ? Security::Owe : Security::Unknown;
}

// Finds the 4-way handshake: EAPOL-Key frames, sent before encryption is on.
void parseHandshake(const uint8_t* data, size_t len, Frame& out) {
    static const uint8_t kEapolSnap[8] = {0xaa, 0xaa, 0x03, 0, 0, 0, 0x88, 0x8e};
    constexpr size_t kKeyFrameLen = 99;  // EAPOL header 4, key descriptor 95
    constexpr uint8_t kPacketTypeKey = 3;
    constexpr uint16_t kPairwise = 0x0008, kAck = 0x0080, kMic = 0x0100;

    if (len < sizeof(kEapolSnap) + kKeyFrameLen) return;
    if (memcmp(data, kEapolSnap, sizeof(kEapolSnap)) != 0) return;
    const uint8_t* eapol = data + sizeof(kEapolSnap);
    if (eapol[1] != kPacketTypeKey) return;
    const uint16_t info = be16(eapol + 5);
    if (!(info & kPairwise)) return;  // group key update, not the 4-way handshake
    const uint16_t keyDataLen = be16(eapol + 97);

    // The AP asks (ACK set) in 1 and 3. A MIC needs the key, so message 1 has none.
    // Of the client's two answers, only message 2 carries data.
    if (info & kAck) {
        out.handshakeMessage = (info & kMic) ? 3 : 1;
    } else if (info & kMic) {
        out.handshakeMessage = keyDataLen > 0 ? 2 : 4;
    }
    for (int i = 0; i < 8; ++i) out.replayCounter = out.replayCounter << 8 | eapol[9 + i];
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
        } else if (id == kElementHtOperation && size >= 2) {
            if (out.apChannel == 0) out.apChannel = body[0];
            // Bit 2: clients may use 40 MHz. Bits 0-1: 1 = second channel above, 3 = below.
            const uint8_t side = (body[1] & 0x04) ? body[1] & 0x03 : 0;
            out.secondary = side == 1   ? Secondary::Above
                            : side == 3 ? Secondary::Below
                                        : Secondary::None;
        } else if (id == kElementRsn) {
            out.security = rsnSecurity(body, size);
        } else if (id == kElementVendor && size >= 4 && memcmp(body, "\x00\x50\xf2\x01", 4) == 0) {
            // The older WPA element. Many WPA2 networks still send it too; RSN wins.
            const bool noRsn = out.security == Security::Open || out.security == Security::Wep;
            if (noRsn) out.security = Security::Wpa;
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
        // The privacy bit alone means WEP, unless an element below says otherwise.
        const bool privacy = data[body - 2] & 0x10;
        out.security = privacy ? Security::Wep : Security::Open;
        parseElements(data + body, len - body, out);
    }

    if (out.type == FrameType::Data && out.toDs != out.fromDs) {
        const uint8_t* station = out.toDs ? addr2 : addr1;
        const bool group = station[0] & 0x01;
        if (!group) out.station = station;

        const bool qos = out.subtype & 0x08;
        const bool hasBody = !(out.subtype & 0x04);
        const size_t body = kThreeAddressLen + (qos ? 2 + (order ? kHtControlLen : 0) : 0);
        if (hasBody && !out.isProtected && !group && len > body) {
            parseHandshake(data + body, len - body, out);
        }
    }
    return true;
}

const char* securityName(Security security) {
    switch (security) {
        case Security::Open: return "open";
        case Security::Owe: return "OWE";
        case Security::Wep: return "WEP";
        case Security::Wpa: return "WPA";
        case Security::Wpa2: return "WPA2";
        case Security::Wpa2Wpa3: return "WPA2/WPA3";
        case Security::Wpa3: return "WPA3";
        case Security::Enterprise: return "enterprise";
        default: return "?";
    }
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
