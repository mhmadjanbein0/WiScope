# The whole band

*[← Bluetooth Low Energy](bluetooth.md) · Part 5 of 6 · [Try it yourself →](experiments.md)*

Wi-Fi and Bluetooth are not alone on 2.4 GHz. Microwave ovens, wireless keyboards, toys and cameras use the same band. The radio of the ESP32 understands only Wi-Fi and Bluetooth, and it hears one channel at a time. A second radio for a few dollars, the **nRF24L01+**, fills the gap. It understands neither of them, but it can tell for every MHz whether *something* is sending.

This part is optional. Without the module, everything else works as before.

<img src="images/dashboard-spectrum-dark.png" alt="The spectrum on the dashboard: Wi-Fi networks as boxes, below them a line that shows how busy each MHz is now, on average and in its busiest second, and below that the last minute as a waterfall, bright where it was busy." width="880">

*Invented example data. On the left a download on channel 1. In the middle a microwave oven, twice: it is wide, and no network explains it.*

## Connecting the module

<img src="images/nrf24-wiring.svg" alt="VCC to 3V3, GND to GND, CE to 9, CSN to 10, MOSI to 11, SCK to 12, MISO to 13. IRQ stays free." width="880">

1. Unplug the USB cable first.
2. Connect the seven wires. **VCC goes to 3V3. 5 V can destroy the module.**
3. If the module has a socket for an antenna, screw the antenna on.
4. Plug the cable in again and start the dashboard:

```
python tools/dashboard.py --spectrum
```

Or tick "Measure the whole band" on the Wi-Fi screen. If the module does not answer, the page says so. Then check the wires, above all MISO and MOSI, which are easy to swap. Short wires work better than long ones. If it answers only now and then, a capacitor of 10 µF or more between VCC and GND, close to the module, often helps.

You need the **nRF24L01+**, with the plus. The older nRF24L01 measures differently. We tested the version with an amplifier and an antenna.

## One bit, asked many times

The module cannot say how strong a signal is. It answers a single question: is there something stronger than about -64 dBm on this frequency right now? Yes or no.

One answer is worth little, because radios send in short bursts. So WiScope asks again and again. It goes through all 84 frequencies from 2400 to 2483 MHz, about 54 times per second, and counts:

<img src="images/looks.svg" alt="Three rows with 54 looks each. In 0, 5 and 27 of them there was a signal, so these frequencies are 0, 9 and 50 percent busy." width="880">

This is the core of [`lib/nrf24/nrf24.cpp`](../lib/nrf24/nrf24.cpp), shortened:

```cpp
for (uint8_t channel = 0; channel < kChannels; ++channel) {
    write(bus, kChannel, channel);  // 2400 MHz + channel
    bus.setCe(true);                // listen
    bus.waitUs(kLookUs);            // 175 us, until the answer is valid
    bus.setCe(false);
    heard[channel] = read(bus, kPowerDetector) & 1;
}
```

The module could also transmit, but WiScope has no code for that.

Because it is a radio of its own, it does not take time from the other one. The ESP32 can stay on the channel of your network while the module watches the whole band. In our test, the ESP32 heard as many beacons with the module on as with it off.

## Who is it?

The module does not know. The shape and the time give hints:

| Looks like | Could be |
|------------|----------|
| About 20 or 40 MHz wide, under the box of a network | Wi-Fi |
| Wide, comes and goes, and no network explains it | A microwave oven |
| Single spots all over the band | Bluetooth, which jumps from one frequency to the next |
| A few MHz, all the time | A camera, a baby monitor or another device with its own radio |

These are guesses. To be sure, switch the device off and see whether the signal goes away.

We did that with a microwave oven, about one meter away from the module:

| 2453 to 2466 MHz | Busy |
|------------------|-----:|
| While it was running | 18% |
| Before and after | 0.3% |

Other ovens can use another part of the band.

## How to read the numbers

- **Look at the scale first.** It ends at 20%, 40% or 100%, depending on the busiest second, and the colours follow it. So the same colour can mean more or less than a minute ago.
- **0% does not mean silence.** Anything weaker than about -64 dBm is invisible, and that includes most networks of your neighbours. WiScope shows their boxes, because the ESP32 hears much weaker signals.
- **A very close sender looks too wide.** Next to a laptop with a large download, all 84 frequencies became busy, not only those of its channel. From one meter away, the shape was in the right place, but still about 20 MHz too wide on each side. Keep the module away from the computer.
- **The number is a sample.** Each frequency is looked at for less than 1% of the time. Over a minute that gives a good share, but a single short burst is easily missed.
- **It is not the same as "How busy each channel is".** That chart adds up the frames that the ESP32 could read on its channel, weak ones too. This one counts any strong signal. The two do not have to agree.

## The file

With `-o`, the measurements are saved next to the capture:

```
python tools/dashboard.py --channel 6 --spectrum -o captures/lab.pcap
```

