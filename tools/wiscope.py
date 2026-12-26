#!/usr/bin/env python3
"""Receive raw 802.11 frames from a WiScope board and save them as .pcap.

    python tools/wiscope.py                          capture all channels to captures/
    python tools/wiscope.py --channel 6 --wireshark  one channel, and watch it live
    python tools/wiscope.py --port COM5 -o lab.pcap

Needs pyserial (pip install pyserial). Ctrl+C stops the capture.
"""
import argparse
import datetime
import os
import queue
import shutil
import struct
import subprocess
import sys
import threading
import time
import zlib

PROTOCOL_VERSION = 3
HELLO, FRAME, STATS, HANDSHAKE, ADVERT = 1, 2, 3, 4, 5
BAUD = 921600

# How a frame was sent: the flags in lib/wire/wire.h.
HT, WIDE_40_MHZ, SHORT_GUARD, SHORT_PREAMBLE = 1, 2, 4, 8
FRAME_HEADER = struct.Struct("<QbBBB")  # device time us, RSSI, channel, rate, flags
# Frames received, dropped, channel (0 while Wi-Fi is off), advertisements received, dropped.
STATS_BODY = struct.Struct("<IIBII")
# A Bluetooth LE advertisement: device time us, RSSI, kind, address type, address.
ADVERT_HEADER = struct.Struct("<QbBB6s")

MAX_PACKET = 8192  # longer than any real packet; bounds memory if the input is noise

# USB vendor ids: Espressif native USB, WCH (CH34x) and Silicon Labs (CP210x) bridges.
BOARD_VIDS = {0x303A, 0x1A86, 0x10C4}

LINKTYPE_IEEE802_11_RADIOTAP = 127
SNAPLEN = 65535


def cobs_decode(data):
    """Undo COBS. Returns None if the data is damaged."""
    out = bytearray()
    pos = 0
    while pos < len(data):
        code = data[pos]
        end = pos + code
        if code == 0 or end > len(data):
            return None
        out += data[pos + 1:end]
        pos = end
        if code != 0xFF and pos < len(data):
            out.append(0)
    return bytes(out)


class Decoder:
    """Turns the serial byte stream into (type, sequence, payload) messages."""

    def __init__(self):
        self._buffer = bytearray()
        self.damaged = 0

    def feed(self, data):
        self._buffer += data
        *packets, rest = self._buffer.split(b"\0")
        self._buffer = rest if len(rest) <= MAX_PACKET else bytearray()
        for packet in packets:
            if not packet:
                continue
            message = cobs_decode(packet)
            if message is None or len(message) < 9:
                self.damaged += 1
                continue
            body, crc = message[:-4], struct.unpack("<I", message[-4:])[0]
            if zlib.crc32(body) != crc:
                self.damaged += 1
                continue
            kind, sequence = struct.unpack_from("<BI", body)
            yield kind, sequence, body[5:]


def pcap_header():
    return struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, SNAPLEN, LINKTYPE_IEEE802_11_RADIOTAP)


def pcap_record(epoch_us, device_us, rssi, channel, frame, rate=0, flags=0):
    """One pcap record. The radiotap header carries what the radio knew about the frame."""
    frequency = 2484 if channel == 14 else 2407 + 5 * channel
    present = 1 << 0 | 1 << 1 | 1 << 3 | 1 << 5  # TSFT, flags, channel, signal in dBm
    mcs = b""
    legacy_rate = 0
    if flags & HT:
        present |= 1 << 19
        mcs = bytes([0x07,  # the bandwidth, the MCS number and the guard interval are known
                     (1 if flags & WIDE_40_MHZ else 0) | (4 if flags & SHORT_GUARD else 0), rate])
    elif rate:
        present |= 1 << 2
        legacy_rate = rate
    radiotap = struct.pack("<BBHIQBBHHb", 0, 0, 23 + len(mcs), present, device_us,
                           2 if flags & SHORT_PREAMBLE else 0, legacy_rate,
                           frequency, 0x0080, rssi) + mcs  # 0x0080 = 2.4 GHz
    data = radiotap + frame
    seconds, micros = divmod(epoch_us, 1_000_000)
    return struct.pack("<IIII", seconds, micros, len(data), len(data)) + data


class Viewer:
    """Passes the capture on to Wireshark from a thread of its own. Wireshark needs several
    seconds to start, and the board does not wait."""

    def __init__(self, pipe, waiting=50_000):
        self.open = True
        self._pipe = pipe
        self._records = queue.Queue(waiting)
        self.write(pcap_header())
        threading.Thread(target=self._run, daemon=True).start()

    def write(self, record):
        if self.open:
            try:
                self._records.put_nowait(record)
            except queue.Full:
                self._give_up()

    def _run(self):
        while self.open:
            try:
                self._pipe.write(self._records.get())
            except OSError:
                self._give_up()

    def _give_up(self):
        self.open = False
        print("\nWireshark was closed or stopped reading. Everything else goes on.", flush=True)


