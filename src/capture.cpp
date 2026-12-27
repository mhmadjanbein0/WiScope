#include "capture.h"

#include <Arduino.h>
#include <atomic>
#include <esp_event.h>
#include <esp_heap_caps.h>
#include <esp_timer.h>
#include <esp_wifi.h>
#include <freertos/ringbuf.h>
#include <string.h>

#include "console.h"

namespace capture {
namespace {

constexpr size_t kQueueBytes = 1024 * 1024;  // in PSRAM
constexpr size_t kFcsLen = 4;

RingbufHandle_t queue = nullptr;
std::atomic<uint32_t> received{0};
std::atomic<uint32_t> dropped{0};
std::atomic<bool> ignoring{false};

// The rate codes of frames older than 802.11n, in units of 500 kbit/s.
constexpr uint8_t kLegacyRates[16] = {2, 4, 11, 22, 0, 4, 11, 22, 96, 48, 24, 12, 108, 72, 36, 18};
constexpr uint8_t kFirstShortPreambleCode = 5, kLastShortPreambleCode = 7;

void describeRate(const wifi_pkt_rx_ctrl_t& rx, wire::RadioInfo& out) {
    out.flags = 0;
    if (rx.sig_mode == 0) {
        out.rate = rx.rate < 16 ? kLegacyRates[rx.rate] : 0;
        if (rx.rate >= kFirstShortPreambleCode && rx.rate <= kLastShortPreambleCode) {
            out.flags = wire::kShortPreamble;
        }
        return;
    }
    out.rate = rx.mcs;
    out.flags = wire::kHt | (rx.cwb ? wire::k40Mhz : 0) | (rx.sgi ? wire::kShortGuard : 0);
}

// When the frame began, in time since boot. The radio notes this in its own clock. We are
// called a little later, by an amount that varies up to milliseconds. The shortest delay so
// far tells how the two clocks relate.
int64_t beginOf(uint32_t radioClockUs) {
    constexpr int32_t kImplausibleUs = 50000;  // the radio's clock was restarted
    static bool known = false;
    static uint32_t shortest = 0;
    const int64_t now = esp_timer_get_time();
    const uint32_t delay = static_cast<uint32_t>(now) - radioClockUs;
    const int32_t extra = static_cast<int32_t>(delay - shortest);
    if (!known || extra < 0 || extra > kImplausibleUs) {
        known = true;
        shortest = delay;
        return now;
    }
    return now - extra;
}

// Runs inside the Wi-Fi driver's own task. While we are in here the radio cannot
// deliver the next frame, so: copy, queue, leave. No parsing, no printing, no waiting.
void onFrame(void* buffer, wifi_promiscuous_pkt_type_t type) {
    if (type == WIFI_PKT_MISC || ignoring) return;  // the first has no payload
    const auto* packet = static_cast<const wifi_promiscuous_pkt_t*>(buffer);
    const wifi_pkt_rx_ctrl_t& rx = packet->rx_ctrl;
    if (rx.rx_state != 0 || rx.sig_len <= kFcsLen) return;

    received++;
    const size_t length = rx.sig_len - kFcsLen;
    void* slot = nullptr;
    if (xRingbufferSendAcquire(queue, &slot, sizeof(FrameRecord) + length, 0) != pdTRUE) {
        dropped++;
        return;
    }
    auto* record = static_cast<FrameRecord*>(slot);
    record->radio.timeUs = beginOf(rx.timestamp);
    record->radio.rssi = rx.rssi;
    record->radio.channel = rx.channel;
    describeRate(rx, record->radio);
    record->length = length;
    memcpy(record->data, packet->payload, length);
    xRingbufferSendComplete(queue, slot);
}

bool ok(esp_err_t err, const char* step) {
    if (err == ESP_OK) return true;
    console::printf("[capture] %s failed: %s\n", step, esp_err_to_name(err));
    return false;
}

}  // namespace

bool begin() {
    // No-split: each frame stays in one contiguous block, so it can be parsed in place.
    queue = xRingbufferCreateWithCaps(kQueueBytes, RINGBUF_TYPE_NOSPLIT, MALLOC_CAP_SPIRAM);
    if (queue == nullptr) {
        console::printf("[capture] no PSRAM for the frame queue; is this an N16R8 board?\n");
        return false;
    }

    const esp_err_t loop = esp_event_loop_create_default();
    if (loop != ESP_ERR_INVALID_STATE && !ok(loop, "event loop")) return false;

    const wifi_init_config_t config = WIFI_INIT_CONFIG_DEFAULT();
    // Channels 1-13. The manual policy keeps an AP's beacon from changing the range.
    wifi_country_t country = {};
    memcpy(country.cc, "01", 3);
    country.schan = 1;
    country.nchan = 13;
    country.policy = WIFI_COUNTRY_POLICY_MANUAL;

    wifi_promiscuous_filter_t types = {};
    types.filter_mask = WIFI_PROMIS_FILTER_MASK_MGMT | WIFI_PROMIS_FILTER_MASK_CTRL |
                        WIFI_PROMIS_FILTER_MASK_DATA;
    wifi_promiscuous_filter_t controlTypes = {};
    controlTypes.filter_mask = WIFI_PROMIS_CTRL_FILTER_MASK_ALL;

    return ok(esp_wifi_init(&config), "wifi init") &&
           ok(esp_wifi_set_storage(WIFI_STORAGE_RAM), "wifi storage") &&
           ok(esp_wifi_set_country(&country), "wifi country") &&
           // Neither station nor AP: nothing in WiScope asks the radio to transmit.
           ok(esp_wifi_set_mode(WIFI_MODE_NULL), "wifi mode") &&
           ok(esp_wifi_start(), "wifi start") &&
           ok(esp_wifi_set_promiscuous_filter(&types), "frame filter") &&
           ok(esp_wifi_set_promiscuous_ctrl_filter(&controlTypes), "control filter") &&
           ok(esp_wifi_set_promiscuous_rx_cb(&onFrame), "frame callback") &&
           listen(true);
}

bool listen(bool on) { return ok(esp_wifi_set_promiscuous(on), "promiscuous mode"); }

void ignore(bool on) { ignoring = on; }

bool setChannel(uint8_t channel, ieee80211::Secondary secondary) {
    wifi_second_chan_t second = WIFI_SECOND_CHAN_NONE;
    if (secondary == ieee80211::Secondary::Above) second = WIFI_SECOND_CHAN_ABOVE;
    if (secondary == ieee80211::Secondary::Below) second = WIFI_SECOND_CHAN_BELOW;
    return ok(esp_wifi_set_channel(channel, second), "set channel");
}

const FrameRecord* next(uint32_t timeoutMs) {
    size_t size = 0;
    return static_cast<const FrameRecord*>(
        xRingbufferReceive(queue, &size, pdMS_TO_TICKS(timeoutMs)));
}

void release(const FrameRecord* record) {
    vRingbufferReturnItem(queue, const_cast<FrameRecord*>(record));
}

Stats stats() { return {received.load(), dropped.load()}; }

}  // namespace capture
