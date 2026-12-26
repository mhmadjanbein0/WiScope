"""Tests for Bluetooth LE: python -m unittest discover tools"""
import json
import random
import unittest

import blemodel
import makers

STATIC = bytes.fromhex("c00102030405")
PUBLIC = bytes.fromhex("a4bbcc000001")
FLAGS = b"\x02\x01\x06"
IBEACON = FLAGS + bytes.fromhex("1aff4c000215e2c56db5dffb48d2b060d0f5a71096e000010203c5")
NAMES = makers.BluetoothNames({"company_id": {0x4C: "Apple, Inc.", 0x75: "Samsung", 6: "Microsoft"},
                               "uuid_16": {0x180D: "Heart Rate"},
                               "appearance": {192: "Generic Watch"}})


def part(kind, body):
    return bytes([len(body) + 1, kind]) + body


def eddystone(body):
    return FLAGS + b"\x03\x03\xaa\xfe" + part(0x16, b"\xaa\xfe" + body)


class ParseTest(unittest.TestCase):
    def test_name_power_appearance_and_services(self):
        advert = blemodel.parse(FLAGS + part(0x09, "Café".encode()) + part(0x0A, b"\xf4") +
                                part(0x19, b"\xc1\x00") + part(0x03, b"\x0d\x18\x0f\x18"))
        self.assertEqual((advert.name, advert.tx_power, advert.appearance, advert.services),
                         ("Café", -12, 193, [0x180D, 0x180F]))

    def test_the_full_name_wins(self):
        short, full = part(0x08, b"Wi"), part(0x09, b"WiScope")
        for data in (short + full, full + short):
            self.assertEqual(blemodel.parse(data).name, "WiScope")

    def test_names_cannot_disguise_themselves(self):
        name = blemodel.parse(part(0x09, "a\u202eb\n".encode() + b"\xff")).name
        self.assertEqual(name, "a\ufffdb\ufffd\ufffd")
        self.assertIsNone(blemodel.parse(part(0x09, b"\0\0")).name)

    def test_ibeacon(self):
        advert = blemodel.parse(IBEACON)
        self.assertEqual((advert.format, advert.beacon), ("iBeacon", {
            "uuid": "e2c56db5-dffb-48d2-b060-d0f5a71096e0", "major": 1, "minor": 0x0203}))
        self.assertIsNone(advert.company)  # Apple's number, but anybody can make one

    def test_other_formats(self):
        alt = part(0xFF, b"\x18\x01\xbe\xac" + b"\x01" * 22)
        self.assertEqual((blemodel.parse(alt).format, blemodel.parse(alt).company),
                         ("AltBeacon", 0x0118))
        self.assertEqual(blemodel.parse(part(0x16, b"\x2c\xfe\x01\x02\x03")).format, "Fast Pair")
        swift, windows = (blemodel.parse(part(0xFF, b"\x06\x00" + rest))
                          for rest in (b"\x03\x00\x80", b"\x01\x09\x20"))
        self.assertEqual((swift.format, swift.company), ("Swift Pair", None))
        self.assertEqual((windows.format, windows.company), (None, 6))

    def test_eddystone(self):
        for body, beacon in ((b"\x10\xeb\x01example\x00a", {"url": "https://www.example.com/a"}),
                             (b"\x10\xeb\x03example\x07", {"url": "https://example.com"}),
                             (b"\x10\xeb\x03bad\x20", None), (b"\x10\xeb\x04x", None),
                             (b"\x00\xeb" + bytes(range(16)), {"namespace": "00010203040506070809",
                                                              "instance": "0a0b0c0d0e0f"}),
                             (b"\x20\x00\x0b\xb8\xfe\x80" + b"\0" * 8,
                              {"battery_mv": 3000, "temperature_c": -1.5}),
                             (b"\x20\x00\x00\x00\x80\x00" + b"\0" * 8,
                              {"battery_mv": None, "temperature_c": None})):
            advert = blemodel.parse(eddystone(body))
            self.assertEqual((advert.format, advert.beacon, advert.services),
                             ("Eddystone", beacon, [0xFEAA]))

    def test_damaged_data(self):
        self.assertEqual(blemodel.parse(part(0x09, b"ok") + b"\x09\x09cut").name, "ok")
        self.assertIsNone(blemodel.parse(b"\0" + part(0x09, b"after the end")).name)
        for i in range(len(IBEACON)):
            self.assertIsNone(blemodel.parse(IBEACON[:i]).format)
        dice = random.Random(1)
        model = blemodel.BleModel(names=NAMES)
        kinds = (0x02, 0x03, 0x08, 0x09, 0x0A, 0x16, 0x19, 0xFF)
        starts = (b"", b"\x4c\x00\x02\x15", b"\xaa\xfe\x00", b"\xaa\xfe\x10", b"\xaa\xfe\x20\x00")
        for _ in range(5000):
            body = dice.choice(starts) + dice.randbytes(dice.randrange(28))
            data = bytes([dice.choice((len(body) + 1, dice.randrange(40))), dice.choice(kinds)]) + body
            model.advert(100, -50, 0, 1, dice.randbytes(1) + STATIC[1:], data)
        json.dumps(model.snapshot(101, 60))

    def test_address_types(self):
        self.assertEqual([blemodel.address_type(bytes([first]) + bytes(5), True)
                          for first in (0xC0, 0x7F, 0x00, 0x80)],
                         ["static", "resolvable", "non-resolvable", "unknown"])
        self.assertEqual(blemodel.address_type(STATIC, False), "public")


