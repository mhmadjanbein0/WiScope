"""What is on the air: turns raw 802.11 frames into networks, clients and channel activity.

parse() follows the same rules as lib/ieee80211 on the board. Every byte comes from an
unknown radio, so each read is checked against the length first.
"""
import threading
from collections import deque

import handshake
from airtime import BLOCK_ACK, MAX_RESERVATION_US, ChannelClock

MANAGEMENT, CONTROL, DATA = 0, 1, 2
PROBE_RESPONSE, BEACON = 5, 8
CHANNELS = range(1, 14)
NO_TID = 16  # frames without QoS share one stream of numbers

HISTORY_SECONDS = 900
MAX_NETWORKS = 500
MAX_CLIENTS = 1000
RATE_SECONDS = 4  # one sweep over all channels takes 3.9 s


class Frame:
    __slots__ = ("kind", "subtype", "receiver", "transmitter", "bssid", "station",
                 "from_station", "announces", "ssid", "ap_channel", "secondary", "security",
                 "duration", "sequence", "tid", "payload", "received", "handshake")

    def __init__(self, kind, subtype):
        self.kind = kind
        self.subtype = subtype
        self.receiver = self.transmitter = self.bssid = self.station = None
        self.duration = 0       # microseconds that the frame reserves after itself
        self.sequence = None    # data frames that carry something: number, stream and body
        self.tid = NO_TID
        self.payload = b""
        self.received = ()      # block ack: the numbers of the data frames that arrived
        self.handshake = None
        self.from_station = False
        self.announces = False  # a beacon or probe response: describes a network
        self.ssid = None        # None: not given, or hidden
        self.ap_channel = None
        self.secondary = 0      # 40 MHz: the second channel is above (1) or below (-1)
        self.security = None


def _ssid(raw):
    """A readable name, or None for a hidden network (empty, or filled with zeros)."""
    if not any(raw):
        return None
    # Control and direction-changing characters could disguise the name.
    return "".join(c if c.isprintable() else "\N{REPLACEMENT CHARACTER}"
                   for c in raw.decode("utf-8", "replace"))


def _rsn_security(body):
    """Reads how clients may prove who they are (the AKM list) from the RSN element."""
    pos = 6  # version 2, group cipher 4
    if len(body) < pos + 2:
        return "WPA2"  # the standard's defaults apply
    pos += 2 + 4 * int.from_bytes(body[pos:pos + 2], "little")
    if len(body) < pos + 2:
        return "WPA2"
    count = int.from_bytes(body[pos:pos + 2], "little")
    pos += 2
    kinds = set()
    for _ in range(count):
        suite = body[pos:pos + 4]
        if len(suite) < 4:
            break
        pos += 4
        if suite[:3] != b"\x00\x0f\xac":
            continue
        if suite[3] in (2, 4, 6):
            kinds.add("psk")
        elif suite[3] in (8, 9, 24, 25):
            kinds.add("sae")
        elif suite[3] in (1, 3, 5, 11, 12, 13):
            kinds.add("enterprise")
        elif suite[3] == 18:
            kinds.add("owe")
    if {"psk", "sae"} <= kinds:
        return "WPA2/WPA3"
    for kind, name in (("sae", "WPA3"), ("psk", "WPA2"), ("enterprise", "Enterprise"),
                       ("owe", "OWE")):
        if kind in kinds:
            return name
    return "Unknown"


def _parse_elements(data, frame):
    pos = 0
    seen_ssid = False
    while pos + 2 <= len(data):
        kind, size = data[pos], data[pos + 1]
        body = data[pos + 2:pos + 2 + size]
        if len(body) < size:
            return  # claims more bytes than we received
        pos += 2 + size
        if kind == 0 and size <= 32 and not seen_ssid:
            seen_ssid = True
            frame.ssid = _ssid(body)
        elif kind == 3 and size == 1:
            frame.ap_channel = body[0]
        elif kind == 61 and size >= 2:  # HT operation
            if frame.ap_channel is None:
                frame.ap_channel = body[0]
            side = body[1] & 0x03 if body[1] & 0x04 else 0
            frame.secondary = {1: 1, 3: -1}.get(side, 0)
        elif kind == 48:
            frame.security = _rsn_security(body)
        elif kind == 221 and body[:4] == b"\x00\x50\xf2\x01" and frame.security in ("Open", "WEP"):
            frame.security = "WPA"


