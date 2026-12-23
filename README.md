# WiScope

**Educational ESP32‑S3 Wi‑Fi security analysis & capture platform.**

WiScope turns an ESP32‑S3 into a standalone passive Wi‑Fi analyzer and capture station, built for *learning how wireless networks and their security actually work* — on your own hardware and your own networks.

> ⚠ **Educational / lab use only.** WiScope is a tool for understanding 802.11, WPA2/WPA3 and RF behaviour. Only use it on networks you own or are explicitly authorized to test. Intercepting or disrupting other people's traffic is illegal in most countries.

---

## Why this project

Almost every ESP32 wireless tool out there — Marauder, Bruce, ESP32‑DIV and the rest — is built on one primitive: the ESP32 puts its Wi‑Fi radio into **promiscuous (monitor) mode** and listens to the raw 802.11 frames flying through the air. Everything else (handshake capture, traffic analysis, attacks) is built on top of that one capability.

WiScope starts by getting that foundation right — clean, modular, well documented — so that every later feature (BLE, external RF, 5 GHz, AI analysis) slots in without rewrites.

## Hardware

- **MCU:** ESP32‑S3 **N16R8** (16 MB flash, 8 MB PSRAM) — the PSRAM is what lets us buffer captured frames generously.
- **Storage:** microSD (for `.pcap` files).
- **Planned later:** ESP32‑C5 (5 GHz), external RF modules (nRF24 / CC1101), optional LCD front‑end.

---

## v1 scope (Wi‑Fi)

Everything in v1 is **passive** — WiScope listens, it does not transmit or disrupt.

- **Scan the air:** channel hopping across the 2.4 GHz band.
- **Discover Access Points:** SSID, BSSID, channel, RSSI, encryption type.
- **Discover clients (stations)** and map which client is associated with which AP.
- **Channel statistics:** airtime / utilization per channel.
- **Capture to `.pcap`** on the microSD card — open and analyze in Wireshark.
- **Live Wireshark capture:** stream frames from the ESP32 to Wireshark on your laptop in real time, in addition to the saved `.pcap` files.
- **4‑way handshake capture:** detect and flag WPA2 **EAPOL** frames, and signal when a complete handshake has been captured for one of *your* networks — a hands‑on way to understand how WPA2 authentication actually works.
- **Web dashboard:** the ESP32 serves a small web UI (SoftAP) with live tables of APs, clients and channel activity.
- **JSON API endpoint:** the same data exposed in a clean machine‑readable format — this is the seam the future AI analysis layer plugs into.

### Not in v1 (but the architecture is ready for them)

- BLE scanning & analysis
- External RF modules (nRF24 / CC1101) and sub‑GHz
- ESP32‑C5 / 5 GHz
- AI‑powered analysis consuming the JSON API

> ❌ **Out of scope by design:** RF jamming / deauth‑based disruption. These affect other people's devices and are illegal in most jurisdictions, so they are not part of WiScope's core.

---

## Architecture

Layered so each future addition enters at its own layer without breaking the rest:

```
┌──────────────────────────────────────────────┐
│  UI            web dashboard  (LCD later)      │
├──────────────────────────────────────────────┤
│  Services      web server · JSON API           │
│                (AI uplink later)               │
├──────────────────────────────────────────────┤
│  Data          in‑memory model (APs/clients)   │
│                · pcap writer · SD · live stream │
├──────────────────────────────────────────────┤
│  Capture core  promiscuous callback →          │
│                frame parser → PSRAM ring buffer │
├──────────────────────────────────────────────┤
│  Radio / HAL   Wi‑Fi radio                      │
│                (nRF24 · C5 drivers later)       │
└──────────────────────────────────────────────┘
```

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

## Status

🚧 Early design / scoping. Firmware not yet written. This README captures the agreed v1 plan.
