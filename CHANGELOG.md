# Changelog

## v2.0.0

WiScope now listens to Bluetooth Low Energy too. It shows the watches, trackers and beacons around the board, next to everything it already did for Wi-Fi.

![The Bluetooth part of the dashboard with invented example data](https://raw.githubusercontent.com/mhmadjanbein0/WiScope/v2.0.0/docs/images/dashboard-bluetooth-dark.png)

### New

- A switch on the dashboard: Wi-Fi, Bluetooth or both
- A table of Bluetooth LE devices with name, company, type, signal and kind of address. It recognizes iBeacon, Eddystone, AltBeacon, Fast Pair and Swift Pair
- A chart of the signal of each device over time
- Advertisements are saved to a `.pcap` file of their own, can be played again, and go live to a second Wireshark window
- `--listen wifi|ble|both` for both programs, and the commands `ble`, `wifi` and `both` on the board
- Bluetooth devices in the JSON API
- A new page explains [how Bluetooth LE works](https://github.com/mhmadjanbein0/WiScope/blob/v2.0.0/docs/bluetooth.md), and there are four new experiments

### When you update from v1

- Flash the board again. The programs and the board now use a newer protocol and must match.
- Captures from v1 still play.
- `wiscope.py` now creates a file only when there is something to save.

### Good to know

- Wi-Fi and Bluetooth share one radio. With "both", each hears about half.
- It hears advertisements only: no connections, no Classic Bluetooth, and no long advertisements of Bluetooth 5.
- It never asks devices for more, so many stay without a name.
- The PDF report covers only Wi-Fi.
- It only listens. Use it on networks and devices that you own or have permission to test.

## v1.0.0

The first release of WiScope: a passive Wi-Fi analyzer for the ESP32-S3, with a dashboard on your computer.

![The WiScope dashboard with invented example data](https://raw.githubusercontent.com/mhmadjanbein0/WiScope/v1.0.0/docs/images/dashboard-dark.png)

### What it does

- Finds the networks and devices around the board on 2.4 GHz, with signal, security and maker
- Counts the data of each device, even when it is too fast for the ESP32 to read. In a test next to a laptop it counted 98 to 99% of the packets
- Shows when each device is active, how busy each channel is, and how many frames had to be sent again
- Explains the WPA2 handshake live, message by message
- Saves captures as `.pcap`, plays them again, and sends frames live to Wireshark
- Makes a two-page report as PDF, with names and addresses hidden
- Four pages explain how Wi-Fi, promiscuous mode and the handshake work

### What you need

An ESP32-S3 N16R8 board, a USB cable, PlatformIO and Python 3.8 or newer. [Quick start](https://github.com/mhmadjanbein0/WiScope/blob/v1.0.0/README.md#quick-start)

### Good to know

- 2.4 GHz only, up to Wi-Fi 4, and one channel at a time. The numbers are lower limits.
- WPA3 handshakes were not tested.
- It only listens. Use it on networks that you own or have permission to test.
