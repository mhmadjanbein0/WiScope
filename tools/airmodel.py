"""What is on the air: turns raw 802.11 frames into networks, clients and channel activity.

parse() follows the same rules as lib/ieee80211 on the board. Every byte comes from an
unknown radio, so each read is checked against the length first.
"""
import threading
from collections import deque

import handshake
from airtime import BLOCK_ACK, MAX_RESERVATION_US, ChannelClock
from events import EventLog

MANAGEMENT, CONTROL, DATA = 0, 1, 2
PROBE_RESPONSE, BEACON, DISASSOCIATION, DEAUTHENTICATION = 5, 8, 10, 12
CHANNELS = range(1, 14)
NO_TID = 16  # frames without QoS share one stream of numbers

HISTORY_SECONDS = 900
MAX_NETWORKS = 500
MAX_CLIENTS = 1000
RATE_SECONDS = 4  # one sweep over all channels takes 3.9 s


class Frame:
    __slots__ = ("kind", "subtype", "receiver", "transmitter", "bssid", "station",
                 "from_station", "announces", "ssid", "ap_channel", "secondary", "security",
                 "duration", "sequence", "tid", "payload", "retry", "window", "received",
                 "handshake", "wps", "pmf", "old_wpa", "reason")

    def __init__(self, kind, subtype):
        self.kind = kind
        self.subtype = subtype
        self.receiver = self.transmitter = self.bssid = self.station = None
        self.duration = 0       # microseconds that the frame reserves after itself
        self.sequence = None    # data frames that carry something: number, stream and body.
                                # Also of disconnect messages
        self.tid = NO_TID
        self.payload = b""
        self.retry = False      # the sender says that it sent this frame before
        self.window = None      # block ack: the first number that it reports on
        self.received = ()      # block ack: the numbers of the data frames that arrived
        self.handshake = None
        self.from_station = False
        self.announces = False  # a beacon or probe response: describes a network
        self.ssid = None        # None: not given, or hidden
        self.ap_channel = None
        self.secondary = 0      # 40 MHz: the second channel is above (1) or below (-1)
        self.security = None
        self.wps = None         # can devices join with a button or a PIN?
        self.pmf = None         # protected management frames: "off", "optional" or "required"
        self.old_wpa = False    # allows the first WPA too
        self.reason = None      # disconnect messages: a number from the standard


def readable(raw):
    """A name somebody sent, or None if it is hidden (empty, or filled with zeros)."""
    if not any(raw):
        return None
    # Control and direction-changing characters could disguise the name.
    return "".join(c if c.isprintable() else "\N{REPLACEMENT CHARACTER}"
                   for c in raw.decode("utf-8", "replace"))


def _parse_rsn(body, frame):
    """How clients may prove who they are (the AKM list), and if management is protected."""
    frame.security, pos = _rsn_security(body)
    capabilities = body[pos] if len(body) >= pos + 2 else 0
    frame.pmf = "required" if capabilities & 0x40 else "optional" if capabilities & 0x80 else "off"


def _rsn_security(body):
    """(security, where the capabilities follow)"""
    pos = 6  # version 2, group cipher 4
    if len(body) < pos + 2:
        return "WPA2", len(body)  # the standard's defaults apply
    pos += 2 + 4 * int.from_bytes(body[pos:pos + 2], "little")
    if len(body) < pos + 2:
        return "WPA2", len(body)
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
        return "WPA2/WPA3", pos
    for kind, name in (("sae", "WPA3"), ("psk", "WPA2"), ("enterprise", "Enterprise"),
                       ("owe", "OWE")):
        if kind in kinds:
            return name, pos
    return "Unknown", pos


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
            frame.ssid = readable(body)
        elif kind == 3 and size == 1:
            frame.ap_channel = body[0]
        elif kind == 61 and size >= 2:  # HT operation
            if frame.ap_channel is None:
                frame.ap_channel = body[0]
            side = body[1] & 0x03 if body[1] & 0x04 else 0
            frame.secondary = {1: 1, 3: -1}.get(side, 0)
        elif kind == 48:
            _parse_rsn(body, frame)
        elif kind == 221 and body[:4] == b"\x00\x50\xf2\x01":
            frame.old_wpa = True
            if frame.security in ("Open", "WEP"):
                frame.security = "WPA"
        elif kind == 221 and body[:4] == b"\x00\x50\xf2\x04":
            frame.wps = True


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
    frame.window = first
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
    frame.retry = bool(data[1] & 0x08)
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
            frame.wps = False
            _parse_elements(data[body:], frame)
            if frame.security in ("WPA", "WEP", "Open"):
                frame.old_wpa = False  # there is nothing newer
        elif frame.subtype in (DISASSOCIATION, DEAUTHENTICATION):
            frame.sequence = int.from_bytes(data[22:24], "little") >> 4
            frame.retry = bool(flags & 0x08)
            body = 24 + (4 if order else 0)
            if len(data) >= body + 2 and not protected:
                frame.reason = int.from_bytes(data[body:body + 2], "little")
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


