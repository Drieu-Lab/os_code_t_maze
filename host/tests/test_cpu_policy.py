"""
test_cpu_policy.py - keeping rig programs off the faulty logical processors.

The pure list/filter in ``tmaze.core.cpu_policy`` and the best-effort pinning in
``tmaze.io.cpu_affinity`` (with a fake psutil, so nothing is actually pinned).
See docs/decisions/0240.

Run from host/:  python -m unittest tests.test_cpu_policy
"""

from __future__ import annotations

import contextlib
import io
import unittest

from tmaze.core.cpu_policy import AVOID_CPUS, allowed_cpus
from tmaze.io.cpu_affinity import pin_off_avoided


class _FakeProcess:
    def __init__(self, owner, pid):
        self._owner = owner
        self.pid = pid

    def cpu_affinity(self, cpus=None):
        if self._owner.fail:
            raise PermissionError("access denied")
        self._owner.applied.append((self.pid, list(cpus)))


class _FakePsutil:
    def __init__(self, n_cpus=32, fail=False):
        self._n = n_cpus
        self.fail = fail
        self.applied = []

    def cpu_count(self):
        return self._n

    def Process(self, pid=None):
        return _FakeProcess(self, pid)


class AllowedCpusTest(unittest.TestCase):
    def test_rig_pc_drops_10_and_11(self):
        self.assertEqual(AVOID_CPUS, (10, 11))
        cpus = allowed_cpus(32)
        self.assertEqual(len(cpus), 30)
        self.assertNotIn(10, cpus)
        self.assertNotIn(11, cpus)

    def test_machine_without_those_cores_is_untouched(self):
        self.assertEqual(allowed_cpus(8), list(range(8)))

    def test_never_returns_an_empty_set(self):
        self.assertEqual(allowed_cpus(2, avoid=[0, 1]), [0, 1])
        self.assertEqual(allowed_cpus(0), [0])


class PinOffAvoidedTest(unittest.TestCase):
    def test_pins_this_process_by_default(self):
        ps = _FakePsutil()
        self.assertEqual(pin_off_avoided(psutil_module=ps), allowed_cpus(32))
        self.assertEqual(ps.applied, [(None, allowed_cpus(32))])

    def test_pins_a_child_with_an_override_list(self):
        ps = _FakePsutil(n_cpus=4)
        pin_off_avoided(1234, avoid=[3], psutil_module=ps)
        self.assertEqual(ps.applied, [(1234, [0, 1, 2])])

    def test_failure_is_reported_not_raised(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertIsNone(pin_off_avoided(
                label="rig_broker", psutil_module=_FakePsutil(fail=True)))
        self.assertIn("rig_broker not pinned", err.getvalue())


if __name__ == "__main__":
    unittest.main()
