"""Tests for the band as the board's own radio hears it: python -m unittest discover tools"""
import json
import unittest

from receiver import ReceiverModel


def heard(level=-60.0, gain=20, looks=9):
    return {"device_us": 0, "first_mhz": 2402.0, "step_mhz": 0.15625, "gain": gain,
            "looks": looks, "clipped": 0, "average": [level] * 512, "strongest": [level + 5] * 512}


class ReceiverTest(unittest.TestCase):
    def test_passes_on_what_is_new(self):
        model = ReceiverModel()
        for i in range(4):
            model.report(100 + i / 8, heard(-60 - i))
        rows = model.snapshot(101)["rows"]
        self.assertEqual([row["average"][0] for row in rows], [-60, -61, -62, -63])
        self.assertEqual((rows[0]["strongest"][511], rows[0]["looks"]), (-55, 9))
        newer = model.snapshot(101, rows[1]["time"])
        self.assertEqual((newer["rows"], newer["gain"]), (rows[2:], 20))
        self.assertEqual(model.snapshot(101, rows[-1]["time"])["rows"], [])
        json.dumps(newer)

    def test_reports_at_the_same_moment_all_arrive(self):
        model = ReceiverModel()
        model.report(100, heard())
        after = model.snapshot(100)["rows"][-1]["time"]
        model.report(100, heard())
        self.assertEqual(len(model.snapshot(100, after)["rows"]), 1)

    def test_another_gain_begins_again(self):
        model = ReceiverModel()
        model.report(100, heard())
        model.report(101, heard(-50, gain=30))
        now = model.snapshot(101)
        self.assertEqual((now["gain"], [row["average"][0] for row in now["rows"]]), (30, [-50]))

    def test_does_the_radio_give_samples(self):
        model = ReceiverModel()
        self.assertEqual((model.snapshot(100)["answers"], model.snapshot(100)["rows"]), (None, []))
        model.report(100, heard())
        self.assertIs(model.snapshot(101)["answers"], True)
        model.report(102, heard(looks=0))
        now = model.snapshot(102)
        self.assertEqual((now["answers"], len(now["rows"])), (False, 1))
        self.assertIsNone(model.snapshot(110)["answers"])

    def test_history_is_limited(self):
        model = ReceiverModel()
        for i in range(2000):
            model.report(i / 8, heard())
        self.assertLess(len(model.snapshot(250)["rows"]), 500)


if __name__ == "__main__":
    unittest.main()
