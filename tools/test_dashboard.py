"""Tests for the dashboard program: python -m unittest discover tools"""
import http.client
import io
import json
import os
import struct
import tempfile
import threading
import time
import unittest
import unittest.mock

import airmodel
import airtime
import dashboard
import handshake
import makers
import wiscope
from test_wiscope import ADVERT, frame as frame_packet, hello, packet

AP = bytes.fromhex("02aaaaaaaa01")
PHONE = bytes.fromhex("02bbbbbbbb02")
BROADCAST = b"\xff" * 6


def header(fc0, fc1, a1, a2, a3):
    return bytes([fc0, fc1, 0, 0]) + a1 + a2 + a3 + b"\0\0"


def beacon(elements=b"", privacy=True, bssid=AP):
    return (header(0x80, 0, BROADCAST, bssid, bssid) + b"\0" * 8 + b"\x64\0" +
            (b"\x11\0" if privacy else b"\x01\0") + elements)


def element(kind, body):
    return bytes([kind, len(body)]) + body


def rsn(*akms):
    suites = b"".join(b"\x00\x0f\xac" + bytes([a]) for a in akms)
    return element(48, b"\x01\0\x00\x0f\xac\x04\x01\0\x00\x0f\xac\x04" +
                   struct.pack("<H", len(akms)) + suites)


def numbered(head, number):
    return head[:22] + struct.pack("<H", number << 4)


def data_up(number=0):
    return numbered(header(0x08, 0x41, AP, PHONE, AP), number) + b"secret"


def data_down(number=0):
    return numbered(header(0x08, 0x42, PHONE, AP, AP), number) + b"secret"


def qos_up(number, tid=0, retry=False):
    return (numbered(header(0x88, 0x49 if retry else 0x41, AP, PHONE, AP), number) +
            bytes([tid, 0]) + b"x" * 100)


def control(subtype, duration, receiver, transmitter=b"", rest=b""):
    return bytes([subtype << 4 | 0x04, 0]) + struct.pack("<H", duration) + receiver + transmitter + rest


def block_ack(receiver, transmitter, first, bits, tid=0):
    return control(9, 0, receiver, transmitter,
                   struct.pack("<HHQ", tid << 12 | 0x05, first << 4, bits))


def eapol(number, counter, nonce=b"\x11" * 32):
    info = {1: 0x008A, 2: 0x010A, 3: 0x13CA, 4: 0x030A}[number]
    key = struct.pack(">BHHQ", 2, info, 16, counter) + nonce + bytes(48)
    key += struct.pack(">H", 22) + bytes(22) if number in (2, 3) else struct.pack(">H", 0)
    body = handshake.SNAP_EAPOL + struct.pack(">BBH", 2, 3, len(key)) + key
    if number in (1, 3):
        return header(0x08, 0x02, PHONE, AP, AP) + body
    return header(0x08, 0x01, AP, PHONE, AP) + body


class ParseTest(unittest.TestCase):
    def test_beacon(self):
        frame = airmodel.parse(beacon(element(0, b"Lab") + element(3, b"\x08") +
                                      element(61, b"\x08\x05") + rsn(2)))
        self.assertTrue(frame.announces)
        self.assertEqual((frame.ssid, frame.ap_channel, frame.secondary, frame.security, frame.bssid),
                         ("Lab", 8, 1, "WPA2", AP))

    def test_40_mhz_side(self):
        for info, side in ((0x05, 1), (0x07, -1), (0x01, 0), (0x00, 0)):
            self.assertEqual(airmodel.parse(beacon(element(61, bytes([8, info])))).secondary, side)

    def test_names(self):
        for raw, name in ((b"", None), (b"\0\0\0", None), ("بيت".encode(), "بيت"),
                          (b"\x1b[2J", "\ufffd[2J"), ("a\u202eb".encode(), "a\ufffdb")):
            self.assertEqual(airmodel.parse(beacon(element(0, raw))).ssid, name)

    def test_security(self):
        wpa = element(221, b"\x00\x50\xf2\x01")
        for elements, privacy, name in (
                (b"", False, "Open"), (b"", True, "WEP"), (wpa, True, "WPA"), (rsn(2), True, "WPA2"),
                (rsn(2) + wpa, True, "WPA2"), (wpa + rsn(2), True, "WPA2"), (rsn(8), True, "WPA3"),
                (rsn(2, 8), True, "WPA2/WPA3"), (rsn(1), True, "Enterprise"), (rsn(18), True, "OWE")):
            self.assertEqual(airmodel.parse(beacon(elements, privacy)).security, name)

    def test_direction_of_data(self):
        up, down = airmodel.parse(data_up()), airmodel.parse(data_down())
        self.assertEqual((up.bssid, up.station, up.from_station), (AP, PHONE, True))
        self.assertEqual((down.bssid, down.station, down.from_station), (AP, PHONE, False))
        group = airmodel.parse(header(0x08, 0x42, BROADCAST, AP, AP))
        self.assertIsNone(group.station)

    def test_every_cut_and_random_bytes_are_safe(self):
        full = beacon(element(0, b"Lab") + rsn(2, 8) + element(61, b"\x08\x05"))
        for length in range(len(full)):
            frame = airmodel.parse(full[:length])
            self.assertEqual(frame is None, length < 36)
        for _ in range(3000):
            airmodel.parse(os.urandom(60))
            airmodel.parse(full[:36] + os.urandom(40))


