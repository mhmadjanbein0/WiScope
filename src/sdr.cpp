#include "sdr.h"

#include <Arduino.h>
#include <atomic>
#include <dsps_fft2r.h>
#include <esp_cpu.h>
#include <esp_timer.h>
#include <freertos/queue.h>
#include <heap_memory_layout.h>

#include "capture.h"
#include "console.h"

// The end of the memory that variables use. The rest is given out while the program runs.
extern "C" int _heap_low_start;

namespace sdr {
namespace {

// The circuit writes to one of four fixed blocks of 64 KB. This is the third. It is taken away
// from the memory that the system gives out.
constexpr uint32_t kBlock = 0x3FCD0000, kBlockSelect = 1u << 2;
constexpr uint32_t kSamples = 16384;
SOC_RESERVE_MEMORY_REGION(0x3FCD0000, 0x3FCE0000, sdr_samples);

volatile uint32_t& reg(uint32_t address) { return *reinterpret_cast<volatile uint32_t*>(address); }
constexpr uint32_t kControl = 0x60033D5C, kWriteIndex = 0x60033D60, kSource = 0x60033D90;
constexpr uint32_t kOwner = 0x600C101C, kOwnerMask = 15;  // which block belongs to the circuit
constexpr uint32_t kRing = 0x00024000, kRun = 1u << 31, kIqSource = 0x000C2040;
constexpr uint32_t kGain = 0x6001C02C, kGainMask = 0x7F800000, kGainHold = 0x00800000;

constexpr uint32_t kReportMs = 100;
constexpr uint32_t kSilentMs = 1000;  // without a usable snapshot, say so this often
constexpr uint32_t kIdleMs = 20;

QueueHandle_t reports = nullptr;
std::atomic<bool> wanted{false}, active{false};
std::atomic<uint8_t> wantedGain{kDefaultGain};
portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;

// The one from Espressif, which uses the vector instructions of the chip.
void fastTransform(float* pairs) {
    dsps_fft2r_fc32(pairs, receiver::kBins);
    dsps_bit_rev2r_fc32(pairs, receiver::kBins);
}

// Lets the circuit fill the block. It goes round and round in it, so it may run a little too
// long. Returns where it was going to write next, which is where the oldest sample is.
uint32_t IRAM_ATTR snapshot() {
    constexpr uint32_t kCycles = kSamples * 3 + 2400;  // of 240 MHz, and 10 us more
    portENTER_CRITICAL(&lock);
    const uint32_t source = reg(kSource), owner = reg(kOwner);
    reg(kSource) = kIqSource;
    reg(kControl) = kRing;
    reg(kOwner) = (owner & ~kOwnerMask) | kBlockSelect;
    const uint32_t start = esp_cpu_get_cycle_count();
    reg(kControl) = kRing | kRun;
    while (esp_cpu_get_cycle_count() - start < kCycles) {}
    const uint32_t next = reg(kWriteIndex);  // stopping sets it back to 0
    reg(kControl) = kRing;
    const uint32_t stopped = esp_cpu_get_cycle_count();
    while (esp_cpu_get_cycle_count() - stopped < 480) {}  // the last samples are on their way
    reg(kOwner) = owner & ~kOwnerMask;
    reg(kSource) = source;
    portEXIT_CRITICAL(&lock);
    return next % kSamples;
}

void holdGain(uint8_t gain) {
    reg(kGain) = (reg(kGain) & ~kGainMask) | (uint32_t(gain) << 24) | kGainHold;
}

void sweep(receiver::Band& band, uint8_t gain) {
    for (size_t step = 0; step < receiver::kSteps && wanted; ++step) {
        if (!capture::setChannel(receiver::kPlan[step].channel, ieee80211::Secondary::Above)) {
            vTaskDelay(pdMS_TO_TICKS(kIdleMs));
            return;
        }
        holdGain(gain);
        vTaskDelay(1);  // the radio settles, and the others get this core
        const uint32_t oldest = snapshot();
        band.add(step, gain, reinterpret_cast<const uint32_t*>(kBlock), kSamples, oldest);
    }
}

void run(void*) {
    static receiver::Band band(fastTransform);
    static Report report;
    for (;;) {
        if (!wanted) {
            vTaskDelay(pdMS_TO_TICKS(kIdleMs));
            continue;
        }
        active = true;
        const uint32_t automatic = reg(kGain) & kGainMask;
        uint8_t gain = wantedGain;
        uint32_t startedMs = millis();
        while (wanted) {
            if (gain != wantedGain) {  // levels of two gains do not go into one report
                gain = wantedGain;
                band.take(report.picture);
            }
            sweep(band, gain);
            const uint32_t passed = millis() - startedMs;
            if (passed < kReportMs) continue;
            band.take(report.picture);
            if (report.picture.looks == 0 && passed < kSilentMs) continue;
            report.timeUs = esp_timer_get_time();
            xQueueSend(reports, &report, 0);  // full: nobody reads, so this one is lost
            startedMs = millis();
        }
        band.take(report.picture);
        reg(kGain) = (reg(kGain) & ~kGainMask) | automatic;
        active = false;
    }
}

}  // namespace

bool listen(bool on) {
    if (on && reports == nullptr) {
        if (reinterpret_cast<uint32_t>(&_heap_low_start) > kBlock) {
            console::printf("[sdr] the program has grown into the memory for the samples\n");
            return false;
        }
        if (dsps_fft2r_init_fc32(nullptr, receiver::kBins) != ESP_OK) {
            console::printf("[sdr] the Fourier transform did not start\n");
            return false;
        }
        reports = xQueueCreate(3, sizeof(Report));
        // Not on the core of loop(), which has to keep up with the serial port.
        if (reports == nullptr ||
            xTaskCreatePinnedToCore(run, "sdr", 4096, nullptr, 1, nullptr, 0) != pdPASS) {
            console::printf("[sdr] not enough memory\n");
            if (reports != nullptr) vQueueDelete(reports);
            reports = nullptr;
            return false;
        }
    }
    if (reports == nullptr) return true;  // was never on
    if (on) xQueueReset(reports);
    wanted = on;
    while (active != on) delay(1);
    return true;
}

void setGain(uint8_t gain) { wantedGain = gain; }

bool next(Report& report, uint32_t timeoutMs) {
    return reports != nullptr && xQueueReceive(reports, &report, pdMS_TO_TICKS(timeoutMs)) == pdTRUE;
}

}  // namespace sdr