def _parse_block_ack(data, frame):
    """Which of 64 consecutive data frames arrived. Other variants are rare and ignored."""
    if len(data) < 28:
        return
    control = int.from_bytes(data[16:18], "little")
    if control & 0x06 != 0x04:  # not the compressed variant
        return
    frame.tid = control >> 12
    first = int.from_bytes(data[18:20], "little") >> 4
    bits = int.from_bytes(data[20:28], "little")
    frame.received = [(first + i) & 0xFFF for i in range(64) if bits >> i & 1]


def _parse_data(data, frame, order, protected):
    if frame.subtype & 0x04:
        return  # carries nothing: tells the network that the device sleeps or wakes up
    body = 24
    if frame.subtype & 0x08:  # QoS
        body = 26 + (4 if order else 0)
        if len(data) < body:
            return
        frame.tid = data[24] & 0x0F
    frame.sequence = int.from_bytes(data[22:24], "little") >> 4
    frame.payload = bytes(data[body:])
    if not protected:
        frame.handshake = handshake.parse_message(frame.payload)


def parse(data):
    """Parses a frame without FCS. Returns None if it is too short or malformed."""
    if len(data) < 10 or data[0] & 0x03:
        return None
    frame = Frame((data[0] >> 2) & 0x03, data[0] >> 4)
    flags = data[1]
    if frame.kind not in (MANAGEMENT, CONTROL, DATA):
        return frame
    frame.receiver = bytes(data[4:10])
    duration = int.from_bytes(data[2:4], "little")
    if duration <= MAX_RESERVATION_US:  # larger values are not a duration
        frame.duration = duration
    if frame.kind == CONTROL:
        if frame.subtype in (8, 9, 10, 11, 14, 15):
            if len(data) < 16:
                return None
            frame.transmitter = bytes(data[10:16])
        if frame.subtype == BLOCK_ACK:
            _parse_block_ack(data, frame)
        return frame
    if len(data) < 24:
        return None

    to_ds, from_ds = bool(flags & 0x01), bool(flags & 0x02)
    protected, order = bool(flags & 0x40), bool(flags & 0x80)
    addr1, addr2, addr3 = bytes(data[4:10]), bytes(data[10:16]), bytes(data[16:22])
    frame.transmitter = addr2

    if frame.kind == MANAGEMENT:
        frame.bssid = addr3
        if frame.subtype in (BEACON, PROBE_RESPONSE) and not protected:
            body = 24 + (4 if order else 0) + 12  # timestamp 8, interval 2, capabilities 2
            if len(data) < body:
                return None
            frame.announces = True
            # The privacy bit alone means WEP, unless an element says otherwise.
            frame.security = "WEP" if data[body - 2] & 0x10 else "Open"
            _parse_elements(data[body:], frame)
    elif to_ds != from_ds:
        frame.bssid = addr1 if to_ds else addr2
        station = addr2 if to_ds else addr1
        if not station[0] & 0x01:  # not a group address
            frame.station = station
            frame.from_station = to_ds
            _parse_data(data, frame, order, protected)
    return frame


def mac_text(mac):
    return mac.hex(":")


def _smooth(old, new):
    return float(new) if old is None else old + 0.3 * (new - old)


class _Network:
    def __init__(self):
        self.ssid = None
        self.channel = self.secondary = 0
        self.rssi = None
        self.security = "Unknown"
        self.frames = 0
        self.seen = 0.0


class Stream:
    """Counts the frames of one numbered stream, each number once.

    We learn of a frame when we hear it, when it is repeated, and from every block ack that
    lists it. Numbers run from 0 to 4095 and start again.
    """
    HALF = 2048

    def __init__(self):
        self._newest = None
        self._seen = bytearray(4096)

    def add(self, numbers):
        """Returns how many of the numbers are new."""
        if self._newest is None:
            if not numbers:
                return 0
            # The first block ack also lists frames from before we listened.
            self._newest = numbers[-1]
            for back in range(64):
                self._seen[(self._newest - back) & 0xFFF] = 1
            return 1
        new = 0
        for number in numbers:
            ahead = (number - self._newest) & 0xFFF
            if 0 < ahead < self.HALF:
                # Moving on: the numbers half a turn away will be used again.
                for step in range(1, ahead + 1):
                    self._seen[(self._newest + self.HALF + step) & 0xFFF] = 0
                self._newest = number
            if not self._seen[number]:
                self._seen[number] = 1
                new += 1
        return new


class _Client:
    def __init__(self):
        self.bssid = b""
        self.rssi = None  # only known once we hear the client itself, not just its AP
        self.seen = 0.0
        self.streams = {}  # (from the client?, tid): Stream


