"""
manual_pulse_log.py - the operator's Solenoid-test presses during a recording (pure core).

The session summary's ``manual_water`` totals the operator's reward-spout
presses (docs/decisions/0084, 0238), and a note marks each one, but neither says
which valve was pressed, at what pulse width, or when the firmware actually
opened it. This log keeps one row per press that Experiment Control's
Solenoid-test panel tried to send while a session was recording - every valve,
the drain and rinse included - with what the host knows of it
(docs/decisions/0257, 0307).

What it does NOT see: presses made before Start or after Stop, presses refused
before sending (an uncalibrated reward valve with the toggle off), and valves
fired by another program (``maze_gui``, a second window). Those reach only the
serial capture, if anything.

Each press is also a row of the session's delivery ledger (``delivery``), which
credits the firmware ``SOL`` echo to it only when no other command, task or
manual, could have produced that echo (docs/decisions/0307). ``fw_ms`` is
filled in from there.

``liquid`` and ``ul`` come from the valve grid and calibration frozen at Start:
blank for an undeclared or unmeasured valve (``calibrated=0``), so its volume
is unknown rather than estimated on another valve's curve.

The shell (``ui/session_controller``) owns the file: it calls :meth:`add` and
:meth:`acked` and atomically rewrites :meth:`render` after each.

Headless tests: python -m unittest tests.test_manual_pulse_log   (from host/)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from tmaze.core.records import parse_commented_csv

# Manifest stream key and file name (in the bundle's task/ folder).
STREAM_KEY = "manual_pulses"

# Header version written on the file's first line. 2 adds liquid, calibrated,
# outcome and delivery (docs/decisions/0307).
MANUAL_PULSE_PROTO = 2

# Column names of firmware/common/rig_config.h SOLENOID_TABLE, by sol index.
VALVE_NAMES = ("R1", "R2", "R3", "DRAIN", "RINSE")

COLUMNS = ("press", "host_iso", "port", "sol", "valve", "pulse_ms", "counted",
           "ul", "trial", "fw_ms", "liquid", "calibrated", "outcome", "delivery")


def filename(session_id: str) -> str:
    return f"manual_pulses_{session_id}.csv"


def valve_name(sol: int) -> str:
    return VALVE_NAMES[sol] if 0 <= sol < len(VALVE_NAMES) else f"sol{sol}"


@dataclass
class ManualPulse:
    press: int               # 1-based, in press order
    host_iso: str            # host time the command was sent
    port: int                # 0 left, 1 right, 2 center
    sol: int                 # SOLENOID_TABLE column (VALVE_NAMES)
    pulse_ms: int
    counted: bool            # included in the summary's manual_water
    ul: Optional[float]      # measured-curve volume, None if unknown or not sent
    trial: Optional[int]     # 1-based Phase 3 trial in progress, None if none
    liquid: Optional[str] = None
    calibrated: bool = False
    outcome: str = "sent"
    delivery: Optional[int] = None
    fw_ms: Optional[int] = None

    def cells(self) -> List[str]:
        return [str(self.press), self.host_iso, str(self.port), str(self.sol),
                valve_name(self.sol), str(self.pulse_ms),
                "1" if self.counted else "0",
                "" if self.ul is None else f"{self.ul:.1f}",
                "" if self.trial is None else str(self.trial),
                "" if self.fw_ms is None else str(self.fw_ms),
                self.liquid or "", "1" if self.calibrated else "0",
                self.outcome,
                "" if self.delivery is None else str(self.delivery)]


class ManualPulseLog:
    """The presses of one recording, in press order."""

    def __init__(self, session_id: str, animal: str = "") -> None:
        self.session_id = session_id
        self.animal = animal
        self.rows: List[ManualPulse] = []

    def add(self, *, host_iso: str, port: int, sol: int, pulse_ms: int,
            counted: bool, ul: Optional[float] = None,
            trial: Optional[int] = None, liquid: Optional[str] = None,
            calibrated: bool = False, outcome: str = "sent",
            delivery: Optional[int] = None) -> ManualPulse:
        sent = outcome == "sent"
        row = ManualPulse(len(self.rows) + 1, host_iso, int(port), int(sol),
                          int(pulse_ms), bool(counted) and sent,
                          ul if sent and calibrated else None, trial,
                          liquid if calibrated else None, bool(calibrated),
                          outcome, delivery)
        self.rows.append(row)
        return row

    def acked(self, press: int, fw_ms: int) -> bool:
        """Fill in the firmware time the ledger credited to ``press``."""
        for row in self.rows:
            if row.press == press:
                row.fw_ms = int(fw_ms)
                return True
        return False

    def counted_pulses(self) -> int:
        return sum(1 for r in self.rows if r.counted)

    def render(self) -> str:
        lines = [
            f"# manual_pulses animal={self.animal} session_id={self.session_id} "
            f"proto={MANUAL_PULSE_PROTO}",
            "# note: one row per Solenoid-test press Experiment Control tried to send "
            "while this session was recording (every valve); presses before Start / "
            "after Stop, refused presses and valves fired by other programs are not "
            "here (docs/decisions/0257, 0307)",
            "# note: host_iso = when the command was sent; outcome = sent / uncertain "
            "(write failed part-way) / failed / stopped; fw_ms = firmware ms of the "
            "SOL echo the delivery ledger credited to this press alone; counted=1 = a "
            "sent reward-spout (R2) press, in the summary's manual_water; liquid and "
            "ul from the valve grid and calibration frozen at Start, blank when that "
            "valve is uncalibrated (calibrated=0); trial = 1-based Phase 3 trial",
            ",".join(COLUMNS),
        ]
        lines += [",".join(r.cells()) for r in self.rows]
        return "\n".join(lines) + "\n"


def parse_csv(text: str) -> List[dict]:
    """The file's rows as dicts keyed by :data:`COLUMNS` (strings, blanks kept)."""
    return parse_commented_csv(text).rows
