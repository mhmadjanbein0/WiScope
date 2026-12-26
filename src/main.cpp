// WiScope firmware: listens to 802.11 frames on channels 1-13, or to Bluetooth LE.
//
// Text mode (after a reset): prints a sample of the frames and, after each sweep, the
// networks and clients heard so far and a count of frames per channel. Stream mode: sends
// every frame, raw, to tools/wiscope.py.
//
// Commands, one per line:
//   stream       send raw frames to the port the command came from
//   text         back to text mode
//   channel <n>  Wi-Fi: stay on channel n
//   hop          Wi-Fi: go through all channels again
//   ble          Bluetooth LE advertisements instead of Wi-Fi
//   wifi         back to Wi-Fi, on the channel as before
//   both         Wi-Fi and Bluetooth LE. They take turns on the one radio, so both miss more.
//   spectrum on  How busy the band is, from an nRF24L01+ module. It works next to all of the
//   spectrum off above. In text mode it replaces the lines about frames.
#include <Arduino.h>
#include <esp_timer.h>

#include "ble.h"
#include "capture.h"
#include "console.h"
#include "discovery.h"
#include "ieee80211.h"
#include "spectrum.h"
#include "wire.h"

namespace {

constexpr uint8_t kFirstChannel = 1;
constexpr uint8_t kLastChannel = 13;
// An AP sends a beacon about every 102 ms, so 300 ms gives us two or three chances.
constexpr uint32_t kDwellMs = 300;
// A busy channel has hundreds of frames per second, more than the serial port can print.
constexpr uint32_t kLinesPerChannel = 4;
constexpr uint32_t kBleReportMs = 4000;

struct ChannelCount {
    uint32_t management, control, data, malformed;
};

ChannelCount counts[kLastChannel + 1];
uint8_t channel = kFirstChannel;
discovery::Table table;
uint32_t channelStartedMs = 0;
uint32_t linesPrinted = 0;
bool running = false;
bool hopping = true;
bool wifiOn = true;
bool bleOn = false;
bool spectrumOn = false;
Print* streamTo = nullptr;  // null in text mode
uint32_t sequence = 0;
uint8_t packet[wire::kMaxPacketLen];

void printFrame(const capture::FrameRecord& record, const ieee80211::Frame& frame) {
    char from[18], to[18];
    ieee80211::formatMac(frame.transmitter, from);
    ieee80211::formatMac(frame.receiver, to);
    console::printf("ch%-2u %4d dBm %4u B  %-13s %-17s -> %-17s", record.radio.channel, record.radio.rssi,
                    record.length, ieee80211::subtypeName(frame.type, frame.subtype), from, to);
    if (frame.hasSsid) {
        if (frame.hiddenSsid) {
            console::printf("  (hidden network)");
        } else {
            console::printf("  \"%s\"", frame.ssid);
        }
        if (frame.apChannel != 0) console::printf(" on ch%u", frame.apChannel);
    }
    console::printf("\n");
}

void sendFrame(const capture::FrameRecord& record) {
    const size_t n = wire::encodeFrame(sequence++, record.radio, record.data, record.length, packet,
                                       sizeof(packet));
    streamTo->write(packet, n);
}

void sendStats() {
    const capture::Stats stats = capture::stats();
    const ble::Stats adverts = ble::stats();
    const size_t n = wire::encodeStats(sequence++, stats.received, stats.dropped,
                                       wifiOn ? channel : 0, adverts.received, adverts.dropped,
                                       packet, sizeof(packet));
    streamTo->write(packet, n);
}

void reportHandshake(const ieee80211::Frame& frame) {
    if (streamTo != nullptr) {
        const size_t n = wire::encodeHandshake(sequence++, frame.bssid, frame.station, packet,
                                               sizeof(packet));
        streamTo->write(packet, n);
        return;
    }
    char network[18], client[18];
    ieee80211::formatMac(frame.bssid, network);
    ieee80211::formatMac(frame.station, client);
    console::printf("*** 4-way handshake: network %s, client %s ***\n", network, client);
}

void handle(const capture::FrameRecord& record) {
    if (streamTo != nullptr) sendFrame(record);  // even if we cannot parse it: Wireshark may

    const uint8_t heardOn = record.radio.channel;
    if (heardOn < kFirstChannel || heardOn > kLastChannel) return;
    ChannelCount& count = counts[heardOn];
    ieee80211::Frame frame;
    if (!ieee80211::parse(record.data, record.length, frame)) {
        count.malformed++;
        return;
    }
    switch (frame.type) {
        case ieee80211::FrameType::Management: count.management++; break;
        case ieee80211::FrameType::Control: count.control++; break;
        case ieee80211::FrameType::Data: count.data++; break;
        default: break;
    }
    const uint32_t nowMs = record.radio.timeUs / 1000;
    if (table.observe(frame, record.radio.rssi, heardOn, nowMs)) reportHandshake(frame);

    // Control frames are most of the traffic and say little, so they are only counted.
    if (streamTo == nullptr && frame.type != ieee80211::FrameType::Control &&
        !spectrumOn && linesPrinted < kLinesPerChannel) {
        linesPrinted++;
        printFrame(record, frame);
    }
}

void handle(const wire::Advert& advert) {
    if (streamTo != nullptr) {
        const size_t n = wire::encodeAdvert(sequence++, advert, packet, sizeof(packet));
        streamTo->write(packet, n);
    } else if (!spectrumOn && linesPrinted < kLinesPerChannel) {
        linesPrinted++;
        char address[18];
        ieee80211::formatMac(advert.address, address);
        console::printf("ble  %4d dBm %4u B  %s (%s)\n", advert.rssi, advert.length, address,
                        advert.addressType == 0 ? "public" : "random");
    }
}

void printBleIfDue() {
    static uint32_t printedMs = 0;
    if (millis() - printedMs < kBleReportMs) return;
    printedMs = millis();
    const ble::Stats stats = ble::stats();
    console::printf("\nBluetooth since boot: %u advertisements heard, %u dropped\n\n",
                    (unsigned)stats.received, (unsigned)stats.dropped);
}

void sendSpectrum(const spectrum::Report& report) {
    const size_t n = wire::encodeSpectrum(sequence++, report.timeUs, report.sweeps, report.busy,
                                          nrf24::kChannels, packet, sizeof(packet));
    streamTo->write(packet, n);
}

// One character per MHz: "." for silence, "+" for a little, 1 to 9 for 10 to 90 percent.
void printSpectrum(const spectrum::Report& report) {
    if (report.sweeps == 0) {
        console::printf("nRF24: no answer. VCC 3V3, GND, CE 9, CSN 10, MOSI 11, SCK 12, MISO 13?\n");
        return;
    }
    char line[nrf24::kChannels + 1] = {};
    size_t busiest = 0;
    uint32_t sum = 0;
    for (size_t i = 0; i < nrf24::kChannels; ++i) {
        const uint32_t tenths = report.busy[i] * 10u / report.sweeps;
        line[i] = report.busy[i] == 0 ? '.' : tenths == 0 ? '+' : '0' + (tenths < 9 ? tenths : 9);
        if (report.busy[i] > report.busy[busiest]) busiest = i;
        sum += report.busy[i];
    }
    const float all = report.sweeps;
    console::printf("|2400     |2410     |2420     |2430     |2440     |2450     |2460     |2470     |80\n"
                    "%s\n", line);
    console::printf("%u sweeps, band %.1f%% busy, most at %u MHz: %.0f%%\n", report.sweeps,
                    sum * 100 / all / nrf24::kChannels, (unsigned)(nrf24::kFirstMhz + busiest),
                    report.busy[busiest] * 100 / all);
}

void printTable() {
    const uint32_t nowMs = esp_timer_get_time() / 1000;
    char mac[18], network[18];
    console::printf("\nNetworks: %u\n", (unsigned)table.accessPointCount());
    for (size_t i = 0; i < table.accessPointCount(); ++i) {
        const discovery::AccessPoint& ap = table.accessPoint(i);
        ieee80211::formatMac(ap.bssid, mac);
        console::printf("  %s  ch%-2u %4d dBm  %-10s %4us ago  %s\n", mac, ap.channel, ap.rssi,
                        ieee80211::securityName(ap.security), (unsigned)((nowMs - ap.seenMs) / 1000),
                        ap.ssid[0] ? ap.ssid : "(hidden)");
    }
    console::printf("Clients: %u\n", (unsigned)table.clientCount());
    for (size_t i = 0; i < table.clientCount(); ++i) {
        const discovery::Client& client = table.client(i);
        const discovery::AccessPoint* ap = table.findAccessPoint(client.bssid);
        ieee80211::formatMac(client.mac, mac);
        ieee80211::formatMac(client.bssid, network);
        console::printf("  %s  on %s %s\n", mac, network, ap != nullptr ? ap->ssid : "");
    }
}

void printSweep() {
    printTable();
    console::printf("\n ch   mgmt   ctrl   data    bad\n");
    for (uint8_t c = kFirstChannel; c <= kLastChannel; ++c) {
        const ChannelCount& n = counts[c];
        console::printf("%3u %6u %6u %6u %6u\n", c, (unsigned)n.management, (unsigned)n.control,
                        (unsigned)n.data, (unsigned)n.malformed);
        counts[c] = {};
    }
    const capture::Stats stats = capture::stats();
    console::printf("since boot: %u frames heard, %u dropped\n\n", (unsigned)stats.received,
                    (unsigned)stats.dropped);
}

// Puts the radio on `channel`, as wide as the networks there need. While we stay on one
// channel this runs again after each dwell, because the first beacon tells us the width.
bool tune() {
    static uint8_t tunedChannel = 0;
    static ieee80211::Secondary tunedSecondary = ieee80211::Secondary::None;
    const ieee80211::Secondary secondary = table.secondaryFor(channel);
    if (channel == tunedChannel && secondary == tunedSecondary) return true;
    if (!capture::setChannel(channel, secondary)) return false;
    tunedChannel = channel;
    tunedSecondary = secondary;
    return true;
}

void startDwell() {
    channelStartedMs = millis();
    linesPrinted = 0;
}

void endDwellIfDue() {
    if (millis() - channelStartedMs < kDwellMs) return;
    if (streamTo != nullptr) sendStats();
    if (bleOn && streamTo == nullptr) printBleIfDue();
    if (wifiOn && hopping) {
        if (channel == kLastChannel) {
            if (streamTo == nullptr) printSweep();
            channel = kFirstChannel;
        } else {
            channel++;
        }
    }
    if (wifiOn) tune();
    startDwell();
}

// What to listen to. If Bluetooth does not start, everything stays as it was.
void listenTo(bool wifi, bool bluetooth) {
    const ble::Share share = !bluetooth ? ble::Share::Off
                             : wifi     ? ble::Share::Half
                                        : ble::Share::Full;
    if (!ble::listen(share)) return;
    bleOn = bluetooth;
    if (wifi != wifiOn && capture::listen(wifi)) wifiOn = wifi;
    if (wifiOn) tune();
    startDwell();
    if (streamTo == nullptr) {
        console::printf("Listening to%s%s. Free internal RAM: %u KB\n", wifiOn ? " Wi-Fi" : "",
                        bleOn ? " Bluetooth" : "",
                        (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024));
    }
}

void runCommand(const char* command, Print* from) {
    unsigned wanted = 0;
    if (strcmp(command, "stream") == 0) {
        streamTo = from;
        const size_t n = wire::encodeHello(sequence++, esp_timer_get_time(), packet, sizeof(packet));
        streamTo->write(packet, n);
    } else if (strcmp(command, "text") == 0) {
        streamTo = nullptr;
        memset(counts, 0, sizeof(counts));
    } else if (strcmp(command, "hop") == 0) {
        hopping = true;
        listenTo(true, false);
    } else if (sscanf(command, "channel %u", &wanted) == 1 && wanted >= kFirstChannel &&
               wanted <= kLastChannel) {
        hopping = false;
        channel = wanted;
        listenTo(true, false);
    } else if (strcmp(command, "ble") == 0) {
        listenTo(false, true);
    } else if (strcmp(command, "wifi") == 0) {
        listenTo(true, false);
    } else if (strcmp(command, "both") == 0) {
        listenTo(true, true);
    } else if (strcmp(command, "spectrum on") == 0) {
        spectrumOn = spectrum::listen(true);
    } else if (strcmp(command, "spectrum off") == 0) {
        spectrumOn = false;
        spectrum::listen(false);
    } else if (streamTo == nullptr) {
        console::printf("Commands: stream, text, channel <1-13>, hop, ble, wifi, both, "
                        "spectrum on, spectrum off\n");
    }
}

}  // namespace

void setup() {
    console::begin();
    delay(1500);  // time for the serial monitor to reconnect after a reset
    console::printf("\nWiScope: passive Wi-Fi listener\nPSRAM: %u KB\n",
                    (unsigned)(ESP.getPsramSize() / 1024));
    running = capture::begin() && tune();
    channelStartedMs = millis();
    console::printf(running ? "Listening on channels 1-13\n\n" : "Could not start; see above\n");
}

void loop() {
    if (!running) {
        delay(1000);
        return;
    }
    char command[console::kMaxCommandLen + 1];
    if (Print* from = console::pollCommand(command)) runCommand(command, from);
    // Waits where there is something to wait for, and only looks at the other queue.
    if (const capture::FrameRecord* record = capture::next(!wifiOn ? 0 : bleOn ? 1 : 20)) {
        handle(*record);
        capture::release(record);
    }
    wire::Advert advert;
    if (ble::next(advert, wifiOn ? 0 : 20)) handle(advert);
    spectrum::Report report;
    if (spectrum::next(report) && spectrumOn) {
        streamTo != nullptr ? sendSpectrum(report) : printSpectrum(report);
    }
    endDwellIfDue();
}
