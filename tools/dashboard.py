#!/usr/bin/env python3
"""Live dashboard for a WiScope board, in the browser of this computer.

    python tools/dashboard.py                       all channels
    python tools/dashboard.py --channel 6           stay on one channel
    python tools/dashboard.py --listen ble          start with Bluetooth LE instead of Wi-Fi
    python tools/dashboard.py --listen sdr          start with the radio as a receiver (SDR)
    python tools/dashboard.py --spectrum            also measure how busy the whole band is, with
                                                    an nRF24L01+ module on the board
    python tools/dashboard.py -o captures/lab.pcap  also save everything for Wireshark. Bluetooth
                                                    goes to captures/lab-ble.pcap, and the
                                                    spectrum to captures/lab-spectrum.csv
    python tools/dashboard.py --wireshark           also show every frame live in Wireshark
    python tools/dashboard.py --replay lab.pcap     play a saved capture, no board needed. If
                                                    lab-spectrum.csv is next to it, both play

Needs pyserial (pip install pyserial). Ctrl+C stops it. Only this computer can open the page.
The page reads GET /api/state?seconds=60, which any other program may use too. With &hide=1
it has no names and addresses. What the receiver hears is at GET /api/sdr.
"""
import argparse
import datetime
import json
import math
import os
import struct
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import report
import security
import wiscope
from airmodel import CHANNELS, Model
from blemodel import BleModel
from makers import BluetoothNames, Makers
from receiver import ReceiverModel
from spectrum import SpectrumModel

HERE = os.path.dirname(os.path.abspath(__file__))
PAGES = {
    "/": ("dashboard/index.html", "text/html; charset=utf-8"),
    "/style.css": ("dashboard/style.css", "text/css; charset=utf-8"),
    "/charts.js": ("dashboard/charts.js", "text/javascript; charset=utf-8"),
    "/sdr.js": ("dashboard/sdr.js", "text/javascript; charset=utf-8"),
    "/app.js": ("dashboard/app.js", "text/javascript; charset=utf-8"),
    "/report": ("dashboard/report.html", "text/html; charset=utf-8"),
    "/report.css": ("dashboard/report.css", "text/css; charset=utf-8"),
    "/report.js": ("dashboard/report.js", "text/javascript; charset=utf-8"),
    "/icon.svg": ("../assets/icon.svg", "image/svg+xml"),
}
RANGES = (60, 300, 900)  # seconds
LISTEN = (*wiscope.LISTEN, "sdr")


