#!/usr/bin/env python3
"""Receive raw 802.11 frames or Bluetooth LE advertisements from a WiScope board and save them
as .pcap. With an nRF24L01+ module on the board, also save how busy the whole band is.

    python tools/wiscope.py                          capture all channels to captures/
    python tools/wiscope.py --channel 6 --wireshark  one channel, and watch it live
    python tools/wiscope.py --listen ble             Bluetooth LE instead of Wi-Fi
    python tools/wiscope.py --spectrum               also how busy each MHz of the band is
    python tools/wiscope.py --port COM5 -o lab.pcap

A .pcap file holds one kind of data, so Bluetooth goes to a file of its own: lab-ble.pcap.
The spectrum is not made of packets, so it goes to a table: lab-spectrum.csv.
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

PROTOCOL_VERSION = 5
HELLO, FRAME, STATS, HANDSHAKE, ADVERT, SPECTRUM, SDR = 1, 2, 3, 4, 5, 6, 7
BAUD = 921600

# How a frame was sent: the flags in lib/wire/wire.h.
HT, WIDE_40_MHZ, SHORT_GUARD, SHORT_PREAMBLE = 1, 2, 4, 8
FRAME_HEADER = struct.Struct("<QbBBB")  # device time us, RSSI, channel, rate, flags
# Frames received, dropped, channel (0 while Wi-Fi is off), advertisements received, dropped.
STATS_BODY = struct.Struct("<IIBII")
# A Bluetooth LE advertisement: device time us, RSSI, kind, address type, address.
ADVERT_HEADER = struct.Struct("<QbBB6s")
# How busy the band is: device time us, times it looked. Then, for each MHz, how often there
# was a signal.
SPECTRUM_HEADER = struct.Struct("<QH")
SPECTRUM_MHZ = range(2400, 2484)
# How strong the signals in the band are, from the ESP32's own radio: device time us, first
# frequency in kHz, distance between two points in Hz, gain, snapshots, and those in which a
# signal was too strong. Then the average for each point, and then the strongest for each point.
SDR_HEADER = struct.Struct("<QIIBHH")

MAX_PACKET = 8192  # longer than any real packet; bounds memory if the input is noise

# USB vendor ids: Espressif native USB, WCH (CH34x) and Silicon Labs (CP210x) bridges.
BOARD_VIDS = {0x303A, 0x1A86, 0x10C4}

LISTEN = ("wifi", "ble", "both")
SDR_GAINS = range(77)  # how much the radio amplifies as a receiver
SDR_GAIN = 20

LINKTYPE_IEEE802_11_RADIOTAP = 127
LINKTYPE_BLUETOOTH_HCI_H4_WITH_PHDR = 201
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


def pcap_header(linktype=LINKTYPE_IEEE802_11_RADIOTAP):
    return struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, SNAPLEN, linktype)


def ble_pcap_header():
    return pcap_header(LINKTYPE_BLUETOOTH_HCI_H4_WITH_PHDR)


def _record(epoch_us, data):
    seconds, micros = divmod(epoch_us, 1_000_000)
    return struct.pack("<IIII", seconds, micros, len(data), len(data)) + data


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
    return _record(epoch_us, radiotap + frame)


# In front of an advertisement: received, an event, "LE Meta", its length, "advertising
# report", one report, kind, address type, address (last byte first), length of the data.
HCI_REPORT = struct.Struct(">I5B2B6sB")


def ble_pcap_record(epoch_us, rssi, kind, address_type, address, data):
    """One advertisement, in the form in which a Bluetooth chip reports it to its computer.
    A capture from the air would also have the channel and a checksum. The board does not know
    them, and this form has no place where we would have to make them up."""
    return _record(epoch_us, HCI_REPORT.pack(1, 0x04, 0x3E, 12 + len(data), 0x02, 1, kind,
                                             address_type, address[::-1], len(data)) +
                   data + struct.pack("b", rssi))


def spectrum_report(payload):
    """(device time in us, times it looked, how often there was a signal for each MHz)"""
    device_us, sweeps = SPECTRUM_HEADER.unpack_from(payload)
    return device_us, sweeps, [n for n, in struct.iter_unpack("<H", payload[SPECTRUM_HEADER.size:])]


def sdr_report(payload):
    """What the board heard as a receiver. The levels are in dB below the largest possible value.
    No looks means that the radio gave no samples."""
    device_us, first_khz, step_hz, gain, looks, clipped = SDR_HEADER.unpack_from(payload)
    levels = [half / -2 for half in payload[SDR_HEADER.size:]]
    points = len(levels) // 2
    return {"device_us": device_us, "first_mhz": first_khz / 1000, "step_mhz": step_hz / 1e6,
            "gain": gain, "looks": looks, "clipped": clipped,
            "average": levels[:points], "strongest": levels[points:]}


def spectrum_header():
    """The first line of the .csv file."""
    return f"time (UTC),sweeps,{','.join(map(str, SPECTRUM_MHZ))}\n".encode()


def spectrum_row(epoch_us, sweeps, busy):
    """One line: when, how often the module looked, and how often there was a signal."""
    when = datetime.datetime.fromtimestamp(epoch_us / 1e6, datetime.timezone.utc)
    clock = f"{when:%Y-%m-%d %H:%M:%S}.{when.microsecond // 1000:03}"
    return f"{clock},{sweeps},{','.join(map(str, busy))}\n".encode()


class Viewer:
    """Passes the capture on to Wireshark from a thread of its own. Wireshark needs several
    seconds to start, and the board does not wait."""

    def __init__(self, pipe, header, waiting=50_000):
        self.open = True
        self._pipe = pipe
        self._records = queue.Queue(waiting)
        self.write(header)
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


class Output:
    """Where one kind of data goes: to a file, to Wireshark, to both or to neither.

    Both are opened when the first record arrives. So listening to Bluetooth alone neither
    replaces an older Wi-Fi file nor opens an empty window."""

    def __init__(self, header, open_file=None, open_pipe=None):
        self._header = header
        self._open_file = open_file
        self._open_pipe = open_pipe
        self.file = None
        self.viewer = None
        self._opening = threading.Lock()

    def show(self, open_pipe):
        """Opens a window that gets everything from now on. False: there is one already."""
        with self._opening:
            if self.viewer and self.viewer.open:
                return False
            self.viewer = Viewer(open_pipe(), self._header)
            return True

    def write(self, record):
        if self._open_file:
            if self.file is None:
                self.file = self._open_file()
                self.file.write(self._header)
            self.file.write(record)
        if self._open_pipe and self.viewer is None:
            self.show(self._open_pipe)
        if self.viewer:
            self.viewer.write(record)

    def close(self):
        if self.file:
            self.file.close()


def ble_path(path):
    """lab.pcap: lab-ble.pcap"""
    root, extension = os.path.splitext(path)
    return f"{root}-ble{extension}"


def spectrum_path(path):
    """lab.pcap, or lab-ble.pcap: lab-spectrum.csv"""
    root = os.path.splitext(path)[0]
    return (root[:-len("-ble")] if root.endswith("-ble") else root) + "-spectrum.csv"


def outputs(path=None, wireshark=None):
    """The outputs for Wi-Fi, Bluetooth and the spectrum. `wireshark` is the program, or None."""
    if path:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        if os.path.isdir(path):
            raise SystemExit(f"{path} is a folder. Add a file name.")
    open_pipe = (lambda: open_wireshark(wireshark)) if wireshark else None
    return (Output(pcap_header(), (lambda: open(path, "wb")) if path else None, open_pipe),
            Output(ble_pcap_header(), (lambda: open(ble_path(path), "wb")) if path else None,
                   open_pipe),
            Output(spectrum_header(), (lambda: open(spectrum_path(path), "wb")) if path else None))


class Capture:
    """Applies messages from the board, and passes on what is in them."""

    def __init__(self, wifi=None, ble=None, spectrum=None, now_us=lambda: time.time_ns() // 1000):
        self.wifi = wifi or Output(pcap_header())
        self.ble = ble or Output(ble_pcap_header())
        self.spectrum = spectrum or Output(spectrum_header())
        self.frames = 0
        self.lost = 0           # packets missing on the USB link
        self.adverts = 0        # Bluetooth LE advertisements
        self.measurements = 0   # of the spectrum
        self.module_answers = None  # the one that measures it. None: not asked yet
        self.board_dropped = 0  # frames and advertisements, lost on the board because a queue was full
        self.handshakes = 0
        self.channel = None
        self.connected = False
        self._now_us = now_us
        self._clock_offset = 0
        self._next_sequence = None
        self._first_dropped = None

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
            self.wifi.write(pcap_record(device_us + self._clock_offset, device_us, rssi, channel,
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
            device_us, *sender = ADVERT_HEADER.unpack_from(payload)
            self.ble.write(ble_pcap_record(device_us + self._clock_offset, *sender,
                                           payload[ADVERT_HEADER.size:]))
            self.adverts += 1
        elif kind == SPECTRUM:
            device_us, sweeps, busy = spectrum_report(payload)
            self.module_answers = sweeps > 0
            if sweeps:
                self.spectrum.write(spectrum_row(device_us + self._clock_offset, sweeps, busy))
                self.measurements += 1
        elif kind == HANDSHAKE:
            self.handshakes += 1
            network, client = payload[:6].hex(":"), payload[6:12].hex(":")
            print(f"\n4-way handshake captured: network {network}, client {client}")

    def close(self, path=None):
        """Closes the files, and says what is in them."""
        self.wifi.close()
        self.ble.close()
        self.spectrum.close()
        saved = [f"{count:,} {what} to {name}" for count, what, name, output in (
            (self.frames, "frames", path, self.wifi),
            (self.adverts, "advertisements", path and ble_path(path), self.ble),
            (self.measurements, "measurements", path and spectrum_path(path), self.spectrum))
            if output.file]
        return f"Saved {', '.join(saved) or 'nothing'}."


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


def open_wireshark(program, path=None):
    """Opens a new window of it: with this file, or live. Then it returns the pipe into it.
    Its own messages would fill this terminal."""
    what = ["-r", os.path.abspath(path)] if path else ["-k", "-i", "-"]
    wireshark = subprocess.Popen([program, *what], bufsize=0,
                                 stdin=subprocess.DEVNULL if path else subprocess.PIPE,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return wireshark.stdin


def radio_command(channel, listen):
    """Choosing a channel also switches to Wi-Fi alone, so anything else comes after it."""
    return (f"channel {channel}\n" if channel else "hop\n") + (
        "" if listen == "wifi" else f"{listen}\n")


def sdr_command(gain):
    """The board's own radio as a receiver for the whole band. No Wi-Fi and Bluetooth then."""
    return f"sdr {gain}\n"


