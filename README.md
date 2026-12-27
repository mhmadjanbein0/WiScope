<p align="center">
  <img src="assets/logo.svg" alt="WiScope logo" width="200">
</p>

<h1 align="center">WiScope</h1>

<p align="center"><strong>See what your Wi-Fi and Bluetooth reveal, with an inexpensive ESP32-S3.</strong></p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#learn-how-it-works">Learn how it works</a> ·
  <a href="docs/experiments.md">Experiments</a> ·
  <a href="#status">Status</a>
</p>

An ESP32-S3 listens to the Wi-Fi frames in the air and sends them over USB to your computer. There a dashboard shows networks, devices, how much each one transfers and how crowded the channels are. It also checks how well your network is protected, and lists what changes around you. One click switches it to Bluetooth Low Energy, to see watches, trackers and beacons, and another one to a radio receiver (SDR) that shows how strong every signal in the band is. With a small extra radio module, it also shows how busy the whole band is, whoever is sending. It is passive: it never joins a network, transmits or disturbs anything.

<img src="docs/images/dashboard-dark.png" alt="The WiScope dashboard: networks across the band, the security check, a list of what happened, frames over time, activity and busy time per channel, data per device, and when each device is active.">

*The dashboard with invented example data.*

> [!WARNING]
> WiScope is for learning. Use it only on networks and devices that you own or have permission to test. Intercepting other people's traffic is illegal in most countries.

## Why this project

Almost every ESP32 wireless tool, such as Marauder, Bruce or ESP32-DIV, is built on one ability: the ESP32 can put its radio into **promiscuous mode** and listen to the raw 802.11 frames in the air. Capturing handshakes, analyzing traffic and even attacks all start there.

WiScope takes that one ability and does it carefully: clean, modular, tested and well explained. The question behind it is simple. **How much can such a small board find out about your own devices, just by listening?**

## What it does

| Feature | Details |
|---------|---------|
| 📡 **Scans the air** | Goes through channels 1 to 13, or stays on one. Widens to 40 MHz by itself when a network uses it. |
| 🛜 **Finds networks** | Name (SSID), address (BSSID), channel, width, signal, security and maker. |
| 📱 **Finds devices** | Which device is on which network, its signal and who made it. |
| 📊 **Measures data per device** | How many data frames each one sends and receives, how many had to be sent again, and when it is active. This works even when the data itself is too fast for the ESP32 to read. |
| 🚦 **Measures the channels** | Frames per second by type, and how much of the time each channel is busy. |
| 🔑 **Follows the WPA2 handshake** | Shows each of the four EAPOL messages live, with an explanation, and tells you which ones were missed. |
| 🛡️ **Checks the security** | Shows for each network whether WPS is on and whether disconnect messages are protected (PMF), and warns when many devices are being disconnected. |
| 🕒 **Remembers what happened** | Networks that appear, go, change their channel or their security, and devices that leave. |
| 🔵 **Finds Bluetooth LE devices** | Name, company, type and signal over time. Recognizes iBeacon, Eddystone and other known formats. |
| 🌈 **Measures the whole band** | How busy each MHz from 2400 to 2483 is, with the Wi-Fi networks above it. This also shows what is neither Wi-Fi nor Bluetooth, such as a microwave oven. Needs an nRF24L01+ module. |
| 📻 **Works as a receiver (SDR)** | How strong the signals from 2402 to 2482 MHz are, about 8 pictures per second, whoever is sending. Needs no extra module. Wi-Fi and Bluetooth pause meanwhile. |
| 🖥️ **Live dashboard** | Charts and tables in the browser, light or dark, on your computer only. |
| 📄 **Makes a report** | One click gives a two-page summary of the Wi-Fi to save as PDF. Names and addresses are hidden unless you want them. |
| 🦈 **Works with Wireshark** | Every frame arrives unchanged, with its time, signal and speed. Save it as `.pcap`, or watch it live with one click on the dashboard. Bluetooth gets a file and a window of its own. |
| ⏪ **Replays captures** | Plays a saved file in the dashboard, without a board. |
| 🔌 **JSON API** | The same data for your own programs, and later for AI analysis. |

Everything is **passive**. WiScope listens, and nothing in it asks the radio to transmit.

### The interesting part