def smooth(old, new):
    return float(new) if old is None else old + 0.3 * (new - old)


class _Network:
    def __init__(self, number):
        self.number = number
        self.ssid = None
        self.channel = self.secondary = 0
        self.rssi = None
        self.security = "Unknown"
        self.wps = self.pmf = None
        self.old_wpa = False
        self.watch = None  # what the event log knows
        self.frames = 0
        self.seen = 0.0


# What a Stream knows about a number. All but UNKNOWN are counted.
UNKNOWN, SKIPPED, MISSING, ARRIVED, REPEATED = range(5)


class Stream:
    """Counts the frames of one numbered stream, each number once.

    We learn of a frame when we hear it, when it is repeated, and from every block ack that
    lists it. Numbers run from 0 to 4095 and start again.

    The numbers have no holes, so they also tell how many frames we missed: 20 and then 25
    means that there were four in between. It can be 4096 more, if the numbers went round
    without us, so the count is never too high. Only after a long silence it might be, because
    the device may have left, come back and started with a new number.

    A block ack also shows what did not arrive: a number that it leaves out although a later
    one is there. If that number arrives after all, the frame was sent again.
    """
    REPEATS = 256       # a number this close behind the newest is an old one again
    LONG_SILENCE = 10   # seconds

    def __init__(self):
        self.seen = 0      # frames that we heard, or heard about
        self.repeated = 0  # those of them that turned out to be sent again
        self._newest = None
        self._heard = None  # when
        self._state = bytearray(4096)

    def add(self, numbers, window=None, retry=False, now=None):
        """Returns how many frames this adds to the count. `window` is where the block ack that
        lists the numbers begins. Without `now`, frames that we missed are not counted."""
        if not numbers:
            return 0
        follows = None not in (now, self._heard) and now - self._heard <= self.LONG_SILENCE
        self._heard = now
        if self._newest is None:
            # The first block ack also lists frames from before we listened.
            self._newest = numbers[-1]
            for back in range(64):
                self._state[(self._newest - back) & 0xFFF] = ARRIVED
            self.seen += 1
            if retry:
                self._state[self._newest] = REPEATED
                self.repeated += 1
            return 1
        new = 0
        for number in numbers:
            ahead = (number - self._newest) & 0xFFF
            if 0 < ahead <= 4096 - self.REPEATS:
                # Moving on. What we knew about these numbers is from their last use.
                for step in range(1, ahead):
                    self._state[(self._newest + step) & 0xFFF] = SKIPPED if follows else UNKNOWN
                new += ahead - 1 if follows else 0
                self._state[number] = UNKNOWN
                self._newest = number
            before = self._state[number]
            new += before == UNKNOWN
            self.seen += before < ARRIVED
            if before == MISSING or retry and before != REPEATED:
                self._state[number] = REPEATED
                self.repeated += 1
            elif before < ARRIVED:
                self._state[number] = ARRIVED
        if window is not None:
            for step in range((numbers[-1] - window) & 0xFFF):
                number = (window + step) & 0xFFF
                if self._state[number] < MISSING:
                    new += self._state[number] == UNKNOWN
                    self._state[number] = MISSING
        return new


class _Client:
    def __init__(self, number):
        self.number = number
        self.bssid = b""
        self.rssi = None  # only known once we hear the client itself, not just its AP
        self.seen = 0.0
        self.streams = {}  # (from the client?, tid): Stream


