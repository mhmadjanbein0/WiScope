<p align="center">
  <img src="assets/logo.svg" alt="WiScope logo" width="240">
</p>

# WiScope

**Educational ESP32‑S3 Wi‑Fi security analysis & capture platform.**

WiScope turns an ESP32‑S3 into a standalone passive Wi‑Fi analyzer and capture station, built for *learning how wireless networks and their security actually work* — on your own hardware and your own networks.

> ⚠ **Educational / lab use only.** WiScope is a tool for understanding 802.11, WPA2/WPA3 and RF behaviour. Only use it on networks you own or are explicitly authorized to test. Intercepting or disrupting other people's traffic is illegal in most countries.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/dashboard-dark.png">
  <img src="docs/images/dashboard-light.png" alt="The WiScope dashboard: networks across the band, frames over time, activity and busy time per channel, and data per device.">
</picture>

*The dashboard with invented example data.*

---

## Learn how it works

How much can an inexpensive board find out about your Wi-Fi, just by listening? Four short pages with drawings explain it from the beginning:

1. **[How Wi-Fi works](docs/how-wifi-works.md)**: channels, frames, and how devices share the air
2. **[Promiscuous mode](docs/promiscuous-mode.md)**: how the ESP32 listens, what it cannot hear, and how to read the numbers
3. **[The 4-way handshake](docs/handshake.md)**: how a device proves that it knows the password without sending it
4. **[Try it yourself](docs/experiments.md)**: six experiments with your own network, and filters for Wireshark

---

## Why this project

Almost every ESP32 wireless tool out there — Marauder, Bruce, ESP32‑DIV and the rest — is built on one primitive: the ESP32 puts its Wi‑Fi radio into **promiscuous (monitor) mode** and listens to the raw 802.11 frames flying through the air. Everything else (handshake capture, traffic analysis, attacks) is built on top of that one capability.

WiScope starts by getting that foundation right — clean, modular, well documented — so that every later feature (BLE, external RF, 5 GHz, AI analysis) slots in without rewrites.

## Hardware

- **MCU:** ESP32‑S3 **N16R8** (16 MB flash, 8 MB PSRAM) — the PSRAM is what lets us buffer captured frames generously.
- **Computer:** connected over USB. It receives the raw frames, shows the dashboard and writes the `.pcap` files, so no SD card is needed.
- **Planned later:** ESP32‑C5 (5 GHz), external RF modules (nRF24 / CC1101), optional LCD front‑end.

---

## v1 scope (Wi‑Fi)

Everything in v1 is **passive** — WiScope listens, it does not transmit or disrupt.

- **Scan the air:** channel hopping across the 2.4 GHz band.
- **Discover Access Points:** SSID, BSSID, channel, RSSI, encryption type.
- **Discover clients (stations)** and map which client is associated with which AP.
- **Channel statistics:** frames per channel, and how much of the time each channel is busy.
- **Data per device:** how many data frames each device sends and receives, and who made it.
- **Raw frame streaming:** the ESP32 timestamps each frame when it arrives and sends it, unmodified, to the computer over USB.
- **Capture to `.pcap`:** a program on the computer turns the raw frames into `.pcap` files to open and analyze in Wireshark.
- **Live Wireshark capture:** the same program feeds Wireshark in real time.
- **4‑way handshake capture:** detect and flag WPA2 **EAPOL** frames, and signal when a complete handshake has been captured for one of *your* networks — a hands‑on way to understand how WPA2 authentication actually works.
- **Web dashboard:** a program on the computer shows live charts and tables of networks, devices and channel activity in the browser. It runs on the computer because the ESP32 has one radio: serving a page over Wi‑Fi would tie it to one channel and make it transmit.
- **JSON API endpoint:** the same program exposes the data in a clean machine‑readable format — this is the seam the future AI analysis layer plugs into.

### Not in v1 (but the architecture is ready for them)

- BLE scanning & analysis
- External RF modules (nRF24 / CC1101) and sub‑GHz
- ESP32‑C5 / 5 GHz
- AI‑powered analysis consuming the JSON API

> ❌ **Out of scope by design:** RF jamming / deauth‑based disruption. These affect other people's devices and are illegal in most jurisdictions, so they are not part of WiScope's core.

---

## Architecture

<img src="docs/images/pipeline.svg" alt="A frame goes from the radio to a callback, a queue in PSRAM and the main loop, then over USB to the programs on the computer." width="880">

