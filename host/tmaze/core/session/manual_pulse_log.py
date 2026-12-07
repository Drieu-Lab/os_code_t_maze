"""
manual_pulse_log.py - the operator's Solenoid-test presses during a recording (pure core).

The session summary's ``manual_water`` totals the operator's reward-spout
presses (docs/decisions/0084, 0238), and a note marks each one, but neither says
which valve was pressed, at what pulse width, or when the firmware actually
opened it. This log keeps one row per press that Experiment Control's
Solenoid-test panel SENT while a session was recording - every valve, the drain
and rinse included - and fills in the firmware time from the valve's ``SOL``
echo (docs/decisions/0257).

What it does NOT see: presses made before Start or after Stop, and valves fired
by another program (``maze_gui``, a second window). Those reach only the serial
capture.

Echo matching: a ``SOL,<port>,<sol>,<dur>`` echo is bound to the oldest press on
the same valve that has no echo yet, if the two are at most ``ECHO_WINDOW_S``
apart on the host clock and the widths agree (first echo wins, like
docs/decisions/0165). Task rewards are also ``R<port>1`` pulses, so a task
reward on the same spout inside the window can lend its echo time to a press;
the window is kept short to make that rare.

The shell (``ui/session_controller``) owns the file: it calls :meth:`add` and
:meth:`echo` on the Tk thread and atomically rewrites :meth:`render` after each.

Headless tests: python -m unittest tests.test_manual_pulse_log   (from host/)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from tmaze.core.records import parse_commented_csv

# Manifest stream key and file name (in the bundle's task/ folder).
STREAM_KEY = "manual_pulses"

# Header version written on the file's first line.
MANUAL_PULSE_PROTO = 1

# A press and its SOL echo arrive within a few ms; half a second absorbs a busy
# Tk thread while keeping a nearby task reward on the same spout unlikely
# (docs/decisions/0257).
ECHO_WINDOW_S = 0.5

# Column names of firmware/common/rig_config.h SOLENOID_TABLE, by sol index.
VALVE_NAMES = ("R1", "R2", "R3", "DRAIN", "RINSE")

COLUMNS = ("press", "host_iso", "port", "sol", "valve", "pulse_ms", "counted",
           "ul", "trial", "fw_ms")


def filename(session_id: str) -> str:
    return f"manual_pulses_{session_id}.csv"


def valve_name(sol: int) -> str:
    return VALVE_NAMES[sol] if 0 <= sol < len(VALVE_NAMES) else f"sol{sol}"


@dataclass
class ManualPulse:
    press: int               # 1-based, in press order
    host_iso: str            # host time the command was sent
    wall: float              # the same instant, epoch seconds (for echo matching)
    port: int                # 0 left, 1 right, 2 center
    sol: int                 # SOLENOID_TABLE column (VALVE_NAMES)
    pulse_ms: int
    counted: bool            # included in the summary's manual_water
    ul: Optional[float]      # calibrated volume when counted, else None
    trial: Optional[int]     # 1-based Phase 3 trial in progress, None if none
    fw_ms: Optional[int] = None

    def cells(self) -> List[str]:
        return [str(self.press), self.host_iso, str(self.port), str(self.sol),
                valve_name(self.sol), str(self.pulse_ms),
                "1" if self.counted else "0",
                "" if self.ul is None else f"{self.ul:.1f}",
                "" if self.trial is None else str(self.trial),
                "" if self.fw_ms is None else str(self.fw_ms)]


class ManualPulseLog:
    """The presses of one recording, in press order."""

    def __init__(self, session_id: str, animal: str = "") -> None:
        self.session_id = session_id
        self.animal = animal
        self.rows: List[ManualPulse] = []

    def add(self, *, host_iso: str, wall: float, port: int, sol: int,
            pulse_ms: int, counted: bool, ul: Optional[float] = None,
            trial: Optional[int] = None) -> ManualPulse:
        row = ManualPulse(len(self.rows) + 1, host_iso, float(wall), int(port),
                          int(sol), int(pulse_ms), bool(counted),
                          ul if counted else None, trial)
        self.rows.append(row)
        return row

    def echo(self, port: int, sol: int, fw_ms: int, wall: float,
             dur_ms: Optional[int] = None) -> Optional[ManualPulse]:
        """Bind a ``SOL`` echo to its press; returns the row, or None if no
        press matches (a task pulse, another program, or too late)."""
        for row in self.rows:
            if row.fw_ms is not None or row.port != port or row.sol != sol:
                continue
            if dur_ms is not None and dur_ms != row.pulse_ms:
                continue
            if abs(wall - row.wall) <= ECHO_WINDOW_S:
                row.fw_ms = int(fw_ms)
                return row
        return None

    def counted_pulses(self) -> int:
        return sum(1 for r in self.rows if r.counted)

    def render(self) -> str:
        lines = [
            f"# manual_pulses animal={self.animal} session_id={self.session_id} "
            f"proto={MANUAL_PULSE_PROTO}",
            "# note: one row per Solenoid-test press Experiment Control sent while "
            "this session was recording (every valve); presses before Start / after "
            "Stop and valves fired by other programs are not here (docs/decisions/0257)",
            "# note: host_iso = when the command was sent; fw_ms = firmware ms from the "
            f"valve's SOL echo (blank if none within {ECHO_WINDOW_S:g} s); counted=1 = "
            "in the summary's manual_water, ul on that port's curve for the Reward "
            "liquid at the press; trial = 1-based Phase 3 trial, blank if none",
            ",".join(COLUMNS),
        ]
        lines += [",".join(r.cells()) for r in self.rows]
        return "\n".join(lines) + "\n"


def parse_csv(text: str) -> List[dict]:
    """The file's rows as dicts keyed by :data:`COLUMNS` (strings, blanks kept)."""
    return parse_commented_csv(text).rows
