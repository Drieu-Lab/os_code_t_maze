"""The registry's delivery-evidence columns (docs/decisions/0312).
Run from host/:  python -m unittest tests.test_registry_deliveries
"""

import os
import tempfile
import unittest

from tests.test_reward_accounting import CAL, CENTER, LEFT, R1, R2, Clock
from tests.test_session_registry import _make_bundle, _row_by_id, _summary
from tmaze.core.reward import deliveries as dl
from tmaze.core.reward.valve_liquids import ValveLiquids
from tmaze.core.session import session_registry

SID = "600_20261217_090000"


def ledger_text():
    grid = ValveLiquids({("center", "R2"): "sucrose_10pct",
                         ("left", "R2"): "water", ("center", "R1"): "water"})
    clock = Clock()
    ledger = dl.DeliveryLedger(SID, dl.ValveBook(grid, CAL), clock=clock)

    def send(source, port, sol, ms, outcome=dl.SENT):
        clock.t += 5.0
        row = ledger.open(source=source, reason="prime" if source == "task"
                          else "manual", rule_id="r", port=port, sol=sol, ms=ms)
        ledger.close(row, outcome, clock.t)

    send(dl.SOURCE_TASK, CENTER, R2, 300)
    send(dl.SOURCE_MANUAL, LEFT, R2, 300)
    send(dl.SOURCE_MANUAL, CENTER, R1, 300)                 # uncalibrated valve
    send(dl.SOURCE_MANUAL, CENTER, R2, 300, dl.UNCERTAIN)   # write failed part-way
    ledger.finish()
    return ledger.render()


class TestDeliveryColumns(unittest.TestCase):
    def build(self, root, **bundle):
        _make_bundle(root, SID, **bundle)
        rows, _tags = session_registry.build(root)
        return _row_by_id(rows, SID)

    def test_columns_follow_history_flag_in_the_schema(self):
        cols = list(session_registry.REGISTRY_COLUMNS)
        at = cols.index("history_flag")
        self.assertEqual(cols[at + 1:at + 4], ["delivered_liquids",
                                               "unknown_deliveries",
                                               "uncertain_deliveries"])
        self.assertEqual(session_registry.SCHEMA_VERSION, 10)

    def test_a_ledger_gives_liquids_unknown_and_uncertain_counts(self):
        with tempfile.TemporaryDirectory() as root:
            bundle = _make_bundle(root, SID, summary=_summary())
            os.makedirs(os.path.join(bundle, "task"))
            with open(os.path.join(bundle, "task", dl.filename(SID)), "w",
                      encoding="utf-8") as fh:
                fh.write(ledger_text())
            rows, _tags = session_registry.build(root)
            got = _row_by_id(rows, SID)
        self.assertEqual(got["delivered_liquids"],
                         "sucrose_10pct:0.070;water:0.080")
        self.assertEqual((got["unknown_deliveries"], got["uncertain_deliveries"]),
                         (1, 1))

    def test_without_a_ledger_the_summarys_unknown_presses_are_kept(self):
        manual = {"ul": 70.0, "pulses": 1, "unknown_pulses": 2,
                  "other_valve_pulses": 1}
        with tempfile.TemporaryDirectory() as root:
            got = self.build(root, summary=_summary(manual_water=manual))
        self.assertEqual(got["unknown_deliveries"], 3)
        self.assertIsNone(got["delivered_liquids"])
        self.assertIsNone(got["uncertain_deliveries"])

    def test_an_older_bundle_leaves_the_columns_blank(self):
        with tempfile.TemporaryDirectory() as root:
            got = self.build(root, summary=_summary())
        self.assertEqual([got[c] for c in ("delivered_liquids",
                                           "unknown_deliveries",
                                           "uncertain_deliveries")],
                         [None, None, None])

    def test_an_unreadable_ledger_is_treated_as_absent(self):
        with tempfile.TemporaryDirectory() as root:
            bundle = _make_bundle(root, SID, summary=_summary())
            os.makedirs(os.path.join(bundle, "task"))
            with open(os.path.join(bundle, "task", dl.filename(SID)), "wb") as fh:
                fh.write(b"\xff\xfe not a ledger")
            rows, _tags = session_registry.build(root)
            self.assertIsNone(_row_by_id(rows, SID)["delivered_liquids"])


if __name__ == "__main__":
    unittest.main()
