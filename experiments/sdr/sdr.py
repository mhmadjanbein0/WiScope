"""Talks to the SDR experiment on the board. Run it to record and draw the band:

    python experiments/sdr/sdr.py band.png

Needs numpy and Pillow besides pyserial.
"""

import json
import struct
import sys
import time

import numpy as np
import serial
from serial.tools import list_ports

# Wi-Fi channels to tune to, always with the second channel above, and the middle of each pair.
STEPS = ((1, 2422), (5, 2442), (9, 2462))
FIRST_MHZ, LAST_MHZ = 2412, 2472
HEAT = ((0, 10, 15, 22), (0.12, 13, 35, 71), (0.35, 20, 86, 168), (0.6, 23, 165, 207), (0.82, 143, 227, 192), (1, 255, 246, 196))


def find_port():
    for port in list_ports.comports():
        if port.vid == 0x303A:
            return port.device
    raise SystemExit("No board found on the USB connector.")


class Radio:
    def __init__(self, port=None):
        self.serial = serial.Serial(port or find_port(), 921600, timeout=3)
        self.cut_short = 0  # snapshots that lost bytes on the way and were asked for again
        time.sleep(0.3)
        self.serial.reset_input_buffer()

    def ask(self, command, start, timeout=3):
        """Send a command and return the first line that begins with `start`."""
        self.serial.timeout = timeout
        self.serial.write(command.encode() + b"\n")
        for _ in range(20):
            line = self.serial.readline().decode("latin-1").strip()
            if line.startswith(start):
                return line[len(start):].strip()
        raise RuntimeError(f"No answer to {command!r}")

    def info(self):
        return json.loads(self.ask("info", "INFO"))

    def load(self, per_second, ms):
        return json.loads(self.ask(f"load {per_second} {ms}", "LOAD", ms / 1000 + 5))

    def snapshot(self, rate=80):
        """Returns (samples oldest first, words never written, bits 20 to 31 of each word)."""
        for _ in range(3):
            answer = self._snapshot(rate)
            if answer:
                return answer
            self.cut_short += 1
            self.serial.reset_input_buffer()
        raise RuntimeError("Three snapshots in a row lost bytes")

    def _snapshot(self, rate):
        self.serial.timeout = 0.5
        self.serial.write(f"snap {rate}\n".encode())
        if not self.serial.read_until(b"SNAP").endswith(b"SNAP"):
            return None
        header = self.serial.read(16)
        if len(header) != 16:
            return None
        first, missing, _cycles, count = struct.unpack("<4I", header)
        data = self.serial.read(count * 4)
        if len(data) != count * 4:
            return None
        # The block is a ring. The last few samples land after the position was read, so leave out 32.
        words = np.roll(np.frombuffer(data, "<u4"), -first)[32:]
        i = ((words & 1023) ^ 512).astype(np.int32) - 512
        q = (((words >> 10) & 1023) ^ 512).astype(np.int32) - 512
        # The circuit gives (its own frequency - signal). Conjugate: higher frequencies to the right.
        return i - 1j * q, missing, words >> 20


def spectrum(samples, size=512):
    """Average power per bin, lowest frequency first, as a part of the largest possible value."""
    window = np.hanning(size)
    blocks = samples[: len(samples) // size * size].reshape(-1, size) - samples.mean()
    power = np.abs(np.fft.fft(blocks * window)) ** 2 / (window.sum() * 512) ** 2
    return np.fft.fftshift(power.mean(axis=0))


def sweep(radio, size=512):
    """The band once: the middle 20 MHz of each step, in dB."""
    half = size // 8  # 10 of 80 MHz
    parts = []
    for channel, _ in STEPS:
        radio.ask(f"chan {channel} 1", "OK")
        power = spectrum(radio.snapshot(80)[0], size)
        middle = size // 2  # the receiver itself makes a small peak there
        power[middle - 1 : middle + 2] = (power[middle - 2] + power[middle + 2]) / 2
        parts.append(power[middle - half : middle + half])
    return 10 * np.log10(np.concatenate(parts) + 1e-12)


def draw(rows, seconds, path):
    from PIL import Image, ImageDraw, ImageFont

    width, left, top = 1152, 70, 230
    height = max(300, len(rows) * 3)
    low, high = np.percentile(rows, 5) - 1, np.percentile(rows, 99.7)
    level = np.clip((rows - low) / (high - low), 0, 1)
    colors = np.stack([np.interp(level, [h[0] for h in HEAT], [h[k] for h in HEAT]) for k in (1, 2, 3)], -1)
    image = Image.new("RGB", (left + width + 20, top + height + 50), (14, 19, 26))
    image.paste(Image.fromarray(colors.astype(np.uint8)).resize((width, height), Image.NEAREST), (left, top))
    pen, font = ImageDraw.Draw(image), ImageFont.load_default(15)
    grid, ink = (38, 47, 58), (170, 181, 193)
    bottom, floor, ceiling = top - 15, np.floor(low / 10) * 10, np.ceil(rows.max() / 10) * 10

    def y(db):
        return bottom - (db - floor) / (ceiling - floor) * 165

    pen.text((left, 12), f"{FIRST_MHZ} to {LAST_MHZ} MHz, {len(rows)} sweeps in {seconds:.0f} s", font=font, fill=(230, 237, 243))
    pen.text((left + width, 12), "orange: strongest   blue: average", font=font, fill=ink, anchor="ra")
    for db in np.arange(floor, ceiling + 1, 20):
        pen.line((left, y(db), left + width, y(db)), fill=grid)
        pen.text((left - 8, y(db)), f"{db:.0f} dB", font=font, fill=ink, anchor="rm")
    for mhz in range(FIRST_MHZ + 8, LAST_MHZ, 10):
        x = left + (mhz - FIRST_MHZ) * width / (LAST_MHZ - FIRST_MHZ)
        pen.line((x, bottom - 165, x, bottom), fill=grid)
        pen.text((x, top + height + 6), str(mhz), font=font, fill=ink, anchor="ma")
    xs = left + (np.arange(rows.shape[1]) + 0.5) * width / rows.shape[1]
    average = 10 * np.log10((10 ** (rows / 10)).mean(axis=0))
    for line, color in ((rows.max(axis=0), (240, 160, 75)), (average, (90, 200, 235))):
        pen.line(list(zip(xs, y(line))), fill=color, width=2)
    pen.text((left + width / 2, top + height + 26), "MHz", font=font, fill=ink, anchor="ma")
    pen.text((left - 8, top), "0 s", font=font, fill=ink, anchor="ra")
    pen.text((left - 8, top + height), f"{seconds:.0f} s", font=font, fill=ink, anchor="rd")
    image.save(path)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "band.png"
    radio = Radio()
    # With automatic amplification two snapshots cannot be compared. Wi-Fi hears little meanwhile.
    radio.ask("gain 20", "OK")
    print("Recording for 30 seconds ...")
    rows, start = [], time.time()
    while time.time() - start < 30:
        rows.append(sweep(radio))
    seconds = time.time() - start
    radio.ask("gain -1", "OK")
    draw(np.array(rows), seconds, path)
    print(f"{len(rows)} sweeps, {radio.cut_short} snapshots asked for again. Picture: {path}")


if __name__ == "__main__":
    main()
