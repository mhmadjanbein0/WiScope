# An experiment: the ESP32-S3 as a radio receiver

WiScope shows Wi-Fi frames after the chip has decoded them. This experiment asks for what comes before: the raw samples from the radio, as an SDR (software-defined radio) gives them.

It is a program of its own and only receives. What we learned here is now in WiScope, as the [SDR screen](../../docs/spectrum.md#the-esp32-as-a-receiver) of the dashboard. There the board does the maths itself, so it is faster.

![The band from 2412 to 2472 MHz, recorded with this experiment](band.png)

The wide bright part is a laptop that sends to its router, on channel 8 with 40 MHz. The gap in its middle, at 2457 MHz, belongs to Wi-Fi: it leaves the center empty. The short dash at 2426 MHz is where Bluetooth LE has one of its three advertising channels.

## Try it

This replaces WiScope on the board. Stop the dashboard first and use the connector labeled "USB".

```
pio run -d experiments/sdr -t upload
pip install numpy pillow
python experiments/sdr/sdr.py band.png
```

Put WiScope back:

```
pio run -t upload
```

## How it works

The chip has a test circuit that copies what the radio hears into memory. Each sample is two numbers of 10 bits, I and Q. Together they say how strong the signal is and where in its wave it is, and from many of them a Fourier transform gives the strength at each frequency.

Espressif does not document this circuit. The registers come from [eSpDR](https://github.com/h0m3us3r/eSpDR) (Zero-Clause BSD). It can stop working with a new version of the Wi-Fi library.

One snapshot is 16384 samples. At 80 million samples per second that is 0.2 milliseconds.

## Measured

On one ESP32-S3 N16R8, on 27 December 2026.

| Question | Result |
| --- | --- |
| Speed | 80.0 and 16.0 million samples per second, no sample missing |
| Is the frequency right? | The laptop's signal is at 2438.7 to 2475.3 MHz. Expected for its channel: about 2439 to 2475 |
| How wide is one look? | About 24 MHz, or 40 MHz when Wi-Fi is set to a 40 MHz channel |
| The band from 2412 to 2472 MHz | 3 steps, about 3 times per second. Sending the samples over USB takes most of the time |
| Memory | 64 KB of internal memory, at a fixed place. WiScope has about 170 KB free |
| Wi-Fi with automatic amplification | With 800 snapshots per second, 2% fewer beacons, ±8%: no loss that we can see |
| Wi-Fi with fixed amplification | Almost nothing: from hundreds of frames per second to 24 |

The last two lines decide how it can be used. To compare the strength of two snapshots, the amplification must be fixed, and then Wi-Fi hears almost nothing. A real SDR screen therefore has to pause Wi-Fi.

## Not known yet

- The strengths are relative. They are not dBm.
- A strong signal also shows up weakly next to itself, such as the blue area below 2438 MHz in the picture.
- One in about 300 snapshots still lost bytes on its way to the computer in one run. The program notices and asks again.