def find_or_add(table, key, make, limit):
    """The entry for an address, or a new one with the next free number."""
    entry = table.get(key)
    if entry is None:
        if len(table) >= limit:  # the one that was silent for longest makes room
            del table[min(table, key=lambda k: table[k].seen)]
        entry = table[key] = make(max((e.number for e in table.values()), default=0) + 1)
    return entry


def time_spans(history, end, seconds, points=60, at_least=RATE_SECONDS):
    """The seconds (from, to) that each point of a line covers, oldest first. None: before
    the capture began.

    Each point covers `at_least` this many seconds. The default is one sweep: otherwise the
    line would jump whenever the radio moves between a busy and a quiet channel.
    """
    step = seconds // points
    window = max(step, at_least)
    first = history[0].second if history else end
    spans = []
    for i in range(points):
        stop = end - (points - 1 - i) * step
        start = max(first, stop - window)
        spans.append((start, stop) if start < stop else None)
    return step, spans


class _Second:
    """What happened in one second."""

    def __init__(self, second):
        self.second = second
        self.channels = {}  # channel: [management, control, data, s listened, us busy]
        # address: [frames sent, received, bytes heard of these, seen, repeated]
        # The last two cover both directions, see Stream.
        self.clients = {}


class Model:
    """Collects frames from one thread and gives snapshots to others."""

    def __init__(self, makers=None):
        self._makers = makers
        self._clock = ChannelClock()
        self._clock_channel = None
        self._knows_speeds = False  # captures saved by older versions do not have them
        self._handshakes = handshake.Handshakes()
        self._events = EventLog()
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
                self._events.listened(channel, seconds)
                self._events.look_for_gone(now, self._networks)

    def _count_delivery(self, now, client, address, sent, frame):
        """Counts data frames once, however often and in whatever way we hear of them."""
        stream = client.streams.setdefault((sent, frame.tid), Stream())
        seen, repeated = stream.seen, stream.repeated
        if frame.sequence is None:  # a block ack
            new = stream.add(frame.received, frame.window, now=now)
        else:
            # Without QoS a device numbers everything it sends together, whoever it is for.
            new = stream.add([frame.sequence], retry=frame.retry,
                             now=None if frame.tid == NO_TID else now)
        seen, repeated = stream.seen - seen, stream.repeated - repeated
        if new or seen or repeated:
            usage = self._current(now).clients.setdefault(address, [0, 0, 0, 0, 0])
            usage[0 if sent else 1] += new
            usage[2] += len(frame.payload) if seen else 0
            usage[3] += seen
            usage[4] += repeated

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
        client = find_or_add(self._clients, station, _Client, MAX_CLIENTS)
        client.bssid = bssid
        client.seen = now
        self._count_delivery(now, client, station, sent, frame)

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
                network = find_or_add(self._networks, frame.bssid, _Network, MAX_NETWORKS)
                if frame.ssid is not None:  # a hidden name shows up in probe responses only
                    network.ssid = frame.ssid
                # Neighbouring channels overlap, so trust the AP over where our radio was.
                network.channel = frame.ap_channel or channel
                network.secondary = frame.secondary
                network.security = frame.security
                network.pmf, network.old_wpa = frame.pmf, frame.old_wpa
                if frame.subtype == BEACON or network.wps is None:
                    network.wps = frame.wps
                network.rssi = smooth(network.rssi, rssi)
                network.seen = now
                network.frames += 1
                self._events.announced(now, channel, frame.bssid, network, frame,
                                       frame.subtype == BEACON)
            elif frame.kind == MANAGEMENT:
                if frame.subtype in (DISASSOCIATION, DEAUTHENTICATION):
                    self._events.disconnected(now, frame, self._networks.get(frame.bssid))
            elif frame.kind == DATA:
                network = self._networks.get(frame.bssid)
                if network is not None:
                    network.frames += 1
                    network.seen = now
                # Only data frames prove that a client is on a network. Devices that never
                # join also send probe and authentication frames.
                if frame.station is not None:
                    client = find_or_add(self._clients, frame.station, _Client, MAX_CLIENTS)
                    client.bssid = frame.bssid
                    client.seen = now
                    if frame.sequence is not None:
                        self._count_delivery(now, client, frame.station, frame.from_station,
                                             frame)
                    if frame.handshake is not None:
                        client.streams.clear()  # a new visit, and the numbers start anew
                        self._handshakes.observe(now, frame.bssid, frame.station,
                                                 frame.handshake,
                                                 now if device_us is None else device_us / 1e6)
                    if frame.from_station:
                        client.rssi = smooth(client.rssi, rssi)

    def snapshot(self, now, seconds):
        """The state as plain data for JSON. `seconds` is the range of everything that is
        counted over time."""
        with self._lock:
            history = list(self._history)
            end = int(now)  # the running second is incomplete, so rates leave it out
            usage = self._usage(history, end, seconds)
            networks = [self._network_row(now, *item) for item in self._networks.items()]
            activity = self._activity(history, end, seconds)
            clients = [self._client_row(now, *item, usage.get(item[0], (0,) * 5),
                                        activity.get(item[0]))
                       for item in self._clients.items()]
            return {
                "networks": networks,
                "clients": clients,
                "rate": self._rate(history, end),
                "timeline": self._timeline(history, end, seconds),
                "channels": self._channels(history, end, seconds),
                "handshakes": {"complete": self._handshakes.complete,
                               "attempts": self._handshakes.rows(now)},
                "events": self._events.rows(now, self._networks),
                "knows_makers": self._makers is not None and self._makers.available,
            }

    def _maker(self, mac):
        return self._makers.name(mac) if self._makers is not None else None

    def _network_row(self, now, bssid, n):
        return {"number": n.number, "bssid": mac_text(bssid), "ssid": n.ssid, "channel": n.channel,
                "secondary": n.secondary, "rssi": round(n.rssi), "security": n.security,
                "wps": n.wps, "pmf": n.pmf, "old_wpa": n.old_wpa,
                "maker": self._maker(bssid),
                "frames": n.frames, "age": max(0, round(now - n.seen)),
                "clients": sum(c.bssid == bssid for c in self._clients.values())}

    def _client_row(self, now, mac, c, usage, activity):
        network = self._networks.get(c.bssid)
        return {"number": c.number, "mac": mac_text(mac), "bssid": mac_text(c.bssid),
                "network": network.ssid if network else None,
                "rssi": None if c.rssi is None else round(c.rssi),
                "randomized": bool(mac[0] & 0x02),  # an address made up by software
                "maker": self._maker(mac),
                "sent": usage[0], "received": usage[1], "bytes_heard": usage[2],
                "seen": usage[3], "repeated": usage[4],
                "activity": activity,  # data frames per second, like the timeline
                "age": max(0, round(now - c.seen))}

    @staticmethod
    def _usage(history, end, seconds):
        """Data frames per client in the range."""
        totals = {}
        for entry in history:
            if end - seconds <= entry.second <= end:
                for mac, counts in entry.clients.items():
                    total = totals.setdefault(mac, [0] * 5)
                    for i, n in enumerate(counts):
                        total[i] += n
        return totals

    @staticmethod
    def _rate(history, end):
        total = sum(sum(counts[:3]) for entry in history
                    if end - RATE_SECONDS <= entry.second < end
                    for counts in entry.channels.values())
        return round(total / RATE_SECONDS, 1)

    def _timeline(self, history, end, seconds):
        """Frames per second by type."""
        step, spans = time_spans(history, end, seconds)
        per_second = {entry.second: [sum(kind) for kind in zip(*entry.channels.values())]
                      for entry in history if entry.channels}
        rows = []
        for span in spans:
            covered = [per_second[s] for s in range(*span) if s in per_second] if span else []
            rows.append([round(sum(c[kind] for c in covered) / (span[1] - span[0]), 1)
                         for kind in range(3)] if span else None)
        return {"step": step, "points": rows}

    def _activity(self, history, end, seconds):
        """Data frames per second for each client that had any in the range."""
        _, spans = time_spans(history, end, seconds)
        per_client = {}
        for entry in history:
            if end - seconds - RATE_SECONDS <= entry.second < end:
                for mac, counts in entry.clients.items():
                    per_client.setdefault(mac, {})[entry.second] = counts[0] + counts[1]
        return {mac: [None if span is None else
                      round(sum(frames.get(s, 0) for s in range(*span)) / (span[1] - span[0]), 1)
                      for span in spans]
                for mac, frames in per_client.items()}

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
