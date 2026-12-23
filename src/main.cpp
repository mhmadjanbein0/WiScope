// WiScope firmware: listens to 802.11 frames on channels 1-13.
//
// Text mode (after a reset): prints a sample of the frames, and a count per channel
// after each sweep. Stream mode: sends every frame, raw, to tools/wiscope.py.
//
// Commands, one per line:
//   stream       send raw frames to the port the command came from
//   text         back to text mode
//   channel <n>  stay on channel n
//   hop          go through all channels again
#include <Arduino.h>
#include <esp_timer.h>

#include "capture.h"
#include "console.h"
#include "ieee80211.h"
#include "wire.h"

namespace {

constexpr uint8_t kFirstChannel = 1;
constexpr uint8_t kLastChannel = 13;
// An AP sends a beacon about every 102 ms, so 300 ms gives us two or three chances.
constexpr uint32_t kDwellMs = 300;
// A busy channel has hundreds of frames per second, more than the serial port can print.
constexpr uint32_t kLinesPerChannel = 4;

struct ChannelCount {
    uint32_t management, control, data, malformed;
};

ChannelCount counts[kLastChannel + 1];
uint8_t channel = kFirstChannel;
uint32_t channelStartedMs = 0;
uint32_t linesPrinted = 0;
bool running = false;
bool hopping = true;
Print* streamTo = nullptr;  // null in text mode
uint32_t sequence = 0;
uint8_t packet[wire::kMaxPacketLen];

void printFrame(const capture::FrameRecord& record, const ieee80211::Frame& frame) {
    char from[18], to[18];
    ieee80211::formatMac(frame.transmitter, from);
    ieee80211::formatMac(frame.receiver, to);
    console::printf("ch%-2u %4d dBm %4u B  %-13s %-17s -> %-17s", record.channel, record.rssi,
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
    const size_t n = wire::encodeFrame(sequence++, record.timestampUs, record.rssi, record.channel,
                                       record.data, record.length, packet, sizeof(packet));
    streamTo->write(packet, n);
}

void sendStats() {
    const capture::Stats stats = capture::stats();
    const size_t n = wire::encodeStats(sequence++, stats.received, stats.dropped, channel, packet,
                                       sizeof(packet));
    streamTo->write(packet, n);
}

void describe(const capture::FrameRecord& record) {
    if (record.channel < kFirstChannel || record.channel > kLastChannel) return;
    ChannelCount& count = counts[record.channel];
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
    // Control frames are most of the traffic and say little, so they are only counted.
    if (frame.type != ieee80211::FrameType::Control && linesPrinted < kLinesPerChannel) {
        linesPrinted++;
        printFrame(record, frame);
    }
}

void printSweep() {
    console::printf("\n--- sweep done ---\n ch   mgmt   ctrl   data    bad\n");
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

void startDwell() {
    channelStartedMs = millis();
    linesPrinted = 0;
}

void endDwellIfDue() {
    if (millis() - channelStartedMs < kDwellMs) return;
    if (streamTo != nullptr) sendStats();
    if (hopping) {
        if (channel == kLastChannel) {
            if (streamTo == nullptr) printSweep();
            channel = kFirstChannel;
        } else {
            channel++;
        }
        capture::setChannel(channel);
    }
    startDwell();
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
    } else if (sscanf(command, "channel %u", &wanted) == 1 && wanted >= kFirstChannel &&
               wanted <= kLastChannel) {
        hopping = false;
        channel = wanted;
        capture::setChannel(channel);
        startDwell();
    } else if (streamTo == nullptr) {
        console::printf("Commands: stream, text, channel <1-13>, hop\n");
    }
}

}  // namespace

void setup() {
    console::begin();
    delay(1500);  // time for the serial monitor to reconnect after a reset
    console::printf("\nWiScope: passive Wi-Fi listener\nPSRAM: %u KB\n",
                    (unsigned)(ESP.getPsramSize() / 1024));
    running = capture::begin() && capture::setChannel(channel);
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
    if (const capture::FrameRecord* record = capture::next(20)) {
        if (streamTo != nullptr) {
            sendFrame(*record);
        } else {
            describe(*record);
        }
        capture::release(record);
    }
    endDwellIfDue();
}
