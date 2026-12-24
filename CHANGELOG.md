# Changelog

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