class ModelTest(unittest.TestCase):
    def setUp(self):
        self.model = blemodel.BleModel(makers.Makers({24: {0xA4BBCC: "Acme"}}), NAMES)

    def hear(self, data=b"", now=100, rssi=-50, address=STATIC, is_random=1, kind=3):
        self.model.advert(now, rssi, kind, is_random, address, data)

    def rows(self, now=101, seconds=60):
        return self.model.snapshot(now, seconds)["devices"]

    def test_a_device_says_things_one_after_another(self):
        self.hear(part(0xFF, b"\x75\x00\x01"), kind=0)
        self.hear(part(0x09, b"Watch") + part(0x19, b"\xc1\x00"))
        self.hear(part(0x08, b"Wa"))
        self.hear(b"")
        row, = self.rows()
        self.assertEqual((row["name"], row["company"], row["company_id"], row["type"]),
                         ("Watch", "Samsung", 0x75, "Generic Watch"))
        self.assertEqual((row["adverts"], row["connectable"], row["address_type"]),
                         (4, True, "static"))

    def test_a_beacon_that_takes_turns(self):
        self.hear(eddystone(b"\x10\xeb\x03a\x07"))
        self.hear(eddystone(b"\x20\x00\x0b\xb8\x19\x00" + b"\0" * 8))
        row, = self.rows()
        self.assertEqual(row["beacon"], {"url": "https://a.com", "battery_mv": 3000,
                                         "temperature_c": 25.0})
        self.hear(IBEACON)
        self.assertEqual(set(self.rows()[0]["beacon"]), {"uuid", "major", "minor"})

    def test_type(self):
        for data, expected in ((IBEACON, "Beacon"), (part(0x03, b"\x0d\x18"), "Heart rate monitor"),
                               (part(0x03, b"\x0f\x18"), None), (part(0x19, b"\0\0"), None)):
            self.setUp()
            self.hear(data)
            self.assertEqual(self.rows()[0]["type"], expected)

    def test_only_a_public_address_names_the_maker(self):
        self.hear(address=PUBLIC, is_random=0)
        self.hear(address=PUBLIC, is_random=1)  # the same digits, another device
        self.assertEqual([(d["number"], d["company"]) for d in self.rows()], [(1, "Acme"), (2, None)])

    def test_without_wireshark(self):
        self.model = blemodel.BleModel()
        self.hear(part(0xFF, b"\x75\x00\x01") + part(0x03, b"\x0d\x18"))
        snapshot = self.model.snapshot(101, 60)
        row, = snapshot["devices"]
        self.assertFalse(snapshot["knows_names"])
        self.assertEqual((row["company"], row["company_id"], row["services"]),
                         (None, 0x75, [{"uuid": "180d", "name": None}]))

    def test_signal_and_rate(self):
        for now, rssi in ((100, -40), (100, -60), (101, blemodel.UNKNOWN_RSSI), (110, -80)):
            self.hear(now=now, rssi=rssi)
        snapshot = self.model.snapshot(111, 60)
        signal = snapshot["devices"][0]["signal"]
        self.assertEqual((len(signal), signal[-1], signal[-10], signal[-60]), (60, -80, -50, None))
        self.assertEqual((snapshot["rate"], snapshot["step"]), (0.2, 1))
        self.setUp()
        self.hear(rssi=blemodel.UNKNOWN_RSSI)
        self.assertIsNone(self.rows()[0]["rssi"])

    def test_silent_devices_leave_the_list(self):
        self.hear(now=100)
        self.hear(now=200, address=PUBLIC)
        self.assertEqual([d["number"] for d in self.rows(200, 60)], [2])
        self.assertEqual([d["number"] for d in self.rows(200, 300)], [1, 2])
        self.hear(now=200 + blemodel.HISTORY_SECONDS, address=PUBLIC)
        self.assertEqual(len(self.model._history), 2)

    def test_a_crowd_does_not_fill_the_memory(self):
        for i in range(blemodel.MAX_DEVICES + 5):
            self.hear(now=100 + i / 1000, address=b"\xc0" + i.to_bytes(5, "big"))
        self.assertEqual(len(self.rows(102)), blemodel.MAX_DEVICES)


if __name__ == "__main__":
    unittest.main()
