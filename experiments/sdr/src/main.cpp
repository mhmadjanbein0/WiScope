// An experiment: raw samples (I and Q) from the radio of the ESP32-S3, while Wi-Fi listens.
//
// The chip has a test circuit that copies what the radio hears into memory, before anything is
// decoded. Espressif does not document it. The registers were found by the eSpDR project
// (https://github.com/h0m3us3r/eSpDR, Zero-Clause BSD licence). This program only receives.
//
// Commands, one per line, over the "USB" connector:
//   info               free memory, frames heard so far, the registers we touch
//   chan <n> <0|1|2>   Wi-Fi channel, and a second one: none, above or below
//   wifi <0|1>         stop or start listening to Wi-Fi frames
//   gain <n>           hold the amplification at step n (0 to 127), or -1 for automatic
//   snap <80|16>       16384 samples, at 80 or 16 million per second. Sent as binary.
//   speed <80|16>      run the circuit for four known times and count the samples
//   load <n> <ms>      take a snapshot n times per second for so long, send nothing, and
//                      count the Wi-Fi frames that arrive meanwhile
#include <Arduino.h>
#include <atomic>
#include <esp_event.h>
#include <esp_heap_caps.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <esp_wifi.h>
#include <hal/usb_serial_jtag_ll.h>
#include <heap_memory_layout.h>

