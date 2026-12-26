"""Tests for the report: python -m unittest discover tools"""
import json
import unittest

import airmodel
import blemodel
import makers
import report
from test_dashboard import AP, PHONE, beacon, data_up, eapol, element, qos_up, rsn

HOME, CAFE = b"Janes Home", b"Corner Cafe"
AP2, AP3 = bytes.fromhex("aabbcc000002"), bytes.fromhex("aabbcc000003")
TOTALS = {"lost_on_board": 0, "lost_on_usb": 0}


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.model = airmodel.Model(makers.Makers({24: {0xAABBCC: "Acme"}}))
        self.bluetooth = blemodel.BleModel()
        for bssid, name, security in ((AP, HOME, rsn(2)), (AP2, HOME, rsn(8)), (AP3, CAFE, b"")):
            self.model.frame(100, -50, 6, beacon(element(0, name) + element(3, b"\x06") + security,
                                                 bool(security), bssid))
        for frame in [qos_up(n) for n in range(60)] + [qos_up(9, retry=True), eapol(1, 1), eapol(2, 1)]:
            self.model.frame(100, -50, 6, frame)
        self.model.listened(100, 6, 50)

    def state(self, **more):
        return dict(self.model.snapshot(101, 60), totals=TOTALS,
                    bluetooth=self.bluetooth.snapshot(101, 60), **more)

    def texts(self, state, number=None):
        return [line["text"] for line in report.summary(state, number)]

    def test_hiding_leaves_no_name_or_address(self):
        # Also of a network that we know only from its traffic.
        self.model.frame(100, -50, 6, data_up().replace(AP, AP3[:5] + b"\x09"))
        plain = self.state()
        hidden = report.hide(plain)
        hidden["summary"] = report.summary(hidden) + report.summary(hidden, 1)
        text = json.dumps(hidden).lower()
        for secret in (HOME, CAFE):
            self.assertIn(secret.decode().lower(), json.dumps(plain).lower())
            self.assertNotIn(secret.decode().lower(), text)
        for mac in (AP, PHONE, AP2, AP3, AP3[:5] + b"\x09"):
            self.assertNotIn(airmodel.mac_text(mac), text)
            self.assertNotIn(airmodel.mac_text(mac)[-5:], text)

    def test_hiding_covers_bluetooth(self):
        self.bluetooth.advert(100, -50, 0, 1, PHONE, b"\x05\x09Jane")
        self.bluetooth.advert(100, -50, 3, 1, AP2, b"\x0a\x16\xaa\xfe\x10\x00\x03cafe")
        plain = self.state()
        self.assertEqual([d["name"] for d in plain["bluetooth"]["devices"]], ["Jane", None])
        self.assertIn("https://cafe", json.dumps(plain["bluetooth"]))
        text = json.dumps(report.hide(plain)["bluetooth"])
        for secret in ("Jane", "cafe", airmodel.mac_text(PHONE), airmodel.mac_text(AP2)):
            self.assertNotIn(secret, text)
        self.assertIn("Bluetooth device 2", text)

    def test_hidden_names_keep_their_meaning(self):
        hidden = report.hide(self.state())
        self.assertEqual([n["ssid"] for n in hidden["networks"]],
                         ["Network A", "Network A", "Network C"])  # one name, one letter
        self.assertEqual(len({n["bssid"] for n in hidden["networks"]}), 3)
        client = hidden["clients"][0]
        self.assertEqual((client["mac"], client["network"]), ("Device 1", "Network A"))
        self.assertEqual(client["bssid"], hidden["networks"][0]["bssid"])
        self.assertEqual(hidden["handshakes"]["attempts"][0]["client"], "Device 1")

    def test_letters(self):
        self.assertEqual([report._letters(n) for n in (1, 26, 27, 52, 703)],
                         ["A", "Z", "AA", "AZ", "AAA"])

    def test_summary_of_one_network(self):
        lines = report.summary(self.state(), 1)
        self.assertEqual(lines[0]["good"], True)
        self.assertIn("Janes Home uses WPA2.", lines[0]["text"])
        text = " ".join(self.texts(self.state(), 1))
        self.assertIn("1 device exchanged data", text)
        self.assertIn("1 handshake heard, 0 of them complete", text)
        self.assertIn("At least 1.6% of the data frames", text)
        self.assertNotIn("Corner Cafe", text)

    def test_summary_of_everything_warns_about_open_networks(self):
        lines = report.summary(self.state())
        self.assertEqual(lines[0]["text"], "3 networks heard near the board.")
        self.assertEqual((lines[1]["good"], lines[1]["text"]),
                         (False, "No protection, or an outdated one: Corner Cafe."))

    def test_summary_says_what_is_missing(self):
        self.model.listened(100, 1, 5)
        state = self.state()
        state["totals"] = {"lost_on_board": 2, "lost_on_usb": 1}
        text = " ".join(self.texts(state, 1))
        self.assertIn("went through 2 channels, so the counts are incomplete. It spent 50 seconds "
                      "on channel 6", text)
        self.assertIn("3 frames got lost", text)

    def test_no_repeats_are_not_praised(self):
        state = self.state()
        state["clients"][0]["repeated"] = 0
        self.assertNotIn("sent again", " ".join(self.texts(state, 1)))

    def test_nothing_heard(self):
        empty = dict(airmodel.Model().snapshot(101, 60), totals=TOTALS,
                     bluetooth=blemodel.BleModel().snapshot(101, 60))
        self.assertEqual(self.texts(empty)[0], "0 networks heard near the board.")
        self.assertEqual(report.hide(empty)["networks"], [])


if __name__ == "__main__":
    unittest.main()