The board only listens and passes on what it hears. The programs on the computer do the rest. [Promiscuous mode](docs/promiscuous-mode.md#the-way-of-a-frame) explains each step. New parts fit in at their own layer: other radios (nRF24, ESP32-C5) on the board, AI analysis on top of the JSON API.

- **Module registry:** a Wi‑Fi "module" in v1, a BLE "module" later — same plugin philosophy as Bruce/Marauder.

---

## Roadmap

| Phase | Focus |
|------|-------|
| **v1** | Passive Wi‑Fi: scan, discover, capture (pcap + live Wireshark), handshake flag, web dashboard, JSON API |
| v2 | BLE scanning & analysis module |
| v3 | External RF modules (nRF24 / CC1101) |
| v4 | ESP32‑C5 / 5 GHz support |
| v5 | AI‑powered analysis over the JSON API |

---

## Build and run

The firmware uses [PlatformIO](https://platformio.org/) with the Arduino core for ESP32. The first build downloads several hundred MB of ESP32-S3 tools. The programs on the computer need Python 3.8 or newer and `pip install pyserial`.

```
pio run -t upload                                # build and flash
python tools/dashboard.py                        # live dashboard in the browser
pio device monitor                               # text mode: networks, clients, frame counts
python tools/wiscope.py                          # save raw frames to captures/<date>.pcap
python tools/wiscope.py --channel 6 --wireshark  # stay on one channel and watch it live
```

Run one of these at a time, because only one program can use the port.

The dashboard opens at `http://127.0.0.1:8088`, and only this computer can reach it. Click a network to see its devices, or keep the radio on its channel. Add `-o captures/lab.pcap` to save every frame as well, or play a saved capture without a board:

```
python tools/dashboard.py --replay captures/lab.pcap
```

[How to read the numbers](docs/promiscuous-mode.md#how-to-read-the-numbers) explains what they include and what they miss.

The board and the programs must be from the same version. After an update, flash the board again.

Other programs can read the same data from `http://127.0.0.1:8088/api/state?seconds=60`.

To capture a handshake, stay on the channel of your network with `--channel` and reconnect one of your devices. While hopping, the board is usually on another channel when it happens.

If the board stays silent after flashing, press `RST` once. This happens when it was put into download mode by hand with `BOOT`.

The board listens on 2.4 GHz and understands Wi-Fi 4 (802.11n) and older. It widens to 40 MHz by itself when a network on the channel uses it. It cannot read Wi-Fi 6 data frames, and it misses fast frames from a transmitter that is far away.

On Windows, build from PowerShell or VS Code. The ESP32 tool installer does not run in Git Bash.

Tests that need no board:

```
pio test -e native                  # C++ libraries (needs g++)
python -m unittest discover tools   # capture program and dashboard
```

| Path | What it does |
|------|--------------|
| `src/capture.*` | Promiscuous mode, timestamps, frame queue in PSRAM |
| `src/main.cpp` | Channel hopping, text and stream modes, commands |
| `src/console.*` | Text and commands on both USB connectors |
| `lib/ieee80211/` | 802.11 frame parser, no ESP32 dependency |
| `lib/discovery/` | Tables of networks and clients, handshake tracking |
| `lib/wire/` | USB packet format, no ESP32 dependency |
| `tools/wiscope.py` | Capture program: raw frames to `.pcap` and live Wireshark |
| `tools/dashboard.py` | Dashboard program: reads the board or a saved capture, serves the page and the JSON API |
| `tools/airmodel.py` | Turns frames into networks, devices and channel activity |
| `tools/airtime.py` | How long frames and reservations keep a channel busy |
| `tools/handshake.py` | Follows 4-way handshakes message by message |
| `tools/makers.py` | Who made a device, from the list in the installed Wireshark |
| `tools/dashboard/` | The page itself: HTML, CSS and JavaScript, no libraries |
| `docs/` | How Wi-Fi, promiscuous mode and the handshake work, with drawings |

---

## Status

🚧 **In development. Capture works on a real ESP32-S3 N16R8.**

| Part of v1 | State |
|------------|-------|
| Promiscuous mode, channel hopping, 20/40 MHz, frame parser | Tested on the board |
| Raw frame streaming and the `.pcap` program | Tested on the board, files checked with Wireshark |
| Live Wireshark capture | Code written, checked with simulated frames |
| AP and client discovery, frame counts per channel | Tested on the board |
| Airtime per channel | Tested on the board |
| Data per device, makers of devices | Tested on the board, counts within 4% of the laptop's own counter |
| 4-way handshake detection and explanation | Tested on the board with a real phone, checked with Wireshark |
| Web dashboard and JSON API | Tested on the board |
| Documentation | Four pages in [`docs/`](docs/how-wifi-works.md) |
