"""
port_counts.py - center-port counts for the camera-led Rig view.

The camera-led Rig view (docs/decisions/0330) shows two diagnostic counters
over the preview, Center licks and Valve pulses, and an estimated water
total beside the readouts. This module holds those counts, with no Tk.

What is counted, once each:
    Center licks  rising edges on the central well's lick channel (the pin
                  map's "center" role). Detections, not intake.
    Valve pulses  the firmware's REWARD echoes for the center port. The
                  SOL acknowledgement of the same pulse is not counted, so a
                  pulse never counts twice; a command that never reached the
                  board adds nothing.
    Estimated uL  each REWARD echo converted on the calibration curve for its
                  port and the liquid in the line, split automatic / manual.
                  An estimate, not measured intake.

The counts start from :meth:`reset`, which the view calls at each session
Start, so they describe the current (or last) session.
"""

from __future__ import annotations

from typing import Callable, Optional

from tmaze.core import protocol
from tmaze.core.reward.reward_calibration import (DEFAULT_REWARD_LIQUID,
                                                  normalize_port)
from tmaze.core.reward.reward_volume import (DEFAULT_REWARD_PULSE_MS,
                                             reward_volume_ul)


class PortCounts:
    """Center-port lick and valve-pulse counts plus the water estimate."""

    def __init__(self, center_lick: Optional[int],
                 liquid_getter: Optional[Callable[[], str]] = None) -> None:
        self._center_lick = center_lick
        self._liquid_getter = liquid_getter
        self.reset()

    def reset(self) -> None:
        self.licks = 0
        self.pulses = 0
        self.auto_ul = 0.0
        self.manual_ul = 0.0

    @property
    def total_ul(self) -> float:
        return self.auto_ul + self.manual_ul

    def _liquid(self) -> str:
        if self._liquid_getter is None:
            return DEFAULT_REWARD_LIQUID
        try:
            return self._liquid_getter() or DEFAULT_REWARD_LIQUID
        except Exception:
            return DEFAULT_REWARD_LIQUID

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
        manual, dur = info.reward
        port = protocol.reward_port_from(info.parsed)
        ul = reward_volume_ul(DEFAULT_REWARD_PULSE_MS if dur is None else dur,
                              port=port, liquid=self._liquid())
        if manual:
            self.manual_ul += ul
        else:
            self.auto_ul += ul
        if normalize_port(port) != "center":
            return ""
        self.pulses += 1
        return "pulse"