class Board:
    """Reads the board in a thread. Finds it again after a reset or a pulled cable."""

    can_tune = True

    def __init__(self, model, capture, open_port, channel=None, bluetooth=None, listen="wifi",
                 measuring=False):
        self.model = model
        self.spectrum = SpectrumModel()
        self.measuring = measuring  # the spectrum, if there is a module for it
        self.receiver = ReceiverModel()
        self.gain = wiscope.SDR_GAIN
        self.bluetooth = bluetooth or BleModel()
        self.listen_to(listen)
        self.capture = capture
        self.locked = channel  # None: go through all channels
        self.state, self.message = "waiting", "Looking for the board"
        self._open_port = open_port
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join(3)

    def tune(self, channel):
        self.locked = channel

    def listen_to(self, listen):
        if listen in ("ble", "both"):
            self.bluetooth.prepare()
        self.listen = listen

    def measure(self, on):
        self.measuring = on

    def _radio(self):
        """The command that makes the radio do what is wanted."""
        if self.listen == "sdr":
            return wiscope.sdr_command(self.gain)
        return wiscope.radio_command(self.locked, self.listen)

    def show_wireshark(self, program):
        """Opens a live window for each kind of data the radio listens to now. False: they are
        all open already."""
        outputs = {"wifi": [self.capture.wifi], "ble": [self.capture.ble],
                   "both": [self.capture.wifi, self.capture.ble]}[self.listen]
        return any([output.show(lambda: wiscope.open_wireshark(program)) for output in outputs])

    def _run(self):
        while not self._stop.is_set():
            try:
                with self._open_port() as port:
                    self._read(port)
            except (OSError, SystemExit) as error:  # pyserial's errors are OSErrors
                self.state, self.message = "waiting", str(error).strip()
            self._stop.wait(1)

    def _read(self, port):
        decoder = wiscope.Decoder()
        self.capture.connected = False
        self.message = "Waiting for the board to answer"
        last_heard = last_stats = time.monotonic()
        last_asked, sent, sent_measuring = float("-inf"), None, None
        while not self._stop.is_set():
            now = time.monotonic()
            silent = now - last_heard > 3  # the board reports several times a second
            if silent:
                self.state, self.message = "waiting", (
                    "The board does not answer. Is the WiScope firmware on it?")
            wanted, measuring = self._radio(), self.measuring
            measure = wiscope.spectrum_command(measuring)
            if (silent or not self.capture.connected) and now - last_asked > 1:
                port.write((wanted + measure + "stream\n").encode())
                last_asked, sent, sent_measuring = now, wanted, measuring
            elif wanted != sent:
                port.write(wanted.encode())
                sent = wanted
            elif measuring != sent_measuring:
                port.write(measure.encode())
                sent_measuring = measuring
            for kind, sequence, payload in decoder.feed(port.read(max(1, port.in_waiting))):
                self.capture.handle(kind, sequence, payload)
                if not self.capture.connected:
                    continue
                last_heard = time.monotonic()
                self.state, self.message = "live", ""
                if kind == wiscope.FRAME:
                    header = wiscope.FRAME_HEADER
                    device_us, rssi, channel, rate, flags = header.unpack_from(payload)
                    self.model.frame(time.time(), rssi, channel, payload[header.size:],
                                     device_us, rate, flags)
                elif kind == wiscope.ADVERT:
                    header = wiscope.ADVERT_HEADER
                    _, rssi, advert_kind, address_kind, address = header.unpack_from(payload)
                    self.bluetooth.advert(time.time(), rssi, advert_kind, address_kind, address,
                                          payload[header.size:])
                elif kind == wiscope.SPECTRUM:
                    self.spectrum.report(time.time(), *wiscope.spectrum_report(payload)[1:])
                elif kind == wiscope.SDR:
                    self.receiver.report(time.time(), wiscope.sdr_report(payload))
                elif kind == wiscope.STATS:  # sent when the radio leaves a channel
                    if self.capture.channel:
                        # With "both", Bluetooth has the radio for half of the time.
                        share = 0.5 if self.listen == "both" else 1
                        self.model.listened(time.time(), self.capture.channel,
                                            share * min(last_heard - last_stats, 1))
                    last_stats = last_heard
        port.write(b"spectrum off\ntext\n" if sent_measuring else b"text\n")


def _read_radiotap(record):
    """(header length, device time in us, rssi, channel, rate, flags), as pcap_record wrote it."""
    size, present, device_us, radiotap_flags, rate, frequency, rssi = struct.unpack_from(
        "<2xHIQBBH2xb", record)
    channel = 14 if frequency == 2484 else (frequency - 2407) // 5
    flags = 0
    if present & 1 << 19:
        bits, rate = record[24], record[25]
        flags = (wiscope.HT | (wiscope.WIDE_40_MHZ if bits & 3 else 0) |
                 (wiscope.SHORT_GUARD if bits & 4 else 0))
    elif radiotap_flags & 2:
        flags = wiscope.SHORT_PREAMBLE
    return size, device_us, rssi, channel, rate, flags


def _records(path, header):
    """Yields (time in s, data) from a file that begins with this header."""
    with open(path, "rb") as file:
        if file.read(24) != header:
            raise SystemExit(f"{path} was not written by WiScope.")
        while len(start := file.read(16)) == 16:
            seconds, micros, saved, _ = struct.unpack("<IIII", start)
            record = file.read(saved)
            if len(record) < saved:
                return  # the capture was cut off here
            yield seconds + micros / 1e6, record


def read_pcap(path):
    """Yields (time in s, rssi, channel, frame, device time in us, rate, flags) from a file
    written by WiScope. Files from older versions have rate and flags 0."""
    for when, record in _records(path, wiscope.pcap_header()):
        if len(record) < 26:
            return
        size, device_us, rssi, channel, rate, flags = _read_radiotap(record)
        yield when, rssi, channel, record[size:], device_us, rate, flags


def read_ble_pcap(path):
    """Yields (time in s, rssi, kind, address type, address, data) from a Bluetooth file.
    Other programs use the same format for more than advertisements. That is left out."""
    report = wiscope.HCI_REPORT
    for when, record in _records(path, wiscope.ble_pcap_header()):
        if len(record) < report.size + 1:
            continue
        *start, kind, address_type, address, length = report.unpack_from(record)
        if (start == [1, 0x04, 0x3E, 12 + length, 0x02, 1] and
                len(record) == report.size + length + 1):
            yield (when, struct.unpack("b", record[-1:])[0], kind, address_type, address[::-1],
                   record[report.size:-1])


