"""Tests for the security check and the event log: python -m unittest discover tools"""
import json
import struct
import unittest

import airmodel
import report
import security
from test_dashboard import AP, BROADCAST, PHONE, beacon, element, header, rsn

AP2 = bytes.fromhex("02aaaaaaaa02")
WPS = element(221, b"\x00\x50\xf2\x04\x10\x44\x00\x01\x02")
WPA = element(221, b"\x00\x50\xf2\x01")


def rsn_with(capabilities, *akms):
    plain = rsn(*akms)[2:]
    return element(48, plain + struct.pack("<H", capabilities))


def announce(channel=6, name=b"Lab", security=rsn(2), bssid=AP, extra=b""):
    return beacon(element(0, name) + element(3, bytes([channel])) + security + extra,
                  bool(security), bssid)


def goodbye(sender, receiver, number=0, reason=7, bssid=AP, retry=False, kind=0xC0):
    head = header(kind, 0x08 if retry else 0, receiver, sender, bssid)
    return head[:22] + struct.pack("<HH", number << 4, reason)


class CheckTest(unittest.TestCase):
    def read(self, data):
        frame = airmodel.parse(data)
        return frame.security, frame.wps, frame.pmf, frame.old_wpa

    def test_announcements(self):
        for extra, expected in ((rsn(2), ("WPA2", False, "off", False)),
                                (rsn_with(0x80, 2, 8) + WPS, ("WPA2/WPA3", True, "optional", False)),
                                (rsn_with(0xC0, 8), ("WPA3", False, "required", False)),
                                (WPA + rsn_with(0, 2), ("WPA2", False, "off", True)),
                                (rsn(2) + WPA, ("WPA2", False, "off", True)),
                                (WPA + WPS, ("WPA", True, None, False)),
                                (element(48, b"\x01\0"), ("WPA2", False, "off", False))):
            self.assertEqual(self.read(beacon(extra)), expected)
        self.assertEqual(self.read(beacon(b"", False)), ("Open", False, None, False))

    def goods(self, *data):
        model = airmodel.Model()
        model.frame(100, -50, 6, announce(security=data[0], extra=b"".join(data[1:])))
        return [c["good"] for c in security.check(model.snapshot(101, 60)["networks"][0])]

    def test_verdicts(self):
        self.assertEqual(self.goods(rsn(2)), [True, True, False])
        self.assertEqual(self.goods(rsn(2), WPA, WPS), [True, False, False, False])
        self.assertEqual(self.goods(rsn_with(0xC0, 8)), [True, True, True])
        self.assertEqual(self.goods(b""), [False, True])  # nothing about PMF: it is worse anyway


