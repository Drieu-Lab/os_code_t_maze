"""
task_gate.py - the gate checks the Rules and Phase 3 tabs share (pure core).

Each task tab has a *gate* (docs/glossary.md#gate): the conditions that must
all hold before it may cue or give reward. Three of them are the same in both
tabs and are written once here, in the order both tabs check them:

1. a maze zone map, when the task needs one (Phase 3 always does; Rules only
   when a rule uses zones);
2. tracking is running;
3. the firmware is in Free Roam - asked through ``session_start.is_free_roam``,
   the same question Session Start asks.

Each tab keeps its own checks ahead of these (Rules: rules loaded, reward
sized, scale; Phase 3: phase3.json usable, stimulus playable) and works out the
yes/no inputs itself. Every gate reason in both tabs reads ``gated: <reason>``
(:func:`gated_text`; owner, 2026-12-10). See docs/decisions/0264.

Not to be confused with ``cue_gate.py``, which decides when the cue sounds.

Pure stdlib; headless tests: python -m unittest tests.test_task_gate
"""

from __future__ import annotations

from typing import Optional

from tmaze.core.session.session_start import is_free_roam

GATED_PREFIX = "gated: "

NO_ZONE_MAP = "no maze zone map (zones.json)"
NO_TRACKING = "tracking is not running"


def gated_text(reason: str) -> str:
    """How either tab shows a reason its gate is shut."""
    return GATED_PREFIX + reason


def not_free_roam(firmware_mode: Optional[str]) -> str:
    """The reason text when the firmware is not in Free Roam; a mode never
    reported shows as ``?``."""
    return f"firmware not in Free Roam (mode={firmware_mode or '?'})"


def shared_block_reason(*, zone_map_needed: bool, zone_map_ok: bool,
                        tracking_on: bool,
                        firmware_mode: Optional[str]) -> Optional[str]:
    """The first of the three shared checks that shuts the gate, as its reason
    text (without the ``gated: `` prefix), or None when all three hold.

    ``firmware_mode`` is the last ``MODE`` token the tab has seen (blank or
    None when none yet)."""
    if zone_map_needed and not zone_map_ok:
        return NO_ZONE_MAP
    if not tracking_on:
        return NO_TRACKING
    if not is_free_roam(firmware_mode):
        return not_free_roam(firmware_mode)
    return None
