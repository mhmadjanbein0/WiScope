#include "spectrum.h"

#include <Arduino.h>
#include <SPI.h>
#include <atomic>
#include <esp_timer.h>
#include <freertos/queue.h>

#include "console.h"

namespace spectrum {
namespace {

constexpr int kCe = 9, kCsn = 10, kMosi = 11, kSck = 12, kMiso = 13;
constexpr uint32_t kSpiHz = 4000000;  // the chip can do 10 MHz, but loose wires cannot
constexpr uint32_t kReportMs = 1000;
constexpr uint32_t kIdleMs = 50;

class Module final : public nrf24::Bus {
  public:
    void begin() {
        digitalWrite(kCe, LOW);
        digitalWrite(kCsn, HIGH);
        pinMode(kCe, OUTPUT);
        pinMode(kCsn, OUTPUT);
        spi_.begin(kSck, kMiso, kMosi, -1);
    }
    void transfer(uint8_t* data, size_t length) override {
        spi_.beginTransaction(SPISettings(kSpiHz, MSBFIRST, SPI_MODE0));
        digitalWrite(kCsn, LOW);
        spi_.transfer(data, length);
        digitalWrite(kCsn, HIGH);
        spi_.endTransaction();
    }
    void setCe(bool high) override { digitalWrite(kCe, high ? HIGH : LOW); }
    void waitUs(uint32_t us) override { delayMicroseconds(us); }

  private:
    SPIClass spi_{FSPI};
};

QueueHandle_t latest = nullptr;  // holds one report, and a new one replaces it
std::atomic<bool> wanted{false};

// Only this task talks to the module.
void run(void*) {
    static Module module;
    module.begin();
    bool ready = false;
    Report report = {};
    uint32_t startedMs = millis();
    for (;;) {
        if (!wanted) {
            if (ready) nrf24::end(module);
            ready = false;
            report = {};
            vTaskDelay(pdMS_TO_TICKS(kIdleMs));
            startedMs = millis();
            continue;
        }
        if (!ready) ready = nrf24::begin(module);
        if (ready) ready = nrf24::sweep(module, report.busy);
        if (ready) report.sweeps++;
        if (millis() - startedMs >= kReportMs) {
            if (!ready) report = {};
            report.timeUs = esp_timer_get_time();
            xQueueOverwrite(latest, &report);
            report = {};
            startedMs = millis();
        }
        // Waiting for the chip keeps this core busy, so let the others have it in between.
        vTaskDelay(ready ? 1 : pdMS_TO_TICKS(kIdleMs));
    }
}

}  // namespace

bool listen(bool on) {
    if (on && latest == nullptr) {
        latest = xQueueCreate(1, sizeof(Report));
        // On the core of the Wi-Fi driver, which has a far higher priority and is not held up.
        if (latest == nullptr ||
            xTaskCreatePinnedToCore(run, "spectrum", 4096, nullptr, 1, nullptr, 0) != pdPASS) {
            console::printf("[spectrum] not enough memory\n");
            if (latest != nullptr) vQueueDelete(latest);
            latest = nullptr;
            return false;
        }
    }
    wanted = on;
    return true;
}

bool next(Report& report) {
    return latest != nullptr && xQueueReceive(latest, &report, 0) == pdTRUE;
}

}  // namespace spectrum