The ESP32 can hardly read modern, fast Wi-Fi data. But the receiver confirms each delivery with a small, slow frame, the *block ack*, and WiScope counts those. In a test next to a laptop it counted 99% of the packets the laptop sent and 98% of those it received. In an earlier test, with 22 MB of traffic, it could read only 0.03 MB of the data itself. [Here is how that works.](docs/promiscuous-mode.md#measuring-data-that-cannot-be-read)

## Learn how it works

Six short pages with drawings explain everything from the beginning:

1. **[How Wi-Fi works](docs/how-wifi-works.md)**: channels, frames, and how devices share the air
2. **[Promiscuous mode](docs/promiscuous-mode.md)**: how the ESP32 listens, and what it cannot hear
3. **[The 4-way handshake](docs/handshake.md)**: how a device proves that it knows the password without sending it
4. **[Bluetooth Low Energy](docs/bluetooth.md)**: how watches and beacons call out, and what they say about themselves
5. **[The whole band](docs/spectrum.md)**: how a second radio finds what the ESP32 cannot understand, and how to connect it
6. **[Try it yourself](docs/experiments.md)**: sixteen experiments with your own network and devices, and filters for Wireshark

## Quick start

You need:

- An **ESP32-S3 N16R8** board (16 MB flash, 8 MB PSRAM) and a USB cable. The PSRAM holds the frames that arrive in bursts. No SD card is needed, because the computer saves the captures.
- [PlatformIO](https://platformio.org/)
- Python 3.8 or newer
- Optional: an **nRF24L01+** module and seven wires, to [measure the whole band](docs/spectrum.md#connecting-the-module)
- Optional: [Wireshark](https://www.wireshark.org/), to open captures, and to show who made a device and what kind of Bluetooth device it is

```
git clone https://github.com/mhmadjanbein0/WiScope
cd WiScope
pip install pyserial
pio run -t upload           # build and flash the board
python tools/dashboard.py   # open the dashboard
```

The first build downloads several hundred MB of ESP32-S3 tools. On Windows, build from PowerShell or VS Code, because the tool installer does not run in Git Bash.

The dashboard opens at `http://127.0.0.1:8088`, and only your computer can reach it. The radio first goes through all channels. To study your own network, click it and keep the radio on its channel.

**To save what you found**, click your network and then "Make a report". A new page opens, with "Save as PDF" at the top. The names and addresses of all networks and devices are replaced, such as "Network A" and "Device 1", so you can share it. "Hide names and addresses" does the same on the dashboard, for screenshots.

**To see a handshake**, stay on the channel of your network, then turn Wi-Fi off and on again on one of your devices. While the radio goes through all channels, it is usually somewhere else when it happens.

**To check the security of your network**, click it on the map or in the table. "Security check" then shows what is good, what is not, and what to change in the router. "What happened" next to it lists what changed since you started. [Here is what each point means.](docs/handshake.md#what-else-to-check-in-your-router)

<img src="docs/images/dashboard-security-dark.png" alt="The security check of a network: WPA2 is good, but WPS is on and disconnect messages are not protected. Next to it, the list of events warns about 86 disconnect messages in a short time." width="880">

**To see Bluetooth devices**, click "Bluetooth" at the top. Tick "Also listen to Wi-Fi" to have both in turns. Then [each one hears about half](docs/bluetooth.md#one-radio-for-two-jobs).

<img src="docs/images/dashboard-bluetooth-dark.png" alt="The Bluetooth part of the dashboard: the signal of each device over the last minute, and a table with name, company, type and address." width="880">

**To see the whole band**, [connect the module](docs/spectrum.md#connecting-the-module) and tick "Measure the whole band" on the Wi-Fi screen. It works next to Wi-Fi and Bluetooth and takes no time from them.

<img src="docs/images/dashboard-spectrum-dark.png" alt="The spectrum on the dashboard: Wi-Fi networks as boxes, a line that shows how busy each MHz is, and the last minute as a waterfall, bright where it was busy." width="880">

**To see how strong the signals are**, click "SDR" at the top. The board then works as a radio receiver, without an extra module. It has one radio, so Wi-Fi and Bluetooth pause until you go back. [How to read this screen.](docs/spectrum.md#the-esp32-as-a-receiver)

<img src="docs/images/dashboard-sdr-dark.png" alt="The SDR screen: how strong the signal is at each frequency now, on average and at most, with the channels of Wi-Fi and Bluetooth LE above, and the last minute as a waterfall. A laptop fills the part from 2439 to 2475 MHz." width="880">

*The last picture is a real recording of a laptop on channel 8. The others show invented example data.*

<details>
<summary><strong>If something does not work</strong></summary>

- **The board stays silent after flashing:** press `RST` once. This happens when it was put into download mode by hand with `BOOT`.
- **The port is busy:** only one program can use the board at a time.
- **The dashboard says that the board uses another protocol:** the board and the programs must match. Flash the board again. This is also needed when you update from an older version.
- **The nRF24L01+ module does not answer:** check the wires with [the drawing](docs/spectrum.md#connecting-the-module). It needs 3.3 V, never 5 V.
- **"Made by" or "Company" is empty:** install Wireshark on the computer, because the lists come from there. They need a few seconds to load. Private addresses, which most phones use, have no maker.

</details>

## Other ways to use it

```
python tools/dashboard.py --channel 6 -o captures/lab.pcap  # stay on a channel, save everything
python tools/dashboard.py --channel 6 --wireshark           # dashboard and live Wireshark together
python tools/dashboard.py --listen both -o captures/lab.pcap  # Bluetooth too, in captures/lab-ble.pcap
python tools/dashboard.py --spectrum -o captures/lab.pcap   # the whole band too, in captures/lab-spectrum.csv
python tools/dashboard.py --listen sdr                      # start as a radio receiver
python tools/dashboard.py --replay captures/lab.pcap        # play a capture, no board needed
python tools/wiscope.py                                     # only save, to captures/<date>.pcap
python tools/wiscope.py --channel 6 --wireshark             # watch live in Wireshark
python tools/wiscope.py --listen ble --wireshark            # the same for Bluetooth
pio device monitor                                          # text output of the board
```

Your own programs can read `http://127.0.0.1:8088/api/state?seconds=60` while the dashboard runs. Add `&hide=1` to leave out names and addresses. What the receiver hears is at `/api/sdr`.

Captures also contain your neighbours' devices, so keep them to yourself. Git ignores them in this project.

## Limits

- It hears 2.4 GHz only, and understands Wi-Fi 4 (802.11n) and older. It cannot read Wi-Fi 6 data.
- One channel at a time. The data per device is complete only while the radio stays on one channel.
- One radio for Wi-Fi and Bluetooth. Listening to both means hearing about half of each.
- Of Bluetooth it hears only the advertisements of Bluetooth LE: no connections, no music, and no long advertisements of Bluetooth 5.
- As a receiver (SDR) it hears no Wi-Fi and no Bluetooth, the levels are not dBm, and the recording is not saved.
- The nRF24L01+ module notices only strong signals, and it cannot tell who sent them.
- It misses fast frames from far away, so a quiet chart does not prove that the air is quiet.

How to read the numbers, what they include and what they miss: [for Wi-Fi](docs/promiscuous-mode.md#how-to-read-the-numbers), [for Bluetooth](docs/bluetooth.md#how-to-read-the-numbers) and [for the whole band](docs/spectrum.md#how-to-read-the-numbers).

## How it is built

<img src="docs/images/architecture.svg" alt="The ESP32-S3 captures Wi-Fi frames and Bluetooth advertisements, measures the band with an nRF24L01+ module, and sends them over USB. On the computer, a receiver passes them to a capture file, to Wireshark and to a model. A local web server turns the model into the dashboard, the report and a JSON API." width="880">

What happens inside the board, step by step, is in [Promiscuous mode](docs/promiscuous-mode.md).

The dashboard runs on the computer because the ESP32 has one radio. To serve a page over Wi-Fi, it would have to stay on one channel and transmit.

The parts are separate layers, so that a new one fits in without changing the rest:

| Layer | Now | Later |
|-------|-----|-------|
| **What you see** | Web dashboard | LCD on the board |
| **Services** | Local web server, JSON API | AI analysis |
| **Data** | Networks, devices, usage, channels, handshakes, Bluetooth LE devices, how busy the band is | |
| **Capture** | Frames and advertisements over USB, `.pcap`, `.csv`, Wireshark | |
| **Radio** | Wi-Fi and Bluetooth LE of the ESP32-S3, nRF24L01+ module | CC1101, ESP32-C5 for 5 GHz |

<details>
<summary><strong>What each file does</strong></summary>

| Path | What it does |
|------|--------------|
| `src/capture.*` | Promiscuous mode, timestamps, frame queue in PSRAM |
| `src/ble.*` | Passive Bluetooth LE scan, and its own queue in PSRAM |
| `src/spectrum.*` | Measures the band with the nRF24L01+ module, in a task of its own |
| `src/sdr.*` | Takes raw samples from the radio of the ESP32-S3, in a task of its own |
| `src/main.cpp` | Channel hopping, text and stream modes, commands |
| `src/console.*` | Text and commands on both USB connectors |
| `lib/ieee80211/` | 802.11 frame parser, no ESP32 dependency |
| `lib/discovery/` | Tables of networks and clients, handshake tracking |
| `lib/nrf24/` | Driver for the nRF24L01+, receiving only, no ESP32 dependency |
| `lib/receiver/` | Turns raw samples into how strong each part of the band is, no ESP32 dependency |
| `lib/wire/` | USB packet format, no ESP32 dependency |
| `tools/wiscope.py` | Capture program: raw frames and advertisements to `.pcap` and live Wireshark, the spectrum to `.csv` |
| `tools/dashboard.py` | Dashboard program: reads the board or a saved capture, serves the page and the JSON API |
| `tools/airmodel.py` | Turns frames into networks, devices and channel activity |
| `tools/blemodel.py` | Turns advertisements into Bluetooth devices with a name, a company and a type |
| `tools/spectrum.py` | How busy each MHz is, now and over time |
| `tools/receiver.py` | Keeps the last minute of what the board hears as a receiver (SDR) |
| `tools/airtime.py` | How long frames and reservations keep a channel busy |
| `tools/events.py` | Notices networks that come, go or change, and disconnected devices |
| `tools/security.py` | Judges what a network announces about its protection |
| `tools/handshake.py` | Follows 4-way handshakes message by message |
| `tools/report.py` | Hides names and addresses, and writes the summary of the report |
| `tools/makers.py` | Who made a device, and the names of Bluetooth companies, services and types, from the installed Wireshark |
| `tools/dashboard/` | The pages themselves, the dashboard and the report: HTML, CSS and JavaScript, no libraries |
| `docs/` | How Wi-Fi, promiscuous mode, the handshake, Bluetooth LE and the measuring of the band work, with drawings |

</details>

The tests need no board:

```
pio test -e native                  # C++ libraries (needs g++)
python -m unittest discover tools   # programs on the computer
```

## Status

The latest release is [v3.0.0](https://github.com/mhmadjanbein0/WiScope/releases/tag/v3.0.0). The security check, the list of events and the SDR mode are newer: they are in the code here, and will be in the next release. The [changelog](CHANGELOG.md) lists every change.

This is what has been tested:

| Part | State |
|------|-------|
| Promiscuous mode, channel hopping, 20/40 MHz, frame parser | Tested on the board |
| Saving `.pcap` files | Tested on the board, files checked with Wireshark |
| Networks, devices, activity per channel | Tested on the board |
| Data per device | Tested on the board, two tests against the counters of a laptop |
| Repeated frames | Tested on the board, but only a lower limit: the laptop reported far more |
| Busy time per channel | Tested on the board, not compared with a measuring device |
| WPA2 handshake | Tested on the board with a real phone, checked with Wireshark |
| WPA3 handshake | Not tested |
| Security check | Tested on the board. WPS and PMF of 724 real beacons were read exactly as Wireshark reads them, but none of these networks had PMF |
| List of events | A phone hotspot that was switched on and off was noticed on the board. The other events are tested only with example data |
| Warning about many disconnected devices | Tested only with example data |
| Dashboard, replay and JSON API | Tested on the board, in light and dark |
| Report as PDF | Tested on the board and with saved captures, printed with Microsoft Edge |
| Live view in Wireshark | Tested on the board, alone and together with the dashboard: Wireshark received the same frames as the file |
| Bluetooth LE devices | Tested on the board. 472 real advertisements were read exactly as Wireshark reads them. The number of devices was not compared with another scanner |
| iBeacon, Eddystone and AltBeacon | Tested only with example data, not with a real beacon |
| Switching between Wi-Fi, Bluetooth, both and SDR | Tested on the board, nothing was lost on the way to the computer |
| Bluetooth in `.pcap` files, Wireshark and replay | Tested on the board, files checked with Wireshark |
| The whole band with an nRF24L01+ | Tested on the board with one module. A microwave oven was clearly visible in two runs. Not compared with a measuring device |
| The ESP32 as a receiver (SDR) | Tested on the board. The signal of a laptop was heard at the right frequencies. The levels were not compared with a measuring device |
| Saving and replaying the spectrum | Tested on the board, together with Wi-Fi and Bluetooth |

## Roadmap

| Version | Focus |
|---------|-------|
| v1 | Passive Wi-Fi on 2.4 GHz |
| v2 | Bluetooth Low Energy next to Wi-Fi |
| **v3** (now) | The whole 2.4 GHz band with an nRF24L01+ module: everything above |
| v4 | 5 GHz with an ESP32-C5 |
| v5 | AI analysis that reads the JSON API |
| Later | A CC1101 module for frequencies below 1 GHz |

**Not planned, on purpose:** jamming, deauthentication or any other attack. They affect other people's devices and are illegal in most countries.

## License

[MIT](LICENSE)
