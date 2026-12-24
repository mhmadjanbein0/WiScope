# How Wi-Fi works

*Part 1 of 4 · [Promiscuous mode →](promiscuous-mode.md)*

Wi-Fi is radio. Everything a phone or router sends goes out in all directions, and every radio nearby can hear it. The privacy comes from encryption, not from the air. This page explains what is being sent, which is all you need to understand what WiScope shows.

## Channels: where Wi-Fi happens

The 2.4 GHz band is divided into 13 channels (11 in North America). A network picks one and stays there.

<img src="images/channels.svg" alt="The 13 channels of the 2.4 GHz band. Neighbouring channels overlap, but 1, 6 and 11 do not." width="880">

Channels are only 5 MHz apart, but a network needs 20 MHz, so it also covers its neighbours. That is why routers are usually set to 1, 6 or 11.

A network can also join two channels into one of 40 MHz. That doubles its speed, and it takes half of the band.

A radio hears one channel at a time. To see the whole band, WiScope listens to each channel for 0.3 seconds and moves on. One round takes about 4 seconds, so it misses most of what happens on any single channel. To study one network, stay on its channel.

## Frames: what is sent

Data travels in packets called **frames**. There are three kinds:

| Kind | Purpose | Examples |
|------|---------|----------|
| **Management** | Finding, joining and leaving networks | Beacon, probe request, association |
| **Control** | Traffic rules on the channel | RTS, CTS, acknowledgement (ACK), block ack |
| **Data** | The content: web pages, video, messages | Data, QoS data |

The best known is the **beacon**. A network sends one about ten times per second, to say "I am here, this is my name, and this is how to join me". The list of networks on your phone is made from beacons, and so is the one in WiScope.

<img src="images/frame.svg" alt="The parts of a data frame: a readable header with type, duration, addresses and number, then the encrypted body and a checksum." width="880">

Look at the split in the middle. Encryption covers the body. The header stays readable, because every radio must know whom a frame is for *before* it can decrypt anything. So anyone nearby can see which devices talk, when and how much, but not what they say.

### Addresses

Every device has a **MAC address** of 6 bytes, such as `24:0a:c4:70:9e:15`. The first half usually tells who made the device. WiScope looks it up to fill in "Made by".

An address like that would let shops and cities follow people around. So modern phones and laptops use a made-up **private address**, often a different one for each network. You can recognise one by its second digit, which is `2`, `6`, `a` or `e`.

## Sharing the air

Only one device can send on a channel at a time. If two send together, both frames are usually lost. So everyone follows the same rules:

1. **Listen first.** If somebody is sending, wait.
2. **Wait a random moment** before starting, so that two waiting devices do not start together.
3. **Expect an answer.** The receiver confirms each delivery. Without a confirmation, the sender tries again.

For larger deliveries, the sender often reserves the channel first:

<img src="images/sharing-the-air.svg" alt="RTS asks for the channel, CTS allows it, up to 64 data frames follow, and a block ack confirms them." width="880">

The number in the **Duration** field tells everyone else how long to stay quiet.

This is why a crowded channel is slow even with a strong signal: devices spend their time waiting. WiScope shows it as "How busy each channel is".

## Speed

Sending the same 1,500 bytes can take very different times:

| Speed | Time on the air |
|-------|-----------------|
| 1 Mbit/s, the oldest and most robust | 12.5 ms |
| 54 Mbit/s, 802.11g | 0.25 ms |
| 150 Mbit/s, 802.11n with 40 MHz | 0.12 ms |

A slow, distant device takes a hundred times as long for the same data, and everyone else waits for it.

Fast sending needs a strong, clean signal. Devices choose the speed that *their partner* can still understand. Somebody listening from another place may not. Control frames and beacons are sent slowly, so that everyone can follow them. This difference matters a lot for the next page.

## Signal strength

Signal is measured in **dBm**. The numbers are negative, and closer to zero is stronger. Every 10 dB less means a tenth of the power.

| Signal | What to expect |
|--------|----------------|
| -40 dBm | Same room |
| -60 dBm | Good |
| -75 dBm | Works, but slowly |
| -90 dBm | Barely heard |

WiScope shows the signal **where the board is**. Your phone, in another place, gets a different one.

---

Next: [Promiscuous mode →](promiscuous-mode.md)
