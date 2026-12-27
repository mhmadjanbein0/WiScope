# Changelog

## Not released yet

### New

- A security check for each network: is WPS on, are disconnect messages protected (PMF), and is the first WPA still allowed? The report has it too
- A list of what happened: networks that appear, go or change, and devices that are disconnected
- A warning when many devices are disconnected within a short time
- A button on the dashboard opens Wireshark, live, or with the file that is playing
- An SDR screen: the board works as a radio receiver and shows how strong the signals in the whole band are, without an extra module. Wi-Fi and Bluetooth pause meanwhile. It also works in the serial monitor, with the command `sdr`

### Changed

- The dashboard has three screens: Wi-Fi, Bluetooth and SDR. "Both" is now a tick on the first two: "Also listen to Bluetooth" or "Also listen to Wi-Fi"
- How busy the whole band is (with the nRF24L01+) is on the Wi-Fi screen only
- The spectrum looks like the screen of a radio receiver: how busy each MHz is now, on average and in its busiest second, and a waterfall below it

Flash the board again for this. The programs no longer work with the firmware of v3.0.0.

## v3.0.0

WiScope can now measure how busy the whole 2.4 GHz band is, whoever is sending. It needs an nRF24L01+, a small radio module for a few dollars. Without one, everything else works as before.

![The spectrum on the dashboard with invented example data](https://raw.githubusercontent.com/mhmadjanbein0/WiScope/v3.0.0/docs/images/dashboard-spectrum-dark.png)

### New

- A chart of how busy each MHz from 2400 to 2483 is, with the Wi-Fi networks above it, and how it changed over time
- It also shows what is neither Wi-Fi nor Bluetooth, such as a microwave oven
- It works next to Wi-Fi and Bluetooth and takes no time from them
- `-o` saves the measurements as a table, such as `lab-spectrum.csv` next to `lab.pcap`, and `--replay` plays both together
- `--spectrum` for both programs, and the commands `spectrum on` and `spectrum off` on the board
- The spectrum in the JSON API
- A new page explains [how it works and how to connect the module](https://github.com/mhmadjanbein0/WiScope/blob/v3.0.0/docs/spectrum.md), and there are three new experiments

### When you update from v2

- Flash the board again, even without the module. The programs and the board now use a newer protocol and must match.
- Captures from older versions still play.

### Good to know

- The module only knows whether there is a signal stronger than about -64 dBm. Weak signals stay invisible, and it cannot tell who sent them.
- A sender that is very close looks wider than it is.
- The PDF report still covers only Wi-Fi.
- It only listens. Use it on networks and devices that you own or have permission to test.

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
