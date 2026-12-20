"""
port_counts.py - center-port counts for the camera-led Rig view.

The camera-led Rig view (docs/decisions/0330) shows two diagnostic counters
over the preview, Center licks and Valve pulses. Neither counter supplies
the session's water estimate (docs/decisions/0339).

What is counted, once each:
    Center licks  rising edges on the central well's lick channel (the pin
                  map's "center" role). Detections, not intake.
    Valve pulses  the firmware's REWARD echoes for the center port. The
                  SOL acknowledgement of the same pulse is not counted, so a
                  pulse never counts twice; a command that never reached the
                  board adds nothing.
The counts start from :meth:`reset`, which the view calls at each session
Start, so they describe the current (or last) session.
"""

from __future__ import annotations

from typing import Optional

from tmaze.core import protocol
from tmaze.core.reward.reward_calibration import normalize_port


class PortCounts:
    """Center-port lick and valve-pulse counts."""

    def __init__(self, center_lick: Optional[int]) -> None:
        self._center_lick = center_lick
        self.reset()

    def reset(self) -> None:
        self.licks = 0
        self.pulses = 0

    def add(self, info) -> str:
        """Count one pre-parsed line; returns ``"lick"``, ``"pulse"``, or
        ``""`` when the line is neither (so the view can flash its marker)."""
        if info.lick is not None:
            index, rising = info.lick
            if rising and self._center_lick is not None and index == self._center_lick:
                self.licks += 1
                return "lick"
            return ""
        if info.reward is None:
            return ""
        port = protocol.reward_port_from(info.parsed)
        if normalize_port(port) != "center":
            return ""
        self.pulses += 1
        return "pulse"