class Capture:
    """Applies messages from the board. Writes the frames to the file and to the viewer, if
    there are any."""

    def __init__(self, file=None, now_us=lambda: time.time_ns() // 1000):
        self._file = file
        self.viewer = None
        self.frames = 0
        self.lost = 0           # packets missing on the USB link
        self.adverts = 0        # Bluetooth LE advertisements
        self.board_dropped = 0  # of both, lost on the board because a queue was full
        self.handshakes = 0
        self.channel = None
        self.connected = False
        self._now_us = now_us
        self._clock_offset = 0
        self._next_sequence = None
        self._first_dropped = None
        self._write(pcap_header())

    def handle(self, kind, sequence, payload):
        if kind == HELLO:
            version, device_us = struct.unpack_from("<BQ", payload)
            if version != PROTOCOL_VERSION:
                raise SystemExit(f"The board uses protocol {version}, this program uses "
                                 f"{PROTOCOL_VERSION}. Flash the matching firmware.")
            # The board timestamps each frame as it arrives, in time since boot. This turns
            # that into the date and time without adding the USB delay of each frame.
            self._clock_offset = self._now_us() - device_us
            self.connected = True
            self._next_sequence = sequence + 1
            self._first_dropped = None
            return
        if not self.connected:
            return
        self.lost += (sequence - self._next_sequence) & 0xFFFFFFFF
        self._next_sequence = (sequence + 1) & 0xFFFFFFFF
        if kind == FRAME:
            device_us, rssi, channel, rate, flags = FRAME_HEADER.unpack_from(payload)
            self._write(pcap_record(device_us + self._clock_offset, device_us, rssi, channel,
                                    payload[FRAME_HEADER.size:], rate, flags))
            self.frames += 1
        elif kind == STATS:
            _, frames_dropped, channel, _, adverts_dropped = STATS_BODY.unpack_from(payload)
            self.channel = channel or None
            dropped = frames_dropped + adverts_dropped
            if self._first_dropped is None:
                self._first_dropped = dropped
            self.board_dropped = dropped - self._first_dropped
        elif kind == ADVERT:
            self.adverts += 1
        elif kind == HANDSHAKE:
            self.handshakes += 1
            network, client = payload[:6].hex(":"), payload[6:12].hex(":")
            print(f"\n4-way handshake captured: network {network}, client {client}")

    def _write(self, record):
        if self._file:
            self._file.write(record)
        if self.viewer:
            self.viewer.write(record)


def find_port():
    from serial.tools import list_ports
    ports = list(list_ports.comports())
    boards = [p for p in ports if p.vid in BOARD_VIDS]
    if len(boards) == 1:
        return boards[0].device
    listing = "\n".join(f"  {p.device}: {p.description}" for p in ports) or "  (none)"
    problem = "No ESP32 board found." if not boards else "More than one possible board."
    raise SystemExit(f"{problem} Choose one with --port. Serial ports:\n{listing}")


def find_wireshark():
    found = shutil.which("wireshark")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles", ""), "/Applications/Wireshark.app/Contents/MacOS"):
        for name in ("Wireshark/Wireshark.exe", "Wireshark"):
            path = os.path.join(base, name)
            if base and os.path.isfile(path):
                return path
    raise SystemExit("Wireshark was not found. Install it, or leave out --wireshark.")


def open_wireshark(program):
    # Its own messages would fill this terminal.
    wireshark = subprocess.Popen([program, "-k", "-i", "-"], stdin=subprocess.PIPE, bufsize=0,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return Viewer(wireshark.stdin)


def run(port, capture, decoder, channel):
    """Read from the board until Ctrl+C."""
    start = f"channel {channel}\nstream\n" if channel else "hop\nstream\n"
    started = last_heard = last_status = time.monotonic()
    last_asked = 0.0
    while True:
        now = time.monotonic()
        # The board reports several times a second, so silence means that it was reset.
        if (not capture.connected or now - last_heard > 3) and now - last_asked > 1:
            port.write(start.encode())
            last_asked = now
        if not capture.connected and now - started > 10:
            raise SystemExit("\nThe board did not answer. Is the WiScope firmware on it, and is "
                             "every other serial monitor closed?")
        for message in decoder.feed(port.read(max(1, port.in_waiting))):
            capture.handle(*message)
            last_heard = time.monotonic()
        if now - last_status >= 1:
            last_status = now
            print(f"\r{capture.frames} frames | ch {capture.channel or '-'} | lost: "
                  f"{capture.board_dropped} on the board, {capture.lost} on USB   ",
                  end="", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Save raw 802.11 frames from a WiScope board "
                                                 "as .pcap. Use it on your own networks.")
    parser.add_argument("--port", help="serial port, such as COM5 (default: find the board)")
    parser.add_argument("-o", "--output", help="file to write (default: captures/<date>.pcap)")
    parser.add_argument("--channel", type=int, choices=range(1, 14), metavar="1-13",
                        help="stay on one channel (default: go through all of them)")
    parser.add_argument("--wireshark", action="store_true", help="also show frames live")
    args = parser.parse_args()

    try:
        import serial
    except ImportError:
        raise SystemExit("pyserial is missing. Install it with: pip install pyserial")

    viewer = find_wireshark() if args.wireshark else None
    port = serial.Serial(baudrate=BAUD, timeout=0.1, write_timeout=2)
    port.port = args.port or find_port()
    port.dtr = port.rts = False  # on many boards these lines reset the chip
    try:
        port.open()
    except serial.SerialException as error:
        raise SystemExit(f"Could not open {port.port}: {error}")

    path = args.output or datetime.datetime.now().strftime("captures/wiscope-%Y%m%d-%H%M%S.pcap")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    decoder = Decoder()
    with port, open(path, "wb") as file:
        capture = Capture(file)
        if viewer:
            capture.viewer = open_wireshark(viewer)
        print(f"Capturing from {port.port} to {path}. Ctrl+C stops.")
        try:
            run(port, capture, decoder, args.channel)
        except KeyboardInterrupt:
            port.write(b"text\n")
        except serial.SerialException as error:
            print(f"\nLost the board: {error}", file=sys.stderr)
    print(f"\nSaved {capture.frames} frames and {capture.handshakes} complete handshakes to "
          f"{path}. Lost: {capture.board_dropped} on the board, {capture.lost} on USB. "
          f"Damaged packets: {decoder.damaged}.")


if __name__ == "__main__":
    main()
