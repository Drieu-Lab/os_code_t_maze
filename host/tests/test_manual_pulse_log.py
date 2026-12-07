"""Headless tests for the bundle's manual-pulse file (docs/decisions/0257).

Run from host/:  python -m unittest tests.test_manual_pulse_log
"""

import unittest

from tmaze.core.session import manual_pulse_log as mpl


def _log():
    log = mpl.ManualPulseLog("600_20261207_120000", "600")
    log.add(host_iso="2026-12-07T12:00:01.000-05:00", wall=100.0, port=2, sol=1,
            pulse_ms=365, counted=True, ul=70.04, trial=3)
    log.add(host_iso="2026-12-07T12:00:05.000-05:00", wall=104.0, port=2, sol=3,
            pulse_ms=300, counted=False)
    return log


class TestEcho(unittest.TestCase):
    def test_echo_fills_the_matching_press(self):
        log = _log()
        row = log.echo(2, 1, 5000, 100.02, dur_ms=365)
        self.assertIs(row, log.rows[0])
        self.assertEqual(log.rows[0].fw_ms, 5000)

    def test_oldest_unechoed_press_wins(self):
        log = mpl.ManualPulseLog("s")
        for wall in (10.0, 10.1):
            log.add(host_iso="t", wall=wall, port=2, sol=1, pulse_ms=100, counted=True)
        log.echo(2, 1, 1, 10.15)
        log.echo(2, 1, 2, 10.2)
        self.assertEqual([r.fw_ms for r in log.rows], [1, 2])

    def test_echo_outside_the_window_is_not_bound(self):
        log = _log()
        self.assertIsNone(log.echo(2, 1, 5000, 100.0 + mpl.ECHO_WINDOW_S + 0.01))
        self.assertIsNone(log.rows[0].fw_ms)

    def test_other_valve_or_width_is_not_bound(self):
        log = _log()
        self.assertIsNone(log.echo(2, 0, 5000, 100.0, dur_ms=365))
        self.assertIsNone(log.echo(1, 1, 5000, 100.0, dur_ms=365))
        self.assertIsNone(log.echo(2, 1, 5000, 100.0, dur_ms=500))
        self.assertIsNone(log.rows[0].fw_ms)


class TestFile(unittest.TestCase):
    def test_round_trip(self):
        log = _log()
        log.echo(2, 3, 9000, 104.01, dur_ms=300)
        text = log.render()
        self.assertTrue(text.startswith(
            "# manual_pulses animal=600 session_id=600_20261207_120000 proto=1\n"))
        rows = mpl.parse_csv(text)
        self.assertEqual(list(rows[0]), list(mpl.COLUMNS))
        self.assertEqual(rows[0]["valve"], "R2")
        self.assertEqual((rows[0]["counted"], rows[0]["ul"], rows[0]["trial"],
                          rows[0]["fw_ms"]), ("1", "70.0", "3", ""))
        self.assertEqual((rows[1]["valve"], rows[1]["counted"], rows[1]["ul"],
                          rows[1]["fw_ms"]), ("DRAIN", "0", "", "9000"))
        self.assertEqual(log.counted_pulses(), 1)

    def test_header_only_file_has_no_rows(self):
        self.assertEqual(mpl.parse_csv(mpl.ManualPulseLog("s").render()), [])

    def test_uncounted_press_never_carries_a_volume(self):
        log = mpl.ManualPulseLog("s")
        row = log.add(host_iso="t", wall=0, port=2, sol=4, pulse_ms=100,
                      counted=False, ul=12.0)
        self.assertIsNone(row.ul)
        self.assertEqual(row.cells()[4], "RINSE")


if __name__ == "__main__":
    unittest.main()