def read_spectrum(path):
    """Yields (time in s, sweeps, busy) from a spectrum file."""
    with open(path, "rb") as file:
        if file.readline() != wiscope.spectrum_header():
            raise SystemExit(f"{path} was not written by WiScope.")
        for line in file:
            try:
                when, *numbers = line.decode().split(",")
                when = datetime.datetime.strptime(when + "+0000", "%Y-%m-%d %H:%M:%S.%f%z")
                sweeps, *busy = map(int, numbers)
            except ValueError:
                return
            if (not line.endswith(b"\n") or len(busy) != len(wiscope.SPECTRUM_MHZ) or
                    not 0 <= min(busy) <= max(busy) <= sweeps or not sweeps):
                return  # the capture was cut off here
            yield when.timestamp(), sweeps, busy


def _begins_with(path, header):
    with open(path, "rb") as file:
        return file.read(len(header)) == header


def is_ble_pcap(path):
    return _begins_with(path, wiscope.ble_pcap_header())


def is_spectrum(path):
    return _begins_with(path, wiscope.spectrum_header())


def during(records, others):
    """The records, and in between the others that belong to the same time. What was measured
    before the first record or after the last one is left out: the files can be of different
    captures, days apart."""
    other = next(others, None)
    started = False
    for record in records:
        while other and other[0] <= record[0]:
            if started:
                yield other
            other = next(others, None)
        started = True
        yield record


class Replay:
    """Plays a saved capture at its original speed, with the spectrum that was saved next to it."""

    can_tune = False
    locked = None
    measuring = False  # until the first measurement
    gain = None

    def __init__(self, model, capture, path, bluetooth=None):
        self.model = model
        self.bluetooth = bluetooth or BleModel()
        self.spectrum = SpectrumModel()
        self.receiver = ReceiverModel()  # stays empty: what it hears is not saved
        self.capture = capture
        self._previous = None
        if is_spectrum(path):
            self.listen, self._spectrum_path = None, path
        else:
            self.listen = "ble" if is_ble_pcap(path) else "wifi"  # one file holds one of them
            beside = wiscope.spectrum_path(path)
            found = os.path.isfile(beside) and is_spectrum(beside)
            self._spectrum_path = beside if found else None
        self.state, self.message = "replay", f"Playing {os.path.basename(path)}"
        self._path = path
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join(3)

    def show_wireshark(self, program):
        """Opens the whole file: it is there already, so there is nothing to wait for."""
        wiscope.open_wireshark(program, self._path)
        return True

    def _run(self):
        if self.listen == "ble":
            self.bluetooth.prepare()
        for when, play, values in self._in_time(self._records()):
            play(when, *values)
        if not self._stop.is_set():
            self.state, self.message = "ended", "The capture has ended"

    def _records(self):
        """(time in s, the function that plays it, what is in it)"""
        def read(reader, path, play):
            return ((when, play, values) for when, *values in reader(path))
        rows = iter(())
        if self._spectrum_path:
            rows = read(read_spectrum, self._spectrum_path, self._play_spectrum)
        if self.listen is None:
            return rows
        if self.listen == "ble":
            return during(read(read_ble_pcap, self._path, self._play_advert), rows)
        return during(read(read_pcap, self._path, self._play_frame), rows)

    def _in_time(self, records):
        """Passes each record on when its time has come."""
        offset = None
        for record in records:
            if offset is None:
                offset = time.time() - record[0]
            wait = record[0] + offset - time.time()
            if wait > 0.01 and self._stop.wait(wait):
                return
            yield record

    def _play_frame(self, when, rssi, channel, frame, device_us, rate, flags):
        # The file does not say where the radio was between two frames, so this is close,
        # not exact: count the pause for the channel of the later frame.
        pause = 0 if self._previous is None else when - self._previous
        self.model.listened(time.time(), channel, min(max(pause, 0), 0.3))
        self.model.frame(time.time(), rssi, channel, frame, device_us, rate, flags)
        self.capture.frames += 1
        self.capture.channel = channel
        self._previous = when

    def _play_advert(self, when, *advert):
        self.bluetooth.advert(time.time(), *advert)
        self.capture.adverts += 1

    def _play_spectrum(self, when, sweeps, busy):
        self.spectrum.report(time.time(), sweeps, busy)
        self.capture.measurements += 1
        self.measuring = True


