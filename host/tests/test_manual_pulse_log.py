"""Headless tests for the bundle's manual-pulse file (docs/decisions/0257, 0307).

Run from host/:  python -m unittest tests.test_manual_pulse_log
"""

import unittest

from tmaze.core.session import manual_pulse_log as mpl


def _log():
    log = mpl.ManualPulseLog("600_20261207_120000", "600")
    log.add(host_iso="2026-12-07T12:00:01.000-05:00", port=2, sol=1,
            pulse_ms=365, counted=True, ul=70.04, trial=3,
            liquid="sucrose_10pct", calibrated=True, delivery=4)
    log.add(host_iso="2026-12-07T12:00:05.000-05:00", port=2, sol=3,
            pulse_ms=300, counted=False, delivery=5)
    return log


class TestAcked(unittest.TestCase):
    def test_ledger_ack_fills_the_press(self):
        log = _log()
        self.assertTrue(log.acked(2, 9000))
        self.assertEqual([r.fw_ms for r in log.rows], [None, 9000])
        self.assertFalse(log.acked(7, 1))


class TestFile(unittest.TestCase):
    def test_round_trip(self):
        log = _log()
        log.acked(2, 9000)
        text = log.render()
        self.assertTrue(text.startswith(
            "# manual_pulses animal=600 session_id=600_20261207_120000 proto=2\n"))
        rows = mpl.parse_csv(text)
        self.assertEqual(list(rows[0]), list(mpl.COLUMNS))
        self.assertEqual(rows[0]["valve"], "R2")
        self.assertEqual((rows[0]["counted"], rows[0]["ul"], rows[0]["trial"],
                          rows[0]["fw_ms"], rows[0]["liquid"], rows[0]["calibrated"],
                          rows[0]["outcome"], rows[0]["delivery"]),
                         ("1", "70.0", "3", "", "sucrose_10pct", "1", "sent", "4"))
        self.assertEqual((rows[1]["valve"], rows[1]["counted"], rows[1]["ul"],
                          rows[1]["fw_ms"], rows[1]["calibrated"]),
                         ("DRAIN", "0", "", "9000", "0"))
        self.assertEqual(log.counted_pulses(), 1)

    def test_header_only_file_has_no_rows(self):
        self.assertEqual(mpl.parse_csv(mpl.ManualPulseLog("s").render()), [])

    def test_uncalibrated_press_never_carries_a_liquid_or_volume(self):
        log = mpl.ManualPulseLog("s")
        row = log.add(host_iso="t", port=2, sol=4, pulse_ms=100,
                      counted=False, ul=12.0, liquid="water")
        self.assertIsNone(row.ul)
        self.assertIsNone(row.liquid)
        self.assertEqual(row.cells()[4], "RINSE")

    def test_a_press_not_sent_is_never_counted(self):
        log = mpl.ManualPulseLog("s")
        for outcome in ("uncertain", "failed", "stopped"):
            row = log.add(host_iso="t", port=2, sol=1, pulse_ms=100, counted=True,
                          ul=20.0, calibrated=True, liquid="water", outcome=outcome)
            self.assertFalse(row.counted)
            self.assertIsNone(row.ul)
        self.assertEqual(log.counted_pulses(), 0)


if __name__ == "__main__":
    unittest.main()