This writes `captures/lab.pcap` and `captures/lab-spectrum.csv`. A `.pcap` file holds frames, and this is not a frame, so it gets a simple table with a row per second:

| time (UTC) | sweeps | 2400 | 2401 | ... | 2483 |
|------------|-------:|-----:|-----:|-----|-----:|
| 2026-12-26 18:49:28.330 | 54 | 0 | 2 | ... | 0 |

"Sweeps" is how often the module went through the band in that second, and the other numbers say how often there was a signal. So 2 of 54 is 4%.

`--replay captures/lab.pcap` plays both files together, and `--replay captures/lab-spectrum.csv` plays the table alone. You can open the table in a spreadsheet too. Save your work under another name, because a spreadsheet may change how the time is written, and then WiScope cannot play the file.

## The ESP32 as a receiver

The radio of the ESP32-S3 can do more than read Wi-Fi frames. The chip has a test circuit that copies what the radio hears into memory, before anything is decoded: 80 million samples per second. This is what an SDR (software-defined radio) does. So the board can also say *how strong* the signals are, which the nRF24L01+ cannot.

Click "SDR" at the top of the dashboard. No extra module is needed.

<img src="images/dashboard-sdr-dark.png" alt="The SDR screen: how strong the signal is at each frequency now, on average and at most, with the channels of Wi-Fi and Bluetooth LE above, and the last minute as a waterfall." width="880">

*A real recording. The wide block is a laptop on channel 8, 40 MHz wide, with the empty center of its signal at 2457 MHz. The short marks at 2426 and 2480 MHz are where Bluetooth LE devices announce themselves.*

- **The upper part** shows how strong the signal is at each frequency: now, on average, and at most in the last minute. Above it are the centers of the Wi-Fi channels and the three advertising channels of Bluetooth LE. A Wi-Fi channel is 20 MHz wide or more, so its signal reaches over several numbers.
- **The lower part** is the last minute, with the newest moment on top. The brighter, the stronger.
- **"Amplification"** makes weak signals visible. The number can be 0 to 76, and 20 is a good start. The picture begins again when you change it, because levels with different amplification cannot be compared.
- **"Pause"** stops the picture, so that you can look at it. The board goes on.

What it hears is not saved.

It also works without the dashboard. Open the serial monitor with `pio device monitor`, type `sdr` and press Enter:

```
|2402     |2412     |2422     |2432     |2442     |2452     |2462     |2472   81|
.......................44.....44444468878778778888..............................
48 looks, strongest at 2448 MHz: -12 dB, quiet: -62 dB
```

Each character is one MHz. A dot is silence, and each number is 6 dB more than the one before. Here a laptop was sending on channel 8, and the two 4s at 2425 and 2426 MHz are where Bluetooth LE has one of its three advertising channels.

`wifi`, `hop` or `ble` ends it. `sdr 40` amplifies more, for weak signals, and `sdr 5` less, for strong ones that are close.

One look takes 0.2 ms and hears 40 MHz. A Fourier transform on the board turns it into 256 frequencies. Three looks cover the band from 2402 to 2482 MHz, and the board does that about 24 times per second.

What to know about the numbers:

- **They are not dBm.** 0 dB is the strongest signal that the samples can hold with this amplification. You can compare levels as long as the amplification stays the same.
- **No Wi-Fi and Bluetooth meanwhile.** To compare levels, the amplification must not change. With a fixed one, the radio hears almost no frames. The nRF24L01+ goes on.
- **Small signals at 2440, 2448 and 2480 MHz are always there.** They most likely come from the board itself: 2440 and 2480 are multiples of its 40 MHz clock.
- **A very strong signal also shows up next to itself**, 6 to 20 MHz away and much weaker.
- **More is not always better.** Up to 29, each step adds about 1 dB. In our test with a laptop close by, from 40 on the whole band looked busy, because its signal was too much for the receiver. The dashboard warns you when even the quietest part is loud, but it does not always notice. If the quiet level jumps up, go back to 20.
- **A signal can look cut off at 2432 or 2452 MHz.** The three looks happen one after another, and a short signal is over before the next one.
- **It is a sample.** The radio listens for about 1.5% of the time, so short bursts are easily missed.

In our test, a laptop on channel 8 with 40 MHz was heard from 2438.6 to 2475.3 MHz, with the empty center of its signal at 2457.0 MHz. Both are where they should be.

Espressif does not document this circuit. The [eSpDR project](https://github.com/h0m3us3r/eSpDR) found out how it works. [How we tried it first](../experiments/sdr/README.md).

## Read more

- [Nordic Semiconductor: the product specification of the nRF24L01+](https://cdn.sparkfun.com/assets/home_page_posts/2/6/7/3/nRF24L01P.pdf) (PDF). Chapter 6.4 explains the one bit

---

Next: [Try it yourself →](experiments.md)