def state(source, model, seconds):
    capture = source.capture
    result = model.snapshot(time.time(), seconds)
    for network in result["networks"]:
        network["checks"] = security.check(network)
    result.update({
        "status": {"state": source.state, "message": source.message},
        "bluetooth": source.bluetooth.snapshot(time.time(), seconds),
        "spectrum": source.spectrum.snapshot(time.time(), seconds),
        "tuning": {"channel": capture.channel, "locked": source.locked,
                   "available": source.can_tune, "listen": source.listen,
                   "spectrum": source.measuring, "gain": source.gain},
        "totals": {"frames": capture.frames, "adverts": capture.adverts,
                   "lost_on_board": capture.board_dropped,
                   "lost_on_usb": capture.lost},
    })
    return result


def report_data(state, network):
    """The same moment twice, so that the reader can switch: with names, and without."""
    versions = {"shown": state, "hidden": report.hide(state)}
    for version in versions.values():
        version["summary"] = report.summary(version, network)
    return dict(versions, network=network, time=time.time())


class Handler(BaseHTTPRequestHandler):
    def _reply(self, code, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _is_local(self):
        """Refuses requests that a web site sends here under its own name (DNS rebinding)."""
        port = self.server.server_port
        if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self._reply(403, {"error": "Open the dashboard as http://127.0.0.1"})
        return False

    def do_GET(self):
        if not self._is_local():
            return
        url = urlsplit(self.path)
        if url.path in ("/api/state", "/api/report"):
            query = {key: values[0] for key, values in parse_qs(url.query).items()}
            wanted, network = query.get("seconds", "60"), query.get("network")
            if wanted not in map(str, RANGES):
                self._reply(400, {"error": f"seconds must be one of {RANGES}"})
                return
            now = state(self.server.source, self.server.source.model, int(wanted))
            if url.path == "/api/report":
                number = next((n["number"] for n in now["networks"]
                               if str(n["number"]) == network), None)
                now = report_data(now, number)
            elif query.get("hide") == "1":
                now = report.hide(now)
            self._reply(200, now)
        elif url.path == "/api/sdr":
            try:
                after = float(parse_qs(url.query).get("after", ["0"])[0])
            except ValueError:
                after = math.nan
            if not math.isfinite(after):
                self._reply(400, {"error": "after must be the time of a row"})
                return
            self._reply(200, self.server.source.receiver.snapshot(time.time(), after))
        elif url.path in PAGES:
            name, kind = PAGES[url.path]
            with open(os.path.join(HERE, name), "rb") as file:
                self._reply(200, file.read(), kind)
        else:
            self._reply(404, {"error": "not found"})

    def do_POST(self):
        """POST /api/channel {"channel": 6}, or null to go through all channels.
        POST /api/listen {"listen": "wifi"}, "ble", "both" or "sdr".
        POST /api/gain {"gain": 20}, 0 to 76: how much the receiver (sdr) amplifies.
        POST /api/spectrum {"spectrum": true}, or false.
        POST /api/wireshark {"wireshark": true} opens it on this computer."""
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = 0
        # Read it before any answer: Windows drops the answer if something was left unread.
        body = self.rfile.read(min(max(length, 0), 1000))
        if not self._is_local():
            return
        # A browser sends this type to another site only after asking, and we never agree.
        if self.headers.get("Content-Type") != "application/json":
            self._reply(415, {"error": "send application/json"})
            return
        path = urlsplit(self.path).path
        if path not in ("/api/channel", "/api/listen", "/api/gain", "/api/spectrum",
                        "/api/wireshark"):
            self._reply(404, {"error": "not found"})
            return
        try:
            wanted = json.loads(body)[path.rpartition("/")[2]]
        except (ValueError, KeyError, TypeError):
            wanted = ""  # right for none of them
        source = self.server.source
        if path == "/api/listen" and wanted not in LISTEN:
            self._reply(400, {"error": f"listen must be one of {LISTEN}"})
        elif path == "/api/gain" and (type(wanted) is not int or wanted not in wiscope.SDR_GAINS):
            self._reply(400, {"error": "gain must be 0-76"})
        elif path == "/api/channel" and wanted is not None and (
                type(wanted) is not int or wanted not in CHANNELS):
            self._reply(400, {"error": "channel must be 1-13 or null"})
        elif path == "/api/spectrum" and type(wanted) is not bool:
            self._reply(400, {"error": "spectrum must be true or false"})
        elif path == "/api/wireshark":
            self._show_wireshark(wanted)
        elif not source.can_tune:
            self._reply(409, {"error": "a replay cannot change what the radio does"})
        elif path == "/api/listen":
            source.listen_to(wanted)
            self._reply(200, {"listen": wanted})
        elif path == "/api/gain":
            source.gain = wanted
            self._reply(200, {"gain": wanted})
        elif path == "/api/spectrum":
            source.measure(wanted)
            self._reply(200, {"spectrum": wanted})
        else:
            source.tune(wanted)
            self._reply(200, {"locked": wanted})

    def _show_wireshark(self, wanted):
        source = self.server.source
        if wanted is not True:
            self._reply(400, {"error": "wireshark must be true"})
        elif source.listen in (None, "sdr"):
            self._reply(409, {"error": "Wireshark cannot show the spectrum."})
        else:
            try:
                opened = source.show_wireshark(wiscope.find_wireshark())
            except SystemExit:
                self._reply(404, {"error": "Wireshark was not found on this computer. "
                                           "Install it from wireshark.org."})
            except OSError as error:
                self._reply(500, {"error": f"Wireshark did not start: {error}"})
            else:
                self._reply(200, {"opened": opened})

    def log_message(self, *args):
        pass  # one request per second would fill the terminal


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let a second program take over a port that is in use.
    allow_reuse_address = os.name != "nt"

    def __init__(self, port, source):
        super().__init__(("127.0.0.1", port), Handler)
        self.source = source


def serial_opener(wanted):
    try:
        import serial
    except ImportError:
        raise SystemExit("pyserial is missing. Install it with: pip install pyserial")

    def open_port():
        port = serial.Serial(baudrate=wiscope.BAUD, timeout=0.1, write_timeout=2)
        port.port = wanted or wiscope.find_port()
        port.dtr = port.rts = False  # on many boards these lines reset the chip
        port.open()
        return port
    return open_port


def main():
    parser = argparse.ArgumentParser(description="Live dashboard for a WiScope board. "
                                                 "Use it on your own networks.")
    parser.add_argument("--port", help="serial port, such as COM5 (default: find the board)")
    parser.add_argument("--channel", type=int, choices=CHANNELS, metavar="1-13",
                        help="stay on one channel (default: go through all of them)")
    parser.add_argument("--listen", choices=LISTEN, default="wifi",
                        help="what to listen to at first (default: wifi). With both, each has "
                             "the radio for half of the time. With sdr, the radio works as a "
                             "receiver for the whole band")
    parser.add_argument("--spectrum", action="store_true", help="also measure how busy the band "
                        "is, with an nRF24L01+ module on the board")
    parser.add_argument("-o", "--output", help="also save everything to this .pcap file. "
                        "Bluetooth goes to the same name with -ble at the end, and the spectrum "
                        "to -spectrum.csv. What the receiver (sdr) hears is not saved")
    parser.add_argument("--wireshark", action="store_true", help="also show it live, with a "
                        "window each for Wi-Fi and Bluetooth")
    parser.add_argument("--replay", metavar="FILE", help="play a file that WiScope saved. The "
                        "spectrum that was saved next to it plays too")
    parser.add_argument("--http-port", type=int, default=8088, help="default: 8088")
    parser.add_argument("--no-browser", action="store_true", help="do not open the page")
    args = parser.parse_args()

    makers = Makers()
    makers.load()
    model = Model(makers)
    bluetooth = BleModel(makers, BluetoothNames())
    viewer = wiscope.find_wireshark() if args.wireshark else None
    if args.replay:
        if (args.output or args.port or args.channel or args.wireshark or args.spectrum or
                args.listen != "wifi"):
            parser.error("--replay does not go with --port, --channel, --listen, --spectrum, "
                         "--output or --wireshark")
        if not os.path.isfile(args.replay):
            raise SystemExit(f"{args.replay} does not exist.")
        if not is_ble_pcap(args.replay) and not is_spectrum(args.replay):
            next(read_pcap(args.replay), None)  # complain now if it is not ours
        source = Replay(model, wiscope.Capture(), args.replay, bluetooth)
    else:
        open_port = serial_opener(args.port)
        capture = wiscope.Capture(*wiscope.outputs(args.output, viewer))
        source = Board(model, capture, open_port, args.channel, bluetooth, args.listen,
                       args.spectrum)

    try:
        server = Server(args.http_port, source)
    except OSError:
        raise SystemExit(f"Port {args.http_port} is in use. Is the dashboard already open? "
                         "Choose another one with --http-port.")
    source.start()
    url = f"http://127.0.0.1:{args.http_port}"
    print(f"Dashboard: {url}   Ctrl+C stops.", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        source.stop()
        said = source.capture.close(args.output)
        if args.output:
            print(said)


if __name__ == "__main__":
    sys.exit(main())
