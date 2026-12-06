"""
session_start.py - what Session Start needs in each session mode (pure core).

The Session panel records two kinds of task session (docs/decisions/0245):

- **Phase 3 Cued** (``session_mode="phase3"``): the cued task. Start is refused
  until Phase 3 is armed, so a recording never starts without the task running
  (docs/decisions/0060).
- **Rules Shaping** (``session_mode="rules"``): the Phase 1 / 2a / 2b reward
  rules. Phase 3 is not needed. The rules only give reward while the firmware
  is in Free Roam, so Start is refused in any other mode - and when the mode is
  not known yet, because the window only learns it from a ``MODE`` line.

This module decides those two questions - "may this session start?" and "what
is a Rules session's stage called?" - with no Tk and no file access, so the
answers are testable from plain values. The Tk shell (``session_controller``)
gathers the inputs, shows the refusal, and does everything else.

Pure stdlib; headless tests: python -m unittest tests.test_session_start
"""

from __future__ import annotations

from typing import NamedTuple, Optional

from tmaze.core.session.session_meta import MODE_PHASE3, MODE_RULES

# The firmware MODE tokens that mean Free Roam. The Rules and Phase 3 tabs gate
# their reward on the same two (rules_view / phase3_controller FREEROAM_TOKENS).
FREEROAM_TOKENS = ("FREEROAM", "FREE")

# The stage of a Rules session whose rules.json has no profiles to name it.
RULES_STAGE_FALLBACK = "rules"
# A profile label reads "<stage> - <what it does>"; the stage is the front part.
_LABEL_SEPARATOR = " - "


class Refusal(NamedTuple):
    """Why Start was refused: the short status-line text, and the title and
    body of the message shown to the operator."""
    status: str
    title: str
    message: str


def is_free_roam(firmware_mode: Optional[str]) -> bool:
    """True when the last ``MODE`` the firmware reported is Free Roam. A mode
    never reported (None / blank) is not Free Roam."""
    return str(firmware_mode or "").strip().upper() in FREEROAM_TOKENS


def start_refusal(mode: str, *, phase3_armed: Optional[bool],
                  firmware_mode: Optional[str]) -> Optional[Refusal]:
    """None when a session in ``mode`` may start, else the :class:`Refusal`.

    ``phase3_armed`` is whether Phase 3 is armed, or None when there is no
    Phase 3 controller to ask (headless / standalone use), which never
    refuses. ``firmware_mode`` is the last ``MODE`` token seen on the serial
    stream, or None / blank when none was seen yet.

    Any mode other than Rules is checked as a Phase 3 session."""
    if mode == MODE_RULES:
        if is_free_roam(firmware_mode):
            return None
        seen = str(firmware_mode or "").strip()
        state = (f"The rig reports mode {seen}." if seen
                 else "The rig has not reported its mode yet.")
        return Refusal(
            "blocked: switch the rig to Free Roam first (Rig view)",
            "Session - rig not in Free Roam",
            "Rules Shaping only gives reward while the rig is in Free Roam.\n\n"
            f"{state} Click Free Roam in the Training mode bar (Rig view), "
            "then press Start again. See docs/decisions/0245.")
    if phase3_armed is False:
        return Refusal(
            "blocked: arm Phase 3 first (Phase 3 tab)",
            "Session - Phase 3 not armed",
            'Arm Phase 3 first (the "Arm Phase 3" checkbox on the Phase 3 '
            "tab).\n\nThe session records the Phase 3 task, so it won't start "
            "until Phase 3 is armed. See docs/decisions/0060.")
    return None


def rules_stage(profile_label: Optional[str],
                profile_name: Optional[str] = None) -> str:
    """The training stage of a Rules Shaping session, from the active profile
    in rules.json.

    The label's text before its first " - " ("Phase 2a - stem-gated choice"
    gives "Phase 2a"), so it reads like the "Phase 3" of a cued session. A
    label without " - " is used whole; a profile without a label gives its key
    (e.g. ``phase2a``); a rules.json with no profiles gives ``rules``."""
    label = str(profile_label or "").strip()
    if label:
        return label.split(_LABEL_SEPARATOR, 1)[0].strip() or label
    return str(profile_name or "").strip() or RULES_STAGE_FALLBACK


def session_mode_label(mode: str) -> str:
    """What the operator reads for a session mode (the Task tab's selector and
    the Session panel's readout use the same words)."""
    return {MODE_PHASE3: "Phase 3 Cued", MODE_RULES: "Rules Shaping"}.get(
        mode, str(mode))
