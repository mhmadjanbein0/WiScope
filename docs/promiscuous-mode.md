# Promiscuous mode

*[← How Wi-Fi works](how-wifi-works.md) · Part 2 of 4 · [The 4-way handshake →](handshake.md)*

A Wi-Fi radio hears every frame on its channel. Normally it hands over only those that are for its own device. In **promiscuous mode** it hands over all of them. That one switch turns an inexpensive ESP32 into a Wi-Fi analyzer.

<img src="images/promiscuous.svg" alt="In normal mode the radio passes on only frames for this device. In promiscuous mode it passes on every frame it can decode." width="880">

## Turning it on

This is the core of [`src/capture.cpp`](../src/capture.cpp), shortened:

```cpp
esp_wifi_init(&config);
esp_wifi_set_mode(WIFI_MODE_NULL);              // no network, no hotspot: only listen
esp_wifi_start();

esp_wifi_set_promiscuous_filter(&types);        // management, control and data frames
esp_wifi_set_promiscuous_ctrl_filter(&controlTypes);  // every kind of control frame
esp_wifi_set_promiscuous_rx_cb(&onFrame);       // call this for each frame
esp_wifi_set_promiscuous(true);

esp_wifi_set_channel(6, WIFI_SECOND_CHAN_ABOVE);  // channel 6, 40 MHz wide
```

Two details are easy to miss:

- **Control frames are off by default.** Without the filter lines you never see RTS, CTS or block acks, and WiScope relies on them.
- **The width matters.** With a 20 MHz radio you miss the data of a 40 MHz network. In our test on the same network the board heard 33 data frames with 20 MHz and 2,103 with 40 MHz. The beacon says how wide the network is, so WiScope reads it there and adjusts.

## The way of a frame

<img src="images/pipeline.svg" alt="A frame goes from the radio to a callback, a queue in PSRAM and the main loop, then over USB to the programs on the computer." width="880">

1. **Callback.** The Wi-Fi driver calls `onFrame()` from its own task. While this function runs, the driver cannot deliver the next frame. So it copies the frame, notes the time and speed, and returns. It does not print, search or wait.
2. **Queue.** Frames arrive in bursts. A queue of 1 MB in PSRAM holds them until the main loop has time. If it ever fills up, WiScope counts the lost frames and shows the number.
3. **Main loop.** It parses frames, changes channels and sends every frame to the computer.
4. **USB.** Bytes can get lost, so each packet has a clear end and a checksum. The computer notices a damaged packet, skips it and counts it. [`lib/wire/wire.h`](../lib/wire/wire.h) describes the format.
5. **Computer.** The programs save the frames for Wireshark, or work out networks, devices, usage and handshakes.

**Why is the dashboard on the computer?** The ESP32 has one radio. To serve a page over Wi-Fi it would have to stay on one channel and transmit, and could no longer listen freely.

## What it cannot hear

Promiscuous mode does not make the radio better. It still has to decode each frame:

| Not heard | Why |
|-----------|-----|
| Anything on 5 GHz and 6 GHz | The ESP32-S3 has only a 2.4 GHz radio |
| Wi-Fi 6 data | The radio understands Wi-Fi 4 (802.11n) and older |
| Data sent over several antennas at once (MIMO) | The driver reports only its length, not its content |
| Fast frames from far away | The signal is too weak for that speed |
| Other channels | One radio, one channel at a time |

So a quiet chart does not prove that the air is quiet.

## Measuring data that cannot be read

This was the most interesting problem of the project. The board could read almost none of the data between a laptop and its router. How can it still say how much there was?

The answer is in the small frames around the data. They are slow enough to be heard:

- The **block ack** lists the numbers of the frames that arrived. WiScope counts each number once. That gives the data per device.
- **CTS** and other frames say how long the channel is reserved. WiScope adds up these times. That gives the busy time.

We compared it with the laptop's own counter while it sent and received about 22 MB:

| Packets | Laptop's counter | WiScope | |
|---------|-----------------:|--------:|--:|
| Sent | 7,844 | 7,621 | 97% |
| Received | 8,118 | 7,783 | 96% |

In the same test, the board could read only 0.03 MB of the data itself.

This was one test in one place, on one channel, so your numbers may differ. The busy time could not be compared with a measuring device.

### Counting what was missed too

The board does not hear every block ack either. When the router is in another room, its confirmations arrive weakly and many are lost. But a device numbers its data frames one after another. If a block ack ends at 20 and the next one we hear ends at 85, then 65 frames were sent, whether we heard about them or not.

We tried that with the board next to the laptop and a weak router (about -82 dBm), and compared it with the counter of the laptop's Wi-Fi card:

| Packets | Wi-Fi card | WiScope | |
|---------|-----------:|--------:|--:|
| Sent | 3,069 | 3,026 | 99% |
| Received | 3,393 | 3,316 | 98% |

The count can only be too low, with one exception: a device that leaves and comes back starts with a new number. So WiScope starts again after a handshake and after 10 seconds of silence.

### Frames that were sent again

A block ack also shows what did *not* arrive. If it confirms 101, 103 and 104, then 102 is missing. When a later one confirms 102 as well, the frame was sent again. Many repeats mean a weak signal or a crowded channel, and they make Wi-Fi slow even when it is not busy.

This number is only a lower limit, and the real one can be far higher. In the test above, the Wi-Fi card reported more than 300 sends that needed another try, and WiScope noticed only 35 repeats. One likely reason: when a whole group of frames is lost, nobody sends a block ack, so there is nothing to hear. Use it to compare two moments or two places, not as an exact value.

## How to read the numbers

- **Repeated** is a lower limit. A high value means trouble, but a low one does not prove that all is well.
- **Data per device** counts frames, not bytes. The rough size takes 1,500 bytes for each one, which is too high for a device that sends many small messages. While the radio goes through all channels, it misses most deliveries.
- **How busy a channel is** is a lower limit. There can be traffic that the board does not hear.
- **Made by** needs Wireshark on the computer, because the list of makers comes from there. Private addresses have no maker.
- **A device** appears only after it exchanged data. A silent one stays invisible.

## So how much can a cheap board learn?

This is the question the project started with. Without the password, from the outside:

| Can be seen | Cannot be seen |
|-------------|----------------|
| Networks: name, channel, security, maker | Websites, messages, passwords |
| Devices on each network, and often who made them | Which app is being used |
| When a device is active, second by second, and roughly how much it transfers | The name of a device or its owner |
| When a device joins | The Wi-Fi password itself |
| How crowded each channel is | Anything on 5 GHz |

On an **open network**, without a password, the body is not encrypted by Wi-Fi either. Then only the encryption of the websites and apps themselves (HTTPS) protects the content.

"Who is home, and when" can be personal, even without any content. Treat captures as private: they also contain your neighbours' devices. Do not publish them.

## Read more

- [Espressif: Wi-Fi driver guide, with the sniffer mode](https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32s3/api-guides/wifi.html)
- [Espressif: Wi-Fi functions](https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/network/esp_wifi.html)
- [Radiotap: the header that carries signal and speed in a `.pcap` file](https://www.radiotap.org/)

---

Next: [The 4-way handshake →](handshake.md)