def _entry(table, key, make, limit):
    entry = table.get(key)
    if entry is None:
        if len(table) >= limit:  # the one that was silent for longest makes room
            del table[min(table, key=lambda k: table[k].seen)]
        entry = table[key] = make()
    return entry


class _Second:
    """What happened in one second."""

    def __init__(self, second):
        self.second = second
        self.channels = {}  # channel: [management, control, data, s listened, us busy]
        self.clients = {}   # address: [frames sent, frames received, bytes heard of these]


class Model:
    """Collects frames from one thread and gives snapshots to others."""

    def __init__(self, makers=None):
        self._makers = makers
        self._clock = ChannelClock()
        self._clock_channel = None
        self._knows_speeds = False  # captures saved by older versions do not have them
        self._handshakes = handshake.Handshakes()
        self._lock = threading.Lock()
        self._networks = {}
        self._clients = {}
        self._history = deque()

    def _current(self, now):
        second = int(now)
        if not self._history or self._history[-1].second < second:
            self._history.append(_Second(second))
            while self._history[0].second < second - HISTORY_SECONDS:
                self._history.popleft()
        return self._history[-1]

    def _counts(self, now, channel):
        return self._current(now).channels.setdefault(channel, [0, 0, 0, 0.0, 0.0])

    def listened(self, now, channel, seconds):
        """The radio spent this long on a channel. Without it, rates cannot be compared."""
        if channel in CHANNELS:
            with self._lock:
                self._counts(now, channel)[3] += seconds

    def _count_delivery(self, now, client, address, sent, tid, numbers, size=0):
        """Counts data frames once, however often and in whatever way we hear of them."""
        new = client.streams.setdefault((sent, tid), Stream()).add(numbers)
        if new:
            usage = self._current(now).clients.setdefault(address, [0, 0, 0])
            usage[0 if sent else 1] += new
            usage[2] += size

    def _block_ack(self, now, frame):
        """The receiver of data confirms it slowly enough for us to hear, even when the data
        itself was too fast. Only members of a network do this, so it also shows clients."""
        if frame.transmitter in self._networks:
            bssid, station, sent = frame.transmitter, frame.receiver, True
        elif frame.receiver in self._networks:
            bssid, station, sent = frame.receiver, frame.transmitter, False
        else:
            return
        if station[0] & 0x01 or station in self._networks:
            return
        client = _entry(self._clients, station, _Client, MAX_CLIENTS)
        client.bssid = bssid
        client.seen = now
        self._count_delivery(now, client, station, sent, frame.tid, frame.received)

    def frame(self, now, rssi, channel, data, device_us=None, rate=0, flags=0):
        """`device_us` is when the frame began, on the board's clock. `rate` and `flags` say
        how it was sent. Without them everything works except the busy time."""
        frame = parse(data)
        if frame is None or frame.kind > DATA or channel not in CHANNELS:
            return
        with self._lock:
            counts = self._counts(now, channel)
            counts[frame.kind] += 1
            if device_us is not None and (rate or flags):
                self._knows_speeds = True
                if channel != self._clock_channel:
                    self._clock, self._clock_channel = ChannelClock(), channel
                counts[4] += self._clock.add(device_us, len(data), rate, flags, frame)
            if frame.received:
                self._block_ack(now, frame)
            if frame.announces:
                network = _entry(self._networks, frame.bssid, _Network, MAX_NETWORKS)
                if frame.ssid is not None:  # a hidden name shows up in probe responses only
                    network.ssid = frame.ssid
                # Neighbouring channels overlap, so trust the AP over where our radio was.
                network.channel = frame.ap_channel or channel
                network.secondary = frame.secondary
                network.security = frame.security
                network.rssi = _smooth(network.rssi, rssi)
                network.seen = now
                network.frames += 1
            elif frame.kind == DATA:
                network = self._networks.get(frame.bssid)
                if network is not None:
                    network.frames += 1
                    network.seen = now
                # Only data frames prove that a client is on a network. Devices that never
                # join also send probe and authentication frames.
                if frame.station is not None:
                    client = _entry(self._clients, frame.station, _Client, MAX_CLIENTS)
                    client.bssid = frame.bssid
                    client.seen = now
                    if frame.sequence is not None:
                        self._count_delivery(now, client, frame.station, frame.from_station,
                                             frame.tid, [frame.sequence], len(frame.payload))
                    if frame.handshake is not None:
                        self._handshakes.observe(now, frame.bssid, frame.station,
                                                 frame.handshake,
                                                 now if device_us is None else device_us / 1e6)
                    if frame.from_station:
                        client.rssi = _smooth(client.rssi, rssi)

    def snapshot(self, now, seconds):
        """The state as plain data for JSON. `seconds` is the range of everything that is
        counted over time."""
        with self._lock:
            history = list(self._history)
            end = int(now)  # the running second is incomplete, so rates leave it out
            usage = self._usage(history, end, seconds)
            networks = [self._network_row(now, *item) for item in self._networks.items()]
            clients = [self._client_row(now, *item, usage.get(item[0], (0, 0, 0)))
                       for item in self._clients.items()]
            return {
                "networks": networks,
                "clients": clients,
                "rate": self._rate(history, end),
                "timeline": self._timeline(history, end, seconds),
                "channels": self._channels(history, end, seconds),
                "handshakes": {"complete": self._handshakes.complete,
                               "attempts": self._handshakes.rows(now)},
                "knows_makers": self._makers is not None and self._makers.available,
            }

    def _maker(self, mac):
        return self._makers.name(mac) if self._makers is not None else None

    def _network_row(self, now, bssid, n):
        return {"bssid": mac_text(bssid), "ssid": n.ssid, "channel": n.channel,
                "secondary": n.secondary, "rssi": round(n.rssi), "security": n.security,
                "maker": self._maker(bssid),
                "frames": n.frames, "age": max(0, round(now - n.seen)),
                "clients": sum(c.bssid == bssid for c in self._clients.values())}

    def _client_row(self, now, mac, c, usage):
        network = self._networks.get(c.bssid)
        return {"mac": mac_text(mac), "bssid": mac_text(c.bssid),
                "network": network.ssid if network else None,
                "rssi": None if c.rssi is None else round(c.rssi),
                "randomized": bool(mac[0] & 0x02),  # an address made up by software
                "maker": self._maker(mac),
                "sent": usage[0], "received": usage[1], "bytes_heard": usage[2],
                "age": max(0, round(now - c.seen))}

    @staticmethod
    def _usage(history, end, seconds):
        """Data frames per client in the range."""
        totals = {}
        for entry in history:
            if end - seconds <= entry.second <= end:
                for mac, counts in entry.clients.items():
                    total = totals.setdefault(mac, [0, 0, 0])
                    for i, n in enumerate(counts):
                        total[i] += n
        return totals

    @staticmethod
    def _rate(history, end):
        total = sum(sum(counts[:3]) for entry in history
                    if end - RATE_SECONDS <= entry.second < end
                    for counts in entry.channels.values())
        return round(total / RATE_SECONDS, 1)

    @staticmethod
    def _timeline(history, end, seconds, points=60):
        """Frames per second by type, oldest first. None: before the capture began.

        Each point covers at least one sweep. Otherwise the line would jump whenever the
        radio moves between a busy and a quiet channel.
        """
        step = seconds // points
        window = max(step, RATE_SECONDS)
        first = history[0].second if history else end
        per_second = {entry.second: [sum(kind) for kind in zip(*entry.channels.values())]
                      for entry in history if entry.channels}
        rows = []
        for i in range(points):
            stop = end - (points - 1 - i) * step
            start = max(first, stop - window)
            if stop <= start:
                rows.append(None)
                continue
            covered = [per_second[s] for s in range(start, stop) if s in per_second]
            rows.append([round(sum(c[kind] for c in covered) / (stop - start), 1)
                         for kind in range(3)])
        return {"step": step, "points": rows}

    def _channels(self, history, end, seconds):
        """Frames per second of listening, so a channel we stayed on longer is not favoured."""
        totals = {channel: [0, 0, 0, 0.0, 0.0] for channel in CHANNELS}
        for entry in history:
            if end - seconds <= entry.second <= end:
                for channel, counts in entry.channels.items():
                    totals[channel] = [a + b for a, b in zip(totals[channel], counts)]
        rows = []
        for channel, (management, control, data, listened, busy) in totals.items():
            rate = (lambda n: round(n / listened, 1)) if listened >= 0.2 else (lambda n: None)
            rows.append({"channel": channel, "listened": round(listened, 1),
                         "management": rate(management), "control": rate(control),
                         "data": rate(data),
                         # Percent of the time. At least this much: more may go unheard.
                         "busy": min(100, max(0, round(busy / listened / 10_000, 1)))
                                 if self._knows_speeds and listened >= 0.2 else None})
        return rows
