"""Who is on Bluetooth LE: turns advertisements into devices with a name, a company and a type.

parse() never trusts the sender: every length is checked first, and what does not fit is left
out. A phone or a watch changes its address every few minutes, and then counts as a new
device. We do not try to link the old address to the new one: that would be tracking people.
"""
import struct
import threading
import uuid
from collections import deque

from airmodel import (HISTORY_SECONDS, RATE_SECONDS, find_or_add, mac_text, readable, smooth,
                      time_spans)

MAX_DEVICES = 1000
UNKNOWN_RSSI = 127

# The parts of an advertisement ("AD types").
SOME_UUIDS16, ALL_UUIDS16 = 0x02, 0x03
SHORT_NAME, FULL_NAME, TX_POWER = 0x08, 0x09, 0x0A
SERVICE_DATA16, APPEARANCE, MANUFACTURER_DATA = 0x16, 0x19, 0xFF

APPLE, MICROSOFT = 0x004C, 0x0006
FAST_PAIR, EDDYSTONE = 0xFE2C, 0xFEAA
URL_STARTS = ("http://www.", "https://www.", "http://", "https://")
URL_ENDINGS = (".com", ".org", ".edu", ".net", ".info", ".biz", ".gov")

# Services that only one kind of device offers.
TYPE_OF_SERVICE = {0x180D: "Heart rate monitor", 0x1810: "Blood pressure monitor",
                   0x1812: "Input device", 0x1816: "Cycling sensor", 0x1818: "Cycling sensor",
                   0x1808: "Glucose meter", 0x1809: "Thermometer"}


class Advert:
    """What one advertisement says about its sender. None: it does not say."""

    def __init__(self):
        self.name = None
        self.name_is_full = False
        self.company = None     # number of the company, as assigned by the Bluetooth SIG
        self.appearance = None  # number of the kind of device, likewise
        self.services = []      # 16-bit numbers
        self.tx_power = None    # dBm
        self.format = None      # a known kind of advertisement, such as "iBeacon"
        self.beacon = None      # what a beacon says


def _manufacturer(body, advert):
    if len(body) < 2:
        return
    company, data = struct.unpack_from("<H", body)[0], body[2:]
    # Two formats carry the number of the company that invented them, whoever made the device.
    if company == APPLE and data[:2] == b"\x02\x15" and len(data) == 23:
        major, minor = struct.unpack_from(">HH", data, 18)
        advert.format = "iBeacon"
        advert.beacon = {"uuid": str(uuid.UUID(bytes=bytes(data[2:18]))), "major": major,
                         "minor": minor}
    elif company == MICROSOFT and data[:1] == b"\x03":
        advert.format = "Swift Pair"
    else:
        advert.company = company
        if data[:2] == b"\xbe\xac" and len(data) == 24:
            advert.format = "AltBeacon"


def _eddystone_url(body):
    if not body or body[0] >= len(URL_STARTS):
        return None
    url = URL_STARTS[body[0]]
    for byte in body[1:]:
        if byte < 2 * len(URL_ENDINGS):
            url += URL_ENDINGS[byte % 7] + ("/" if byte < 7 else "")
        elif 0x20 < byte < 0x7F:
            url += chr(byte)
        else:
            return None
    return url


def _service_data(body, advert):
    if len(body) < 2:
        return
    service, data = struct.unpack_from("<H", body)[0], body[2:]
    if service not in advert.services:
        advert.services.append(service)
    if service == FAST_PAIR:
        advert.format = "Fast Pair"
    elif service == EDDYSTONE and data:
        advert.format = "Eddystone"
        if data[0] == 0x10:
            url = _eddystone_url(data[2:])
            advert.beacon = {"url": url} if url else None
        elif data[0] == 0x00 and len(data) >= 18:
            advert.beacon = {"namespace": data[2:12].hex(), "instance": data[12:18].hex()}
        elif data[0] == 0x20 and len(data) >= 14 and data[1] == 0:
            millivolt, temperature = struct.unpack_from(">Hh", data, 2)
            advert.beacon = {"battery_mv": millivolt or None,  # 0: not powered by a battery
                             "temperature_c": None if temperature == -0x8000
                             else round(temperature / 256, 1)}


def parse(data):
    advert = Advert()
    pos = 0
    while pos < len(data):
        length = data[pos]
        if length == 0 or pos + 1 + length > len(data):  # the end, or damaged
            break
        kind, body = data[pos + 1], data[pos + 2:pos + 1 + length]
        pos += 1 + length
        if kind in (SHORT_NAME, FULL_NAME):
            if not advert.name_is_full and readable(body) is not None:
                advert.name, advert.name_is_full = readable(body), kind == FULL_NAME
        elif kind in (SOME_UUIDS16, ALL_UUIDS16):
            for (service,) in struct.iter_unpack("<H", body[:len(body) & ~1]):
                if service not in advert.services:
                    advert.services.append(service)
        elif kind == TX_POWER and len(body) == 1:
            advert.tx_power = struct.unpack("b", body)[0]
        elif kind == APPEARANCE and len(body) == 2:
            advert.appearance = struct.unpack("<H", body)[0]
        elif kind == SERVICE_DATA16:
            _service_data(body, advert)
        elif kind == MANUFACTURER_DATA:
            _manufacturer(body, advert)
    return advert