namespace {

// The circuit writes to one of four fixed blocks of 64 KB. This is the third. Nobody else may
// use it, so it is taken away from the memory that the system hands out.
constexpr uint32_t kBlock = 0x3FCD0000, kBlockBytes = 0x10000, kBlockSelect = 1u << 2;
constexpr uint32_t kSamples = kBlockBytes / 4;
SOC_RESERVE_MEMORY_REGION(0x3FCD0000, 0x3FCE0000, sdr_samples);

volatile uint32_t& reg(uint32_t address) { return *reinterpret_cast<volatile uint32_t*>(address); }
constexpr uint32_t kControl = 0x60033D5C, kWriteIndex = 0x60033D60, kSource = 0x60033D90;
constexpr uint32_t kOwner = 0x600C101C;  // which of the blocks belongs to the circuit
constexpr uint32_t kRing = 0x00024000, kSlow = 0x00010000, kRun = 1u << 31;
constexpr uint32_t kIqSource = 0x000C2040;
constexpr uint32_t kGain = 0x6001C02C, kGainMask = 0x7F800000, kGainHold = 0x00800000;
constexpr uint32_t kNeverWritten = 0xA5C33C5A;

std::atomic<uint32_t> frames{0}, beacons{0};
portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
uint32_t automaticGain = 0;
char line[48];
size_t length = 0;

void onFrame(void* buffer, wifi_promiscuous_pkt_type_t) {
    const auto* packet = static_cast<const wifi_promiscuous_pkt_t*>(buffer);
    if (packet->rx_ctrl.rx_state != 0) return;
    frames++;
    if (packet->payload[0] == 0x80) beacons++;
}

uint32_t* samples() { return reinterpret_cast<uint32_t*>(kBlock); }

struct Run {
    uint32_t next;    // where the circuit was going to write next, read just before stopping it
    uint32_t cycles;  // how long it ran, in cycles of the 240 MHz clock
};

Run IRAM_ATTR record(bool slow, uint32_t cycles) {
    const uint32_t control = kRing | (slow ? kSlow : 0);
    portENTER_CRITICAL(&lock);
    const uint32_t source = reg(kSource), owner = reg(kOwner);
    reg(kSource) = kIqSource;
    reg(kControl) = control;
    reg(kOwner) = (owner & ~15u) | kBlockSelect;
    const uint32_t start = esp_cpu_get_cycle_count();
    reg(kControl) = control | kRun;
    while (esp_cpu_get_cycle_count() - start < cycles) {}
    const uint32_t next = reg(kWriteIndex);  // stopping sets it back to 0
    reg(kControl) = control;
    const uint32_t stopped = esp_cpu_get_cycle_count();
    while (esp_cpu_get_cycle_count() - stopped < 480) {}  // the last samples are on their way
    reg(kOwner) = owner & ~15u;
    reg(kSource) = source;
    portEXIT_CRITICAL(&lock);
    return {next, stopped - start};
}

// The circuit goes round and round in the block, so it may run a little too long: the block
// always holds the newest 16384 samples, and the oldest one is where it was going to write next.
Run snapshot(bool slow) { return record(slow, kSamples * (slow ? 15 : 3) + 2400); }

void clearBlock() {
    for (uint32_t i = 0; i < kSamples; ++i) samples()[i] = kNeverWritten;
}

uint32_t missing() {
    uint32_t count = 0;
    for (uint32_t i = 0; i < kSamples; ++i) count += samples()[i] == kNeverWritten;
    return count;
}

void sendSnapshot(bool slow) {
    clearBlock();
    const Run run = snapshot(slow);
    const uint32_t header[4] = {run.next, missing(), run.cycles, kSamples};
    Serial.write("SNAP");
    Serial.write(reinterpret_cast<const uint8_t*>(header), sizeof(header));
    const auto* data = reinterpret_cast<const uint8_t*>(samples());
    for (uint32_t sent = 0; sent < kBlockBytes;) sent += Serial.write(data + sent, min<uint32_t>(4096, kBlockBytes - sent));
}

void load(uint32_t perSecond, uint32_t ms) {
    const uint32_t framesBefore = frames, beaconsBefore = beacons, started = millis();
    uint32_t taken = 0, incomplete = 0;
    while (millis() - started < ms) {
        if (perSecond && uint64_t(millis() - started) * perSecond >= uint64_t(taken) * 1000) {
            samples()[(taken * 5003) % kSamples] = kNeverWritten;
            const uint32_t probe = (taken * 5003) % kSamples;
            snapshot(false);
            incomplete += samples()[probe] == kNeverWritten;
            taken++;
        } else {
            delay(1);
        }
    }
    Serial.printf("LOAD {\"snapshots\":%u,\"incomplete\":%u,\"ms\":%u,\"frames\":%u,\"beacons\":%u}\n",
                  (unsigned)taken, (unsigned)incomplete, (unsigned)ms, (unsigned)(frames - framesBefore),
                  (unsigned)(beacons - beaconsBefore));
}

// Runs the circuit for a known time into an empty block and counts what it wrote.
void speed(bool slow) {
    for (int part = 1; part <= 4; ++part) {
        clearBlock();
        const Run run = record(slow, part * kSamples / 5 * (slow ? 15 : 3));
        Serial.printf("SPEED {\"cycles\":%u,\"next\":%u,\"written\":%u}\n", (unsigned)run.cycles, (unsigned)run.next,
                      (unsigned)(kSamples - missing()));
    }
}

void info() {
    Serial.printf("INFO {\"internal_free\":%u,\"internal_largest\":%u,\"frames\":%u,\"control\":\"%08x\","
                  "\"source\":\"%08x\",\"owner\":\"%08x\",\"gain\":\"%08x\",\"uptime_ms\":%u,\"reset\":%d}\n",
                  (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                  (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL), (unsigned)frames,
                  (unsigned)reg(kControl), (unsigned)reg(kSource), (unsigned)reg(kOwner),
                  (unsigned)reg(kGain), (unsigned)millis(), (int)esp_reset_reason());
}

// Arduino sends to USB from an interrupt. Now and then that interrupt is missed, and the end of an
// answer then waits on the board until something else is written. WiScope never stops writing and
// does not notice. This program does, so it wakes the USB port up all the time.
// It must run on the core that has the interrupt: from the other one it cuts into a packet that is
// being filled, and bytes get lost.
void keepUsbMoving(void*) {
    for (;;) {
        usb_serial_jtag_ll_txfifo_flush();
        usb_serial_jtag_ll_ena_intr_mask(USB_SERIAL_JTAG_INTR_SERIAL_IN_EMPTY);
        delay(5);
    }
}

void run(const char* command) {
    int a = 0, b = 0;
    if (strcmp(command, "info") == 0) {
        info();
    } else if (sscanf(command, "chan %d %d", &a, &b) == 2) {
        const esp_err_t error = esp_wifi_set_channel(a, static_cast<wifi_second_chan_t>(b));
        Serial.printf("OK chan %s\n", esp_err_to_name(error));
    } else if (sscanf(command, "wifi %d", &a) == 1) {
        Serial.printf("OK wifi %s\n", esp_err_to_name(esp_wifi_set_promiscuous(a)));
    } else if (sscanf(command, "gain %d", &a) == 1) {
        reg(kGain) = a < 0 ? automaticGain : (reg(kGain) & ~kGainMask) | (uint32_t(a & 127) << 24) | kGainHold;
        Serial.printf("OK gain %08x\n", (unsigned)reg(kGain));
    } else if (sscanf(command, "snap %d", &a) == 1) {
        sendSnapshot(a == 16);
    } else if (sscanf(command, "speed %d", &a) == 1) {
        speed(a == 16);
    } else if (sscanf(command, "load %d %d", &a, &b) == 2) {
        load(a, b);
    } else {
        Serial.printf("ERR %s\n", command);
    }
}

}  // namespace

void setup() {
    Serial.setTxBufferSize(8192);
    Serial.begin(921600);
    Serial.setTxTimeoutMs(200);
    xTaskCreatePinnedToCore(&keepUsbMoving, "usb", 2048, nullptr, 2, nullptr, xPortGetCoreID());
    delay(1000);
    esp_event_loop_create_default();
    const wifi_init_config_t config = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&config));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    wifi_country_t country = {};
    memcpy(country.cc, "01", 3);
    country.schan = 1;
    country.nchan = 13;
    country.policy = WIFI_COUNTRY_POLICY_MANUAL;
    ESP_ERROR_CHECK(esp_wifi_set_country(&country));
    // Neither station nor access point, as in WiScope: nothing asks the radio to transmit.
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_NULL));
    ESP_ERROR_CHECK(esp_wifi_start());
    wifi_promiscuous_filter_t all = {};
    all.filter_mask = WIFI_PROMIS_FILTER_MASK_MGMT | WIFI_PROMIS_FILTER_MASK_CTRL | WIFI_PROMIS_FILTER_MASK_DATA;
    esp_wifi_set_promiscuous_filter(&all);
    wifi_promiscuous_filter_t control = {};
    control.filter_mask = WIFI_PROMIS_CTRL_FILTER_MASK_ALL;
    esp_wifi_set_promiscuous_ctrl_filter(&control);
    esp_wifi_set_promiscuous_rx_cb(&onFrame);
    ESP_ERROR_CHECK(esp_wifi_set_promiscuous(true));
    esp_wifi_set_channel(8, WIFI_SECOND_CHAN_NONE);
    automaticGain = reg(kGain);
}

void loop() {
    while (Serial.available()) {
        const char c = Serial.read();
        if (c == '\n') {
            line[length] = '\0';
            length = 0;
            run(line);
        } else if (length < sizeof(line) - 1) {
            line[length++] = c;
        }
    }
    delay(1);
}
