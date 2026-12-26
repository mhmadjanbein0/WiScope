#include "ble.h"

#include <Arduino.h>
#include <atomic>
#include <esp_heap_caps.h>
#include <esp_timer.h>
#include <freertos/idf_additions.h>
#include <freertos/queue.h>
#include <string.h>

#include <nimble/nimble_port.h>
#include <nimble/nimble_port_freertos.h>
#include <host/ble_hs.h>

#include "console.h"

namespace ble {
namespace {

constexpr size_t kQueueLen = 1024;  // in PSRAM
// The radio moves on to the next of the three advertising channels after each interval.
// Devices repeat every advertisement on all three, so one at a time is enough.
constexpr uint16_t kIntervalUnits = 160;  // of 0.625 ms: 100 ms

QueueHandle_t queue = nullptr;
std::atomic<uint32_t> received{0};
std::atomic<uint32_t> dropped{0};
std::atomic<Share> wanted{Share::Off};

bool scan();

// Runs in the task of the Bluetooth library: copy, queue, leave.
int onEvent(ble_gap_event* event, void*) {
    if (event->type == BLE_GAP_EVENT_DISC_COMPLETE) {
        scan();  // it has no time limit, so something interrupted it
        return 0;
    }
    if (event->type != BLE_GAP_EVENT_DISC) return 0;
    const ble_gap_disc_desc& heard = event->disc;
    received++;
    wire::Advert advert = {};
    advert.timeUs = esp_timer_get_time();
    advert.rssi = heard.rssi;
    advert.kind = heard.event_type;
    advert.addressType = heard.addr.type;
    // The library has the last byte first. We use the order in which addresses are written.
    for (int i = 0; i < 6; ++i) advert.address[i] = heard.addr.val[5 - i];
    advert.length = heard.length_data < wire::kMaxAdvertLen ? heard.length_data
                                                            : wire::kMaxAdvertLen;
    memcpy(advert.data, heard.data, advert.length);
    if (xQueueSend(queue, &advert, 0) != pdTRUE) dropped++;
    return 0;
}

bool scan() {
    const Share share = wanted;
    if (share == Share::Off) return true;
    ble_gap_disc_params params = {};
    params.itvl = kIntervalUnits;
    params.window = share == Share::Full ? kIntervalUnits : kIntervalUnits / 2;
    params.passive = 1;
    params.filter_duplicates = 0;
    const int error = ble_gap_disc(BLE_OWN_ADDR_PUBLIC, BLE_HS_FOREVER, &params, onEvent, nullptr);
    if (error == 0 || error == BLE_HS_EALREADY) return true;
    console::printf("[ble] scan failed: %d\n", error);
    return false;
}

bool begin() {
    static bool ready = false;
    if (ready) return true;
    if (queue == nullptr) {
        queue = xQueueCreateWithCaps(kQueueLen, sizeof(wire::Advert), MALLOC_CAP_SPIRAM);
    }
    if (queue == nullptr) {
        console::printf("[ble] no PSRAM for the queue\n");
        return false;
    }
    const esp_err_t error = nimble_port_init();
    if (error != ESP_OK) {
        console::printf("[ble] start failed: %s\n", esp_err_to_name(error));
        return false;
    }
    // Called when the radio is ready, and again if the library had to restart it.
    ble_hs_cfg.sync_cb = [] { scan(); };
    nimble_port_freertos_init([](void*) {
        nimble_port_run();
        nimble_port_freertos_deinit();
    });
    ready = true;
    return true;
}

}  // namespace

bool listen(Share share) {
    if (share == Share::Off && queue == nullptr) return true;  // was never on
    if (!begin()) return false;
    if (wanted.exchange(share) == share) return true;
    if (!ble_hs_synced()) return true;  // sync_cb starts the scan
    if (ble_gap_disc_active()) ble_gap_disc_cancel();
    if (scan()) return true;
    wanted = Share::Off;  // so that the next command tries again
    return false;
}

bool next(wire::Advert& advert, uint32_t timeoutMs) {
    if (queue == nullptr) return false;
    return xQueueReceive(queue, &advert, pdMS_TO_TICKS(timeoutMs)) == pdTRUE;
}

Stats stats() { return {received.load(), dropped.load()}; }

}  // namespace ble