def address_type(address, is_random):
    """The two highest bits of a random address say what it is for."""
    if not is_random:
        return "public"          # bought from the IEEE, so it names the maker
    return {0b11: "static",      # chosen once, stays at least until a restart
            0b01: "resolvable",  # changes. Only devices it was paired with recognize it
            0b00: "non-resolvable"}.get(address[0] >> 6, "unknown")


class _Device:
    def __init__(self, number):
        self.number = number
        self.rssi = None
        self.seen = 0.0
        self.name = None
        self.name_is_full = False
        self.company = self.appearance = self.tx_power = self.format = self.beacon = None
        self.services = []
        self.connectable = False

    def learn(self, advert):
        """Devices spread what they say over several advertisements, so keep the rest."""
        if advert.name is not None and (advert.name_is_full or not self.name_is_full):
            self.name, self.name_is_full = advert.name, advert.name_is_full
        if advert.beacon is not None:  # some send a link and the battery level in turns
            same = advert.format == self.format
            self.beacon = dict(self.beacon or {} if same else {}, **advert.beacon)
        for field in ("company", "appearance", "tx_power", "format"):
            value = getattr(advert, field)
            if value is not None:
                setattr(self, field, value)
        for service in advert.services:
            if service not in self.services and len(self.services) < 32:
                self.services.append(service)


class _Second:
    def __init__(self, second):
        self.second = second
        self.devices = {}  # key: [advertisements, those with a known RSSI, sum of these]


class BleModel:
    """Collects advertisements from one thread and gives snapshots to others."""

    def __init__(self, makers=None, names=None):
        self._makers = makers
        self._names = names
        self._lock = threading.Lock()
        self._devices = {}  # (address, is it random?): _Device
        self._history = deque()

    def prepare(self):
        """Loading the names takes several seconds, so only do it for those who need them."""
        if self._names is not None:
            self._names.load()

    def advert(self, now, rssi, kind, kind_of_address, address, data):
        advert = parse(data)
        key = (address, bool(kind_of_address & 1))
        with self._lock:
            device = find_or_add(self._devices, key, _Device, MAX_DEVICES)
            device.learn(advert)
            device.seen = now
            if kind in (0, 1):
                device.connectable = True
            if not self._history or self._history[-1].second < int(now):
                self._history.append(_Second(int(now)))
                while self._history[0].second < int(now) - HISTORY_SECONDS:
                    self._history.popleft()
            counts = self._history[-1].devices.setdefault(key, [0, 0, 0])
            counts[0] += 1
            if rssi != UNKNOWN_RSSI:
                device.rssi = smooth(device.rssi, rssi)
                counts[1] += 1
                counts[2] += rssi

    def snapshot(self, now, seconds):
        """Plain data for JSON: the devices that were heard in the last `seconds`."""
        with self._lock:
            end = int(now)
            step, spans = time_spans(self._history, end, seconds)
            heard, per_device, recent = {}, {}, 0
            for entry in self._history:
                if end - RATE_SECONDS <= entry.second < end:
                    recent += sum(counts[0] for counts in entry.devices.values())
                for key, counts in entry.devices.items():
                    if end - seconds <= entry.second <= end:
                        heard[key] = heard.get(key, 0) + counts[0]
                    per_device.setdefault(key, {})[entry.second] = counts
            return {
                "devices": [self._row(now, key, self._devices[key], count,
                                      self._signal(per_device[key], spans))
                            for key, count in heard.items() if key in self._devices],
                "rate": round(recent / RATE_SECONDS, 1),
                "step": step,  # seconds between two points of "signal"
                "knows_names": self._names is not None and self._names.available,
            }

    @staticmethod
    def _signal(seconds, spans):
        """The average signal at each point in time. None: nothing heard."""
        points = []
        for span in spans:
            covered = [seconds[s] for s in range(*span) if s in seconds] if span else []
            known = sum(counts[1] for counts in covered)
            points.append(round(sum(counts[2] for counts in covered) / known) if known else None)
        return points

    def _company(self, address, is_random, device):
        if device.company is not None and self._names is not None:
            name = self._names.company(device.company)
            if name:
                return name
        if not is_random and self._makers is not None:
            return self._makers.name(address)
        return None

    def _type(self, device):
        """The most exact thing that the device says about itself."""
        if device.format in ("iBeacon", "AltBeacon", "Eddystone"):
            return "Beacon"
        if device.appearance and self._names is not None:
            name = self._names.appearance(device.appearance)
            if name:
                return name
        for service in device.services:
            if service in TYPE_OF_SERVICE:
                return TYPE_OF_SERVICE[service]
        return None

    def _row(self, now, key, device, count, signal):
        address, is_random = key
        names = self._names
        return {"number": device.number, "address": mac_text(address),
                "address_type": address_type(address, is_random), "name": device.name,
                "company": self._company(address, is_random, device),
                "company_id": device.company, "type": self._type(device),
                "format": device.format, "beacon": device.beacon,
                "services": [{"uuid": f"{s:04x}", "name": names.service(s) if names else None}
                             for s in device.services],
                "rssi": None if device.rssi is None else round(device.rssi),
                "tx_power": device.tx_power, "connectable": device.connectable,
                "adverts": count, "signal": signal, "age": max(0, round(now - device.seen))}