def spectrum_command(on):
    return f"spectrum {'on' if on else 'off'}\n"


def run(port, capture, decoder, channel, listen, spectrum):
    """Read from the board until Ctrl+C."""
    start = radio_command(channel, listen) + spectrum_command(spectrum) + "stream\n"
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
            heard = [f"{capture.frames} frames | ch {capture.channel or '-'}"] * (listen != "ble")
            heard += [f"{capture.adverts} advertisements"] * (listen != "wifi")
            heard += ["the nRF24L01+ does not answer" if capture.module_answers is False
                      else f"{capture.measurements} measurements"] * spectrum
            print(f"\r{' | '.join(heard)} | lost: "
                  f"{capture.board_dropped} on the board, {capture.lost} on USB   ",
                  end="", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Save raw 802.11 frames or Bluetooth LE "
                                                 "advertisements from a WiScope board as .pcap. "
                                                 "Use it on your own networks and devices.")
    parser.add_argument("--port", help="serial port, such as COM5 (default: find the board)")
    parser.add_argument("-o", "--output", help="file to write (default: captures/<date>.pcap). "
                        "Bluetooth goes to the same name with -ble at the end, and the spectrum to "
                        "-spectrum.csv")
    parser.add_argument("--channel", type=int, choices=range(1, 14), metavar="1-13",
                        help="stay on one channel (default: go through all of them)")
    parser.add_argument("--listen", choices=LISTEN, default="wifi",
                        help="what to listen to (default: wifi). With both, each has the radio "
                             "for half of the time")
    parser.add_argument("--spectrum", action="store_true", help="also save how busy the band is, "
                        "with an nRF24L01+ module on the board")
    parser.add_argument("--wireshark", action="store_true", help="also show it live, with a "
                        "window each for Wi-Fi and Bluetooth")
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
    decoder = Decoder()
    capture = Capture(*outputs(path, viewer))
    with port:
        print(f"Capturing from {port.port} to {ble_path(path) if args.listen == 'ble' else path}. "
              "Ctrl+C stops.")
        try:
            run(port, capture, decoder, args.channel, args.listen, args.spectrum)
        except KeyboardInterrupt:
            port.write(b"spectrum off\ntext\n")
        except serial.SerialException as error:
            print(f"\nLost the board: {error}", file=sys.stderr)
        finally:
            print(f"\n{capture.close(path)} Complete handshakes: {capture.handshakes}. "
                  f"Lost: {capture.board_dropped} on the board, {capture.lost} on USB. "
                  f"Damaged packets: {decoder.damaged}.")


if __name__ == "__main__":
    main()
