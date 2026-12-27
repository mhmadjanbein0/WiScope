# Bluetooth Low Energy

*[← The 4-way handshake](handshake.md) · Part 4 of 6 · [The whole band →](spectrum.md)*

Watches, earbuds, trackers and sensors use the same 2.4 GHz band as Wi-Fi, but they speak **Bluetooth Low Energy** (Bluetooth LE). A device that wants to be found calls out again and again: "I am here, and this is what I am." Such a call is an **advertisement**. It is not encrypted, because it is meant for strangers. WiScope collects these calls and shows who is around.

<img src="images/dashboard-bluetooth-dark.png" alt="The Bluetooth part of the dashboard: number of devices, a line for the signal of each device over the last minute, and a table with name, signal, company, type and address." width="880">

*The dashboard with invented example data.*

## Three channels for calling out

<img src="images/ble-channels.svg" alt="The 40 channels of Bluetooth LE. The advertising channels 37, 38 and 39 lie at the edges of Wi-Fi channels 1, 6 and 11 and between them." width="880">

A device sends the same advertisement on channels 37, 38 and 39, one after another. Then it pauses, from 20 milliseconds up to 10 seconds. A short pause means that it is found quickly, a long one saves the battery.

WiScope listens to one of the three at a time and changes every 0.1 seconds. That is enough, because everything is repeated on all three.

## What an advertisement says

<img src="images/advertisement.svg" alt="An advertisement has a kind, an address, up to 31 bytes of data and a checksum. The example data contains flags, the name Heart Band and the heart rate service." width="880">

31 bytes are not much, so each device chooses what to say:

| Part | Example | In the dashboard |
|------|---------|------------------|
| Name | "Heart Band" | Name |
| Number of a company | `004c` is Apple | Company |
| Appearance | `00c1` is a sports watch | Type |
| Services | `180d` is heart rate, `180f` is battery | Type, or "Also says" |
| A known format | iBeacon, Eddystone, Fast Pair | "Also says" |

**Beacons** do nothing but advertise. Shops and museums use them so that an app knows where you are. An iBeacon sends a fixed number, and Eddystone can also send a link.

The lists that turn numbers into names come from the Bluetooth SIG, the organization behind the standard. WiScope takes them from the Wireshark on your computer.

Nobody checks what a device says about itself. Anyone can send any name, so do not trust it.

## Addresses that change

If a watch always used the same address, anyone could follow its owner through the city. So there are several kinds, and "Kind of address" shows which one it is:

| Dashboard | What it means |
|-----------|---------------|
| Fixed | Given by the maker, as with Wi-Fi. The first half tells who made it |
| Random, stays | Made up by the device, and kept at least until it restarts |
| Private, changes | Made up again and again. The standard suggests every 15 minutes |

Some private addresses contain a riddle that only paired devices can solve. So your watch still recognizes your phone, and nobody else does.

After a change, the same device appears in WiScope as a new one. **We do not try to connect the old address with the new one.** It is sometimes possible, but it is exactly what the change is meant to prevent.

## Why so many have no name

A phone that searches for devices also *asks* each one for more. That is an **active scan**, and the answer often contains the name. To ask, it has to transmit.

WiScope uses a **passive scan** and never asks. So a phone app may show more names than WiScope.

This is the core of [`src/ble.cpp`](../src/ble.cpp), shortened:

```cpp
ble_gap_disc_params params = {};
params.itvl = 160;             // change the channel every 160 x 0.625 ms = 100 ms
params.window = 160;           // and listen all of that time
params.passive = 1;            // never ask for more
params.filter_duplicates = 0;  // report every advertisement, not only new devices

ble_gap_disc(BLE_OWN_ADDR_PUBLIC, BLE_HS_FOREVER, &params, onEvent, nullptr);
```

## One radio for two jobs

The ESP32-S3 has a single radio for Wi-Fi and Bluetooth. If you tick "Also listen to Wi-Fi", they take turns, and each one hears about half. We measured it in one place, with the same devices around:

| Listening to | Wi-Fi beacons per second | Advertisements per second |
|--------------|-------------------------:|--------------------------:|
| Wi-Fi | 33 to 35 | - |
| Bluetooth | - | 18 to 19 |
| Both | 16 to 17 | 9 to 10 |

Use both to get an overview, and only one of them to measure something. With both, all counts are too low, the data per device included.

## What it cannot hear

| Not heard | Why |
|-----------|-----|
| What two connected devices say to each other | They leave the three channels and jump between the other 37 |
| Devices that do not advertise | Many stop once they are connected |
| Classic Bluetooth, used by most headphones for music | The ESP32-S3 supports only Bluetooth LE |
| Long advertisements of Bluetooth 5 | The Bluetooth library that comes with Arduino is built without them |
| Answers to an active scan | WiScope does not ask |

## How to read the numbers

- **Bluetooth devices** counts addresses. A phone that changed its address counts twice, so there may be fewer real devices.
- **Signal** depends on the device too, because some send with more power than others. Use it to see whether *one* device comes closer, not to compare the distance of two. The body of a person in between costs a lot of signal.
- **Heard** is not a measure of how much a device is used. It mostly shows how short its pauses are.
- **Company** is missing for many devices, because they do not say it.

## So how much can a cheap board learn?

| Can be seen | Cannot be seen |
|-------------|----------------|
| That there is a device, and how strong its signal is | What it sends to your phone, such as your pulse |
| Often the company, sometimes the name and the type | Who owns it, unless the name says so |
| When it comes and goes | Where it is, or how far away exactly |

Many people give their devices their own name, such as "Anna's watch". That name is then readable for everyone nearby. Look at yours in the table, and change it if you do not like that.

Advertisements belong to people around you. Look at your own devices, and do not publish a capture.

## Read more

- [Espressif: how devices find each other](https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32s3/api-guides/ble/get-started/ble-device-discovery.html)
- [Espressif: Wi-Fi and Bluetooth on one radio](https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32s3/api-guides/coexist.html)
- [Bluetooth SIG: the numbers of companies, services and appearances](https://www.bluetooth.com/specifications/assigned-numbers/)

---

Next: [The whole band →](spectrum.md)
