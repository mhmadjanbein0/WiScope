"""Tests for the spectrum of the band: python -m unittest discover tools"""
import json
import unittest

from spectrum import SpectrumModel

SILENT = [0] * 84


def with_signal(mhz, looks):
    return [looks if 2400 + i == mhz else 0 for i in range(84)]


class SpectrumTest(unittest.TestCase):
    def test_share_of_the_looks(self):
        model = SpectrumModel()
        model.report(100.2, 50, with_signal(2447, 50))
        model.report(101.2, 150, with_signal(2447, 1))
        now = model.snapshot(102, 60)
        self.assertEqual((now["first_mhz"], len(now["busy"])), (2400, 84))
        self.assertEqual((now["busy"][47], sum(now["busy"])), (25.5, 25.5))  # 51 of 200
        json.dumps(now)

    def test_now_and_the_busiest_second(self):
        model = SpectrumModel()
        self.assertEqual([model.snapshot(100, 60)[key] for key in ("now", "highest")], [None, None])
        model.report(100, 50, with_signal(2447, 40))
        model.report(110, 50, with_signal(2447, 10))
        now = model.snapshot(111, 60)
        self.assertEqual([now[key][47] for key in ("now", "busy", "highest")], [20, 50, 80])
        self.assertIsNone(model.snapshot(120, 60)["now"])  # it stopped
        self.assertEqual(model.snapshot(165, 60)["highest"][47], 20)  # the older one is over

    def test_timeline(self):
        model = SpectrumModel()
        for second in range(100, 160):
            model.report(second + 0.5, 50, with_signal(2460, 50) if second >= 130 else SILENT)
        now = model.snapshot(160, 60)
        rows = now["timeline"]
        self.assertEqual((now["step"], len(rows), len(rows[-1])), (1, 60, 84))
        self.assertEqual((rows[0], rows[29][60], rows[31][60], rows[-1][60]), (SILENT, 0, 100, 100))
        self.assertEqual(now["busy"][60], 50)
        long = model.snapshot(160, 900)
        self.assertEqual((long["step"], long["timeline"][0], long["timeline"][-1][60]), (15, None, 100))

    def test_reports_slightly_more_than_a_second_apart_leave_no_gap(self):
        model = SpectrumModel()
        for i in range(70):
            model.report(100 + i * 1.02, 50, SILENT)
        self.assertNotIn(None, model.snapshot(171, 60)["timeline"])

    def test_a_pause_is_not_silence(self):
        model = SpectrumModel()
        model.report(100, 50, SILENT)
        model.report(120, 50, SILENT)
        rows = model.snapshot(121, 60)["timeline"]
        self.assertEqual((rows[-1], rows[-10]), (SILENT, None))

    def test_does_the_module_answer(self):
        model = SpectrumModel()
        self.assertEqual([model.snapshot(100, 60)[key] for key in ("answers", "busy")], [None, None])
        model.report(100, 0, SILENT)
        now = model.snapshot(101, 60)
        self.assertEqual((now["answers"], now["busy"], set(now["timeline"])), (False, None, {None}))
        model.report(102, 50, SILENT)
        self.assertIs(model.snapshot(103, 60)["answers"], True)
        self.assertIsNone(model.snapshot(110, 60)["answers"])

    def test_history_is_limited(self):
        model = SpectrumModel()
        for second in range(5000):
            model.report(second, 1, SILENT)
        self.assertLess(len(model._history), 1000)


if __name__ == "__main__":
    unittest.main()