class ModelTest(unittest.TestCase):
    def setUp(self):
        self.model = airmodel.Model()

    def test_networks_and_clients(self):
        named = beacon(element(0, b"Lab") + element(3, b"\x06") + rsn(2))
        self.model.frame(100, -50, 7, named)
        self.model.frame(101, -50, 7, beacon(element(0, b"") + element(3, b"\x06") + rsn(2)))
        self.model.frame(102, -40, 6, data_down())
        result = self.model.snapshot(105, 60)
        network, client = result["networks"][0], result["clients"][0]
        self.assertEqual((client["sent"], client["received"], client["bytes_heard"]), (0, 1, 6))
        self.assertEqual((network["ssid"], network["channel"], network["clients"], network["frames"],
                          network["age"]), ("Lab", 6, 1, 3, 3))
        self.assertEqual((client["network"], client["rssi"], client["randomized"]), ("Lab", None, True))
        self.model.frame(106, -40, 6, data_up())
        self.assertEqual(self.model.snapshot(106, 60)["clients"][0]["rssi"], -40)

    def test_full_table_drops_the_longest_silent(self):
        for i in range(airmodel.MAX_NETWORKS + 1):
            self.model.frame(100 + i, -50, 6, beacon(bssid=struct.pack(">HI", 0x0200, i)))
        rows = self.model.snapshot(700, 60)["networks"]
        self.assertEqual(len(rows), airmodel.MAX_NETWORKS)
        self.assertNotIn("02:00:00:00:00:00", [row["bssid"] for row in rows])

    def test_channel_rate_uses_the_time_listened(self):
        for channel, seconds in ((1, 0.5), (6, 2.0)):
            self.model.listened(100, channel, seconds)
            for _ in range(10):
                self.model.frame(100, -50, channel, beacon())
        rows = {row["channel"]: row for row in self.model.snapshot(101, 60)["channels"]}
        self.assertEqual((rows[1]["management"], rows[6]["management"]), (20, 5))
        self.assertIsNone(rows[2]["management"])

    def test_timeline(self):
        for second in (100, 100, 101, 103):
            self.model.frame(second + 0.5, -50, 6, beacon())
        timeline = self.model.snapshot(103.9, 60)["timeline"]
        self.assertEqual((timeline["step"], len(timeline["points"])), (1, 60))
        # Second 103 is still running, 102 was quiet, and before 100 there was no capture.
        # Each point is the average of up to 4 seconds.
        self.assertEqual(timeline["points"][-4:], [None, [2, 0, 0], [1.5, 0, 0], [1, 0, 0]])
        coarse = self.model.snapshot(103.9, 300)["timeline"]
        self.assertEqual((coarse["step"], coarse["points"][-1]), (5, [1, 0, 0]))

    def test_history_is_limited(self):
        for second in range(0, 2000, 10):
            self.model.frame(second, -50, 6, beacon())
        self.assertLessEqual(len(self.model._history), airmodel.HISTORY_SECONDS // 10 + 1)


class UsageTest(unittest.TestCase):
    def setUp(self):
        self.model = airmodel.Model()
        self.model.frame(100, -50, 6, beacon(element(3, b"\x06")))

    def usage(self):
        client = self.model.snapshot(101, 60)["clients"][0]
        return client["sent"], client["received"], client["bytes_heard"]

    def test_repeats_count_once(self):
        for frame in (qos_up(5), qos_up(5, retry=True), qos_up(6), qos_up(6, tid=3)):
            self.model.frame(100, -50, 6, frame)
        self.assertEqual(self.usage(), (3, 0, 300))

    def test_block_acks_reveal_frames_we_did_not_hear(self):
        self.model.frame(100, -50, 6, qos_up(10))
        self.model.frame(100, -50, 6, block_ack(PHONE, AP, 10, 0b1111))      # 10-13 arrived
        self.model.frame(100, -50, 6, block_ack(PHONE, AP, 10, 0b110111))    # and 14, 15
        self.assertEqual(self.usage(), (6, 0, 100))
        self.model.frame(100, -50, 6, block_ack(AP, PHONE, 200, (1 << 64) - 1))
        # The first one lists old frames too, so it counts as one.
        self.assertEqual(self.usage(), (6, 1, 100))
        self.model.frame(100, -50, 6, block_ack(AP, PHONE, 230, (1 << 64) - 1))
        self.assertEqual(self.usage(), (6, 31, 100))

    def test_numbers_start_again_after_4095(self):
        stream = airmodel.Stream()
        total = sum(stream.add([n & 0xFFF]) for n in range(4000, 4000 + 10_000))
        self.assertEqual(total, 10_000)

    def test_block_ack_between_strangers_is_ignored(self):
        self.model.frame(100, -50, 6, block_ack(PHONE, bytes.fromhex("020000000009"), 1, 1))
        self.assertEqual(self.model.snapshot(101, 60)["clients"], [])


class AirtimeTest(unittest.TestCase):
    def test_durations(self):
        # The first three were measured on the board, as the gap to the next frame.
        for length, rate, flags, us in ((16 + 4, 12, 0, 52), (26 + 4, 12, 0, 64), (383 + 4, 2, 0, 3288),
                                        (1500, 7, wiscope.HT, 224), (1500, 15, wiscope.HT | 2 | 4, 83.2)):
            self.assertAlmostEqual(airtime.airtime_us(length, rate, flags), us, delta=2)
        self.assertIsNone(airtime.airtime_us(100, 0, 0))

    def add(self, clock, start, data):
        return round(clock.add(start, len(data), 12, 0, airmodel.parse(data)))  # 6 Mbit/s

    def test_reservations_cover_what_we_cannot_hear(self):
        clock = airtime.ChannelClock()
        rts, cts = control(11, 1000, AP, PHONE), control(12, 930, PHONE)
        self.assertEqual(self.add(clock, 0, rts), 52)          # nobody has answered yet
        self.assertEqual(self.add(clock, 68, cts), 68 + 44 + 930 - 52)
        self.assertEqual(self.add(clock, 960, block_ack(PHONE, AP, 1, 1)), 0)  # inside of it
        self.assertEqual(self.add(clock, 5000, rts), 52)       # this one stays unanswered
        self.assertEqual(self.add(clock, 9000, rts), 52)

    def test_end_of_a_reservation(self):
        clock = airtime.ChannelClock()
        self.add(clock, 0, control(12, 1000, PHONE))
        self.assertLess(self.add(clock, 300, control(14, 0, BROADCAST, AP)), 0)

    def test_channel_share(self):
        model = airmodel.Model()
        model.listened(100, 6, 1)
        self.assertIsNone(model.snapshot(101, 60)["channels"][5]["busy"])  # no speeds: unknown
        for i in range(100):
            model.frame(100, -50, 6, beacon(), i * 5000, 2, 0)
        length = len(beacon()) + 4
        self.assertAlmostEqual(model.snapshot(101, 60)["channels"][5]["busy"],
                               100 * (192 + 8 * length) / 10_000, delta=0.1)


class HandshakeTest(unittest.TestCase):
    def play(self, *messages):
        model = airmodel.Model()
        for i, (number, counter, *nonce) in enumerate(messages):
            model.frame(100 + i / 100, -50, 6, eapol(number, counter, *nonce))
        shakes = model.snapshot(101, 60)["handshakes"]
        heard = [[m["count"] if m else 0 for m in a["messages"]] for a in shakes["attempts"]]
        return shakes, heard

    def test_complete(self):
        shakes, heard = self.play((1, 1), (2, 1), (3, 2), (4, 2))
        self.assertEqual((shakes["complete"], heard), (1, [[1, 1, 1, 1]]))
        attempt = shakes["attempts"][0]
        self.assertEqual((attempt["client"], attempt["bssid"]), (PHONE.hex(":"), AP.hex(":")))
        self.assertEqual([m["ms"] for m in attempt["messages"]], [0, 10, 20, 30])
        self.assertEqual(attempt["messages"][0]["nonce"], "11" * 8)
        self.assertIsNone(attempt["messages"][3]["nonce"])

    def test_times_come_from_the_board(self):
        model = airmodel.Model()
        model.frame(100, -50, 6, eapol(1, 1), 5_000_000, 12, 0)
        model.frame(100, -50, 6, eapol(2, 1), 5_012_000, 12, 0)  # arrived together
        attempt = model.snapshot(101, 60)["handshakes"]["attempts"][0]
        self.assertEqual([m["ms"] for m in attempt["messages"][:2]], [0, 12])

    def test_repeats_belong_to_the_same_attempt(self):
        shakes, heard = self.play((1, 1), (1, 2), (2, 1), (3, 3), (3, 4), (4, 4), (4, 4))
        self.assertEqual((shakes["complete"], heard), (1, [[2, 1, 2, 2]]))

    def test_missed_messages(self):
        for played, expected in (([(2, 1), (3, 2), (4, 2)], [0, 1, 1, 1]), ([(1, 1), (4, 2)], [1, 0, 0, 1]),
                                 ([(1, 1), (3, 2)], [1, 0, 1, 0])):
            shakes, heard = self.play(*played)
            self.assertEqual((shakes["complete"], heard), (0, [expected]))

    def test_a_new_attempt(self):
        new = b"\x22" * 32
        self.assertEqual(self.play((1, 1), (2, 1), (1, 1, new))[1], [[1, 0, 0, 0], [1, 1, 0, 0]])
        self.assertEqual(self.play((1, 1), (2, 1), (3, 2), (4, 2), (1, 1))[1],
                         [[1, 0, 0, 0], [1, 1, 1, 1]])
        self.assertEqual(self.play((1, 5), (2, 9))[1], [[0, 1, 0, 0], [1, 0, 0, 0]])

    def test_encrypted_or_cut_frames(self):
        self.assertIsNone(airmodel.parse(eapol(1, 1)[:-1]).handshake)
        secret = bytearray(eapol(1, 1))
        secret[1] |= 0x40
        self.assertIsNone(airmodel.parse(bytes(secret)).handshake)


class MakersTest(unittest.TestCase):
    def test_the_most_exact_prefix_wins(self):
        known = makers.Makers(makers.parse_list([
            "00:1B:C5         \tIEEERegistra\tIEEE Registration Authority",
            "00:1B:C5:00:10/36\tOpenRB\tOpenRB.com", "not a line", "02:AA:AA\tX\tX"]))
        self.assertEqual(known.name(bytes.fromhex("001bc5001fff")), "OpenRB.com")
        self.assertEqual(known.name(bytes.fromhex("001bc5ffffff")), "IEEE Registration Authority")
        self.assertIsNone(known.name(bytes.fromhex("001bc6000000")))
        self.assertIsNone(known.name(AP))  # made up by software

    def test_bluetooth_names(self):
        names = makers.BluetoothNames(makers.parse_values([
            "V\tbtcommon.eir_ad.entry.company_id\t76\tApple, Inc.",
            "V\tbtcommon.eir_ad.entry.uuid_16\t0x180f\tBattery Service",
            "V\tbtcommon.eir_ad.entry.appearance\t0\tUnknown",
            "V\tbtcommon.eir_ad.entry.appearance\t192\tGeneric Watch",
            "V\tbtcommon.eir_ad.entry.appearance\t193\tSports Watch",
            "V\tbthci_cmd.company_id\t77\tWrong table", "R\tbtcommon\t1", "", "V\ta\tb\tc",
            "V\tbtcommon.eir_ad.entry.company_id\tx\tNot a number"]))
        self.assertEqual((names.company(76), names.company(77)), ("Apple, Inc.", None))
        self.assertEqual(names.service(0x180F), "Battery Service")
        self.assertEqual([names.appearance(n) for n in (0, 192, 193, 199, 5000)],
                         [None, "Generic Watch", "Sports Watch", "Generic Watch", None])
        self.assertFalse(makers.BluetoothNames().available)

    def test_bluetooth_names_are_loaded_once_and_only_if_needed(self):
        class Names:
            asked = 0

            def load(self):
                self.asked += 1
        names = Names()
        board = dashboard.Board(airmodel.Model(), wiscope.Capture(), None,
                                bluetooth=dashboard.BleModel(names=names))
        self.assertEqual(names.asked, 0)
        board.listen_to("ble")
        self.assertEqual(names.asked, 1)
        with unittest.mock.patch.object(makers.threading, "Thread") as thread:
            real = makers.BluetoothNames()
            real.load()
            real.load()
        self.assertEqual(thread.call_count, 1)


class FakePort:
    """Answers "stream" with a hello, one frame and a report, like the board."""

    def __init__(self, written):
        self.written = written
        self.out = b""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    @property
    def in_waiting(self):
        return len(self.out)

    def write(self, data):
        self.written.append(data)
        if b"stream" in data:
            stats = packet(wiscope.STATS, 2, wiscope.STATS_BODY.pack(1, 0, 6, 0, 0))
            self.out += hello(0) + frame_packet(1, data=beacon(element(0, b"Lab"))) + stats
            if b"ble" in data:
                self.out += packet(wiscope.ADVERT, 3, ADVERT)
        if b"spectrum on" in data:
            self.out += packet(wiscope.SPECTRUM, 3, wiscope.SPECTRUM_HEADER.pack(0, 50) +
                               struct.pack("<84H", 0, 25, 50, *[0] * 81))
        if b"sdr" in data:
            gain = int(data.split(b"sdr ")[1].split()[0])
            self.out += packet(wiscope.SDR, 3, wiscope.SDR_HEADER.pack(0, 2402000, 156250, gain, 9, 0) +
                               bytes([120] * 512 + [100] * 512))

    def read(self, size):
        if not self.out:
            time.sleep(0.01)
        data, self.out = self.out[:size], self.out[size:]
        return data


def wait_for(condition):
    end = time.monotonic() + 5
    while not condition():
        if time.monotonic() > end:
            raise AssertionError("timed out")
        time.sleep(0.01)


class BoardTest(unittest.TestCase):
    def test_reads_tunes_and_finds_the_board_again(self):
        written, attempts = [], []

        def open_port():
            attempts.append(1)
            if len(attempts) == 1:
                raise OSError("no board")
            return FakePort(written)
        board = dashboard.Board(airmodel.Model(), wiscope.Capture(), open_port, channel=6)
        board.start()
        try:
            wait_for(lambda: board.message == "no board")
            wait_for(lambda: board.state == "live" and board.capture.channel == 6)
            self.assertEqual(written[0], b"channel 6\nspectrum off\nstream\n")
            self.assertEqual(board.model.snapshot(time.time(), 60)["networks"][0]["ssid"], "Lab")
            board.tune(None)
            wait_for(lambda: written[-1] == b"hop\n")
        finally:
            board.stop()
        self.assertEqual(written[-1], b"text\n")

    def test_listens_to_bluetooth(self):
        written = []
        board = dashboard.Board(airmodel.Model(), wiscope.Capture(), lambda: FakePort(written),
                                channel=6, listen="ble")
        board.start()
        try:
            wait_for(lambda: board.capture.adverts)
            wait_for(lambda: dashboard.state(board, board.model, 60)["bluetooth"]["devices"])
            board.tune(None)  # must not end Bluetooth
            wait_for(lambda: written[-1] == b"hop\nble\n")
            board.listen_to("both")
            wait_for(lambda: written[-1] == b"hop\nboth\n")
            board.listen_to("wifi")
            wait_for(lambda: written[-1] == b"hop\n")
        finally:
            board.stop()
        self.assertEqual(written[0], b"channel 6\nble\nspectrum off\nstream\n")
        now = dashboard.state(board, board.model, 60)
        device = now["bluetooth"]["devices"][0]
        self.assertEqual((device["name"], device["address"]), ("WiScope", "c0:01:02:03:04:05"))
        self.assertEqual((now["totals"]["adverts"], now["tuning"]["listen"]), (1, "wifi"))


    def test_measures_the_spectrum(self):
        written = []
        board = dashboard.Board(airmodel.Model(), wiscope.Capture(), lambda: FakePort(written),
                                measuring=True)
        busy = lambda: dashboard.state(board, board.model, 60)["spectrum"]["busy"]
        board.start()
        try:
            wait_for(busy)
            self.assertEqual(written[0], b"hop\nspectrum on\nstream\n")
            self.assertEqual((busy()[:4], len(busy())), ([0, 50, 100, 0], 84))
            board.measure(False)  # must not touch the other radio
            wait_for(lambda: written[-1] == b"spectrum off\n")
            board.measure(True)
            wait_for(lambda: written[-1] == b"spectrum on\n")
        finally:
            board.stop()
        self.assertEqual(written[-1], b"spectrum off\ntext\n")


    def test_works_as_a_receiver(self):
        written = []
        board = dashboard.Board(airmodel.Model(), wiscope.Capture(), lambda: FakePort(written),
                                channel=6, listen="sdr")
        gain = lambda: board.receiver.snapshot(time.time())["gain"]
        board.start()
        try:
            wait_for(lambda: gain() == 20)
            self.assertEqual(written[0], b"sdr 20\nspectrum off\nstream\n")
            row = board.receiver.snapshot(time.time())["rows"][0]
            self.assertEqual((row["average"], row["strongest"]), ([-60] * 512, [-50] * 512))
            board.gain = 5
            wait_for(lambda: gain() == 5)
            self.assertEqual(written[-1], b"sdr 5\n")
            board.listen_to("wifi")  # and back to the channel from before
            wait_for(lambda: written[-1] == b"channel 6\n")
            board.gain = 7  # nothing to do for the radio now
            time.sleep(0.05)
            self.assertEqual(written[-1], b"channel 6\n")
        finally:
            board.stop()


class ReplayTest(unittest.TestCase):
    def test_reads_what_wiscope_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.pcap")
            with open(path, "wb") as file:
                file.write(wiscope.pcap_header())
                file.write(wiscope.pcap_record(5_250_000, 1, -42, 13, beacon()))
                file.write(wiscope.pcap_record(5_500_000, 9, -40, 1, beacon(), 7, 7))
                file.write(wiscope.pcap_record(6_000_000, 2, -43, 1, beacon())[:-5])  # cut off
            self.assertEqual(list(dashboard.read_pcap(path)), [(5.25, -42, 13, beacon(), 1, 0, 0),
                                                                 (5.5, -40, 1, beacon(), 9, 7, 7)])
            with open(path, "wb") as file:
                file.write(b"something else entirely, and long")
            with self.assertRaises(SystemExit):
                list(dashboard.read_pcap(path))

    def test_bluetooth_file(self):
        sender = (3, 1, bytes.fromhex("c00102030405"))
        name = b"\x04\x09Lab"
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a-ble.pcap")
            with open(path, "wb") as file:
                file.write(wiscope.ble_pcap_header())
                file.write(wiscope.ble_pcap_record(5_250_000, -70, *sender, name))
                other = wiscope.ble_pcap_record(5_260_000, -1, *sender, name)
                for damage in ((20, 0x0E), (22, 0x3E), (23, 0x0D), (24, 2), (33, 9)):  # not one advertisement
                    file.write(other[:damage[0]] + bytes([damage[1]]) + other[damage[0] + 1:])
                file.write(struct.pack("<IIII", 5, 0, 3, 3) + b"abc")
                file.write(wiscope.ble_pcap_record(5_300_000, 127, *sender, b""))
                file.write(wiscope.ble_pcap_record(5_400_000, -70, *sender, name)[:-2])  # cut off
            self.assertEqual(list(dashboard.read_ble_pcap(path)),
                             [(5.25, -70, *sender, name), (5.3, 127, *sender, b"")])
            replay = dashboard.Replay(airmodel.Model(), wiscope.Capture(), path)
            replay.start()
            wait_for(lambda: replay.state == "ended")
            now = dashboard.state(replay, replay.model, 60)
            device = now["bluetooth"]["devices"][0]
            self.assertEqual((device["name"], device["adverts"], device["rssi"]), ("Lab", 2, -70))
            self.assertEqual((now["tuning"]["listen"], now["tuning"]["available"]), ("ble", False))
            self.assertEqual((now["totals"]["adverts"], now["totals"]["frames"]), (2, 0))

    def test_plays_at_the_original_speed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.pcap")
            with open(path, "wb") as file:
                file.write(wiscope.pcap_header())
                for when in (5_000_000, 5_300_000):
                    file.write(wiscope.pcap_record(when, 1, -42, 6, beacon(element(0, b"Lab"))))
            replay = dashboard.Replay(airmodel.Model(), wiscope.Capture(), path)
            started = time.monotonic()
            replay.start()
            wait_for(lambda: replay.state == "ended")
            self.assertGreater(time.monotonic() - started, 0.25)
            now = dashboard.state(replay, replay.model, 60)
            self.assertEqual((now["totals"]["frames"], now["tuning"]["listen"]), (2, "wifi"))
            self.assertEqual(now["networks"][0]["ssid"], "Lab")


    def write_spectrum(self, folder, *seconds, name="a-spectrum.csv", end=b""):
        path = os.path.join(folder, name)
        with open(path, "wb") as file:
            file.write(wiscope.spectrum_header())
            for second in seconds:
                file.write(wiscope.spectrum_row(round(second * 1e6), 50, [0, 25] + [0] * 82))
            file.write(end)
        return path

    def test_spectrum_file(self):
        good = (50, [0, 25] + [0] * 82)
        row = wiscope.spectrum_row(8_000_000, *good)
        with tempfile.TemporaryDirectory() as folder:
            for end in (b"", row[:-1], row[:-9], row.replace(b"50", b"0", 1), row.replace(b"25", b"51"),
                        row.replace(b"25", b"-1"), row.replace(b"1970", b"yes"), b"\xff\n", b"\n"):
                path = self.write_spectrum(folder, 5.25, 1_700_000_000.123, end=end)
                self.assertEqual(list(dashboard.read_spectrum(path)),
                                 [(5.25, *good), (1_700_000_000.123, *good)], end)
            with open(path, "wb") as file:
                file.write(b"time,something else\n")
            with self.assertRaises(SystemExit):
                list(dashboard.read_spectrum(path))

    def test_plays_a_spectrum_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            replay = dashboard.Replay(airmodel.Model(), wiscope.Capture(),
                                      self.write_spectrum(folder, 5, 5.2))
            replay.start()
            wait_for(lambda: replay.state == "ended")
        now = dashboard.state(replay, replay.model, 60)
        self.assertEqual((now["tuning"]["listen"], now["tuning"]["spectrum"]), (None, True))
        self.assertEqual((now["spectrum"]["busy"][:3], replay.capture.measurements), ([0, 50, 0], 2))

    def test_plays_the_spectrum_with_the_capture_it_belongs_to(self):
        frame = lambda when: wiscope.pcap_record(round(when * 1e6), 1, -42, 6, beacon())
        advert = lambda when: wiscope.ble_pcap_record(round(when * 1e6), -70, 3, 1, AP, b"")
        for name, start, record, count in (("a.pcap", wiscope.pcap_header(), frame, "frames"),
                                           ("a-ble.pcap", wiscope.ble_pcap_header(), advert, "adverts")):
            # The second one is from the day before, and the third one from the day after.
            for times, played in (((4.9, 5.1, 5.2, 9), 2), ((-86400, -86399), 0), ((86400,), 0)):
                with tempfile.TemporaryDirectory() as folder:
                    path = os.path.join(folder, name)
                    with open(path, "wb") as file:
                        file.write(start + record(100_005) + record(100_005.3))
                    self.write_spectrum(folder, *(100_000 + time for time in times))
                    replay = dashboard.Replay(airmodel.Model(), wiscope.Capture(), path)
                    replay.start()
                    wait_for(lambda: replay.state == "ended")
                self.assertEqual((getattr(replay.capture, count), replay.capture.measurements,
                                  replay.measuring), (2, played, played > 0))

    def test_ignores_a_strange_file_next_to_the_capture(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.pcap")
            with open(path, "wb") as file:
                file.write(wiscope.pcap_header() + wiscope.pcap_record(5_000_000, 1, -42, 6, beacon()))
            with open(os.path.join(folder, "a-spectrum.csv"), "wb") as file:
                file.write(b"my own notes")
            replay = dashboard.Replay(airmodel.Model(), wiscope.Capture(), path)
            replay.start()
            wait_for(lambda: replay.state == "ended")
        self.assertEqual((replay.capture.frames, replay.measuring), (1, False))


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.source = dashboard.Board(airmodel.Model(), wiscope.Capture(), None)
        self.server = dashboard.Server(0, self.source)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def ask(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        connection.request(method, path, body, headers or {})
        response = connection.getresponse()
        content = response.read()
        connection.close()
        return response.status, content

    def test_pages_and_state(self):
        for path in dashboard.PAGES:
            self.assertEqual(self.ask("GET", path)[0], 200)
        status, body = self.ask("GET", "/api/state?seconds=300")
        self.assertEqual((status, json.loads(body)["timeline"]["step"]), (200, 5))
        self.assertEqual(self.ask("GET", "/api/state?seconds=7")[0], 400)
        for path in ("/dashboard.py", "/../wiscope.py", "/%2e%2e/wiscope.py"):
            self.assertEqual(self.ask("GET", path)[0], 404)

    def test_report(self):
        self.source.model.frame(100, -50, 6, beacon(element(0, b"Janes Home")))
        for wanted, found in (("1", 1), ("9", None), ("x", None), ("", None)):
            status, body = self.ask("GET", f"/api/report?seconds=300&network={wanted}")
            answer = json.loads(body)
            self.assertEqual((status, answer["network"]), (200, found))
            self.assertIn("Janes Home", json.dumps(answer["shown"]))
            self.assertNotIn("Janes Home", json.dumps(answer["hidden"]))
        self.assertNotIn(b"Janes Home", self.ask("GET", "/api/state?seconds=60&hide=1")[1])

    def test_tuning(self):
        kind = {"Content-Type": "application/json"}
        self.assertEqual(self.ask("POST", "/api/channel", '{"channel": 6}', kind)[0], 200)
        self.assertEqual(self.source.locked, 6)
        for body in ('{"channel": 14}', '{"channel": true}', '{"channel": "6"}', "[]", "nonsense", ""):
            self.assertEqual(self.ask("POST", "/api/channel", body, kind)[0], 400, body)
        self.assertEqual(self.source.locked, 6)
        self.assertEqual(self.ask("POST", "/api/channel", '{"channel": null}', kind)[0], 200)
        self.assertIsNone(self.source.locked)

    def test_choosing_what_to_listen_to(self):
        kind = {"Content-Type": "application/json"}
        self.assertEqual(self.ask("POST", "/api/channel", '{"channel": 6}', kind)[0], 200)
        for wanted in ("ble", "both", "sdr", "wifi", "ble"):
            status, body = self.ask("POST", "/api/listen", json.dumps({"listen": wanted}), kind)
            self.assertEqual((status, json.loads(body)), (200, {"listen": wanted}))
            now = json.loads(self.ask("GET", "/api/state?seconds=60")[1])["tuning"]
            self.assertEqual((now["listen"], now["locked"]), (wanted, 6))
        for body in ('{"listen": "nfc"}', '{"listen": null}', '{"listen": []}', '{"channel": 6}', "x"):
            self.assertEqual(self.ask("POST", "/api/listen", body, kind)[0], 400, body)
        self.assertEqual(self.ask("POST", "/api/other", '{"other": 1}', kind)[0], 404)
        self.assertEqual(self.source.listen, "ble")
        self.source.can_tune = False  # like a replay
        for path, body in (("listen", '{"listen": "wifi"}'), ("channel", '{"channel": 1}'),
                           ("spectrum", '{"spectrum": true}'), ("gain", '{"gain": 5}')):
            self.assertEqual(self.ask("POST", f"/api/{path}", body, kind)[0], 409)

    def test_switching_the_spectrum(self):
        kind = {"Content-Type": "application/json"}
        for wanted in (True, False, True):
            status, body = self.ask("POST", "/api/spectrum", json.dumps({"spectrum": wanted}), kind)
            self.assertEqual((status, json.loads(body)), (200, {"spectrum": wanted}))
            now = json.loads(self.ask("GET", "/api/state?seconds=60")[1])
            self.assertEqual(now["tuning"]["spectrum"], wanted)
        for body in ('{"spectrum": 1}', '{"spectrum": "on"}', '{"spectrum": null}', "{}", "x"):
            self.assertEqual(self.ask("POST", "/api/spectrum", body, kind)[0], 400, body)
        self.assertTrue(self.source.measuring)

    def test_receiver(self):
        kind = {"Content-Type": "application/json"}
        self.assertEqual(self.ask("POST", "/api/gain", '{"gain": 0}', kind)[0], 200)
        for body in ('{"gain": 77}', '{"gain": -1}', '{"gain": true}', '{"gain": 2.0}',
                     '{"gain": null}', "{}", "x"):
            self.assertEqual(self.ask("POST", "/api/gain", body, kind)[0], 400, body)
        self.assertEqual(self.source.gain, 0)
        for when in (100, 101):
            self.source.receiver.report(when, {
                "first_mhz": 2402.0, "step_mhz": 0.15625, "gain": 0, "looks": 9, "clipped": 0,
                "average": [-60.5], "strongest": [-50.0]})
        for query, rows in (("", 2), ("?after=0", 2), ("?after=100", 1), ("?after=101.0", 0)):
            status, body = self.ask("GET", f"/api/sdr{query}")
            self.assertEqual((status, len(json.loads(body)["rows"])), (200, rows), query)
        for query in ("x", "nan", "inf"):
            self.assertEqual(self.ask("GET", f"/api/sdr?after={query}")[0], 400, query)

    def test_opening_wireshark(self):
        kind = {"Content-Type": "application/json"}
        ask = lambda body='{"wireshark": true}': self.ask("POST", "/api/wireshark", body, kind)
        with (unittest.mock.patch.object(wiscope, "find_wireshark", return_value="shark"),
              unittest.mock.patch.object(wiscope, "open_wireshark") as opened):
            opened.side_effect = lambda *_: io.BytesIO()
            for body in ('{"wireshark": false}', '{"wireshark": 1}', "{}", "x"):
                self.assertEqual(ask(body)[0], 400, body)
            opened.assert_not_called()
            # A window for each kind of data, and never a second one for the same.
            for listen, new, windows in (("wifi", True, 1), ("wifi", False, 1), ("both", True, 2),
                                         ("ble", False, 2)):
                self.source.listen = listen
                status, body = ask()
                self.assertEqual((status, json.loads(body)), (200, {"opened": new}))
                self.assertEqual(opened.call_count, windows)
            self.source.capture.wifi.viewer.open = False  # somebody closed it
            self.source.listen = "wifi"
            self.assertEqual(json.loads(ask()[1]), {"opened": True})
            for listen in ("sdr", None):  # None: a replay of the spectrum alone
                self.source.listen = listen
                self.assertEqual(ask()[0], 409)
            self.source.listen = "ble"
            self.source.capture.ble.viewer = None
            opened.side_effect = OSError("no")
            self.assertEqual(ask()[0], 500)
        with unittest.mock.patch.object(wiscope, "find_wireshark", side_effect=SystemExit("no")):
            self.assertEqual(ask()[0], 404)

    def test_a_replay_opens_its_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.pcap")
            with open(path, "wb") as file:
                file.write(wiscope.pcap_header())
            replay = dashboard.Replay(airmodel.Model(), wiscope.Capture(), path)
        with unittest.mock.patch.object(wiscope.subprocess, "Popen") as started:
            self.assertTrue(replay.show_wireshark("shark"))
        self.assertEqual(started.call_args[0][0], ["shark", "-r", path])

    def test_other_web_sites_are_refused(self):
        self.assertEqual(self.ask("GET", "/api/state", headers={"Host": "evil.example"})[0], 403)
        plain = {"Content-Type": "text/plain"}  # what a form on another site could send
        self.assertEqual(self.ask("POST", "/api/channel", '{"channel": 6}', plain)[0], 415)
        self.assertIsNone(self.source.locked)
        with unittest.mock.patch.object(wiscope, "open_wireshark") as opened:
            self.assertEqual(self.ask("POST", "/api/wireshark", '{"wireshark": true}', plain)[0], 415)
            opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