class EventTest(unittest.TestCase):
    def setUp(self):
        self.model = airmodel.Model()

    def play(self, start, seconds, *frames, channel=6, rssi=-50, listen=True):
        """Ten rounds per second, as beacons come."""
        for i in range(round(seconds * 10)):
            now = start + i / 10
            if listen:
                self.model.listened(now, channel, 0.1)
            for data in frames:
                self.model.frame(now, rssi, channel, data)
        return start + seconds

    def events(self, now=1000):
        return self.model.snapshot(now, 60)["events"]

    def kinds(self):
        return [(e["kind"], e["network"], e["old"], e["new"]) for e in reversed(self.events())]

    def test_new_gone_and_back(self):
        now = self.play(100, 10, announce())
        self.assertEqual(self.events(), [])  # it was there when we began
        other = announce(name=b"Cafe", bssid=AP2)
        now = self.play(now, 10, announce(), other)
        now = self.play(now, 19, announce())
        self.assertEqual(self.kinds(), [("new", "Cafe", None, 6)])
        now = self.play(now, 5, announce())
        self.play(now, 5, announce(), other)
        self.assertEqual(self.kinds(), [("new", "Cafe", None, 6), ("gone", "Cafe", 6, None),
                                        ("back", "Cafe", None, 6)])

    def test_silence_counts_only_while_listening_there(self):
        now = self.play(100, 10, announce())
        now = self.play(now, 60, announce(11, b"Other", bssid=AP2), channel=11)
        self.assertEqual(self.events(), [])
        self.play(now, 60, listen=False)  # the board is away
        self.assertEqual(self.events(), [])

    def test_weak_networks_come_and_go_quietly(self):
        now = self.play(100, 10)
        now = self.play(now, 10, announce(), rssi=-88)
        self.play(now, 60)
        self.assertEqual(self.events(), [])

    def test_changes(self):
        now = self.play(100, 5, announce())
        now = self.play(now, 0.2, announce(11, b"X", b"", extra=WPS))  # two are not enough
        now = self.play(now, 5, announce())
        self.assertEqual(self.events(), [])
        self.play(now, 1, announce(11, b"Lab 2", b"", extra=WPS))
        self.assertEqual(self.kinds(), [("channel", "Lab 2", 6, 11), ("name", "Lab", "Lab", "Lab 2"),
                                        ("security", "Lab 2", "WPA2", "Open"),
                                        ("wps", "Lab 2", False, True)])
        self.assertEqual([e["good"] for e in reversed(self.events())], [None, None, False, False])

    def test_a_device_leaves(self):
        self.play(100, 1, announce())
        for number, retry in ((1, False), (1, True), (2, False)):
            self.model.frame(110, -50, 6, goodbye(PHONE, AP, number, 8, retry=retry, kind=0xA0))
        self.model.frame(111, -50, 6, goodbye(AP, BROADCAST, 5, 3))
        everyone, phone = self.events(115)
        self.assertEqual((phone["kind"], phone["client"], phone["from_network"], phone["count"],
                          phone["reason"], phone["age"]),
                         ("disconnect", airmodel.mac_text(PHONE), False, 2, "the device is leaving", 5))
        self.assertEqual((everyone["client"], everyone["from_network"]), (None, True))

    def test_a_flood(self):
        self.play(100, 1, announce())
        for number in range(200):
            self.model.frame(110 + number / 20, -50, 6, goodbye(AP, PHONE, number))
        event, = self.events(130)
        self.assertEqual((event["kind"], event["count"], event["good"], event["time"], event["age"]),
                         ("flood", 200, False, 110, 10))
        self.model.frame(200, -50, 6, goodbye(AP, PHONE))
        self.assertEqual([e["kind"] for e in self.events()], ["disconnect", "flood"])

    def test_slow_disconnects_are_no_flood(self):
        self.play(100, 1, announce())
        for number in range(60):
            self.model.frame(110 + number, -50, 6, goodbye(AP, PHONE, number))
        self.assertEqual([(e["kind"], e["count"]) for e in self.events()], [("disconnect", 60)])

    def test_strangers(self):
        self.model.frame(110, -50, 6, goodbye(AP, PHONE))
        self.assertEqual(self.events(), [])  # we do not know this network
        for number in range(2000):  # made-up addresses must not fill the memory
            bssid = struct.pack(">HI", 0x02AA, number)
            self.model.frame(120, -50, 6, goodbye(bssid, PHONE, number, bssid=bssid))
        self.assertLess(len(self.model._events._recent), 300)

    def test_every_cut_is_safe(self):
        for data in (goodbye(AP, PHONE), announce(security=rsn_with(0x80, 2), extra=WPS)):
            for length in range(len(data)):
                self.model.frame(100, -50, 6, data[:length])

    def test_hiding_and_report(self):
        self.play(100, 5, announce(name=b"Janes Home"))
        self.play(105, 1, announce(name=b"Janes Cafe"))
        for number in range(30):
            self.model.frame(107, -50, 6, goodbye(AP, PHONE, number))
        self.model.frame(150, -50, 6, goodbye(AP, PHONE, 40))
        state = dict(self.model.snapshot(151, 60), bluetooth={"devices": []},
                     totals={"lost_on_board": 0, "lost_on_usb": 0})
        hidden = report.hide(state)
        text = json.dumps(hidden)
        self.assertIn("Janes", json.dumps(state["events"]))
        for secret in ("Janes", airmodel.mac_text(AP), airmodel.mac_text(PHONE)):
            self.assertNotIn(secret, text)
        lines = [line["text"] for line in report.summary(state, 1)]
        self.assertTrue(any("30 messages that disconnect" in line for line in lines))
        self.assertTrue(any("not protected" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
