"""
arm_inputs.py - what the Rules and Phase 3 tabs read when Arm is ticked (pure core).

When Arm is ticked, each task tab re-reads two files so the reward it sizes
(and, in Phase 3, the cue side) comes from the files as they are now:

- the roster, ``animals.json`` (per-rat reward volume and cue side);
- the reward calibration, ``reward_calibration.csv`` (valve time -> volume).

It also takes a *file stamp* of each (docs/glossary.md#file-stamp), so Session
Start can refuse if a file changed after arming (ADR-0248, ADR-0263).

Both tabs do this through the functions here:

- :func:`should_read_at_arm` - whether to read at all. Not while a recording
  runs, once the tab has read at an arm: a re-arm inside a session keeps the
  files the session started with. The first arm does read during a recording
  (Rules may start unarmed; Phase 3 cannot, so it is always armed first).
- :func:`read_arm_inputs` - the read and the stamps, reporting what could not
  be read rather than raising.
- :func:`arm_input_notes` - the one wording of the warnings. Each tab chooses
  only where they appear and names what it falls back to without a roster.

See docs/decisions/0264 (WP-4G4 follow-up).

Headless tests: python -m unittest tests.test_arm_inputs
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, Optional

from tmaze.core.records import FileStamp, RecordsFileError, animals, stamp_files
from tmaze.core.reward import reward_volume

# The names the stamps are kept under; Start's "changed since arm" refusal
# shows them, in this order.
ROSTER_STAMP = "animals.json"
CALIBRATION_STAMP = "reward_calibration.csv"

FIX_ADVICE = "Fix the file, then untick and re-tick Arm."
_KEPT_ROSTER = "still using the roster read at the previous arm."


def should_read_at_arm(*, recording: bool, read_at_arm_before: bool) -> bool:
    """Whether ticking Arm re-reads the roster and calibration: always outside
    a recording; inside one only if this tab has not read at an arm yet."""
    return not recording or not read_at_arm_before


@dataclass(frozen=True)
class ArmInputs:
    """What one arm-time read found. ``registry`` is the roster to use: the
    fresh one, else the one the tab had before (also when it was not read)."""
    registry: Optional[animals.AnimalRegistry]
    stamps: Dict[str, FileStamp] = field(default_factory=dict)
    roster_file: str = ""            # the roster's file name, for the note
    roster_lookup_error: str = ""    # error type when its location was not found
    roster_unreadable: bool = False  # the file exists but could not be read
    kept_previous_roster: bool = False
    calibration_unreadable: bool = False  # the curve read before stays in use
    skipped_rows: int = 0            # calibration rows that could not be used


@dataclass(frozen=True)
class ArmNotes:
    """The warnings for one :class:`ArmInputs`; "" when there is nothing to
    say. ``calibration`` and ``skipped_rows`` never both hold text."""
    roster: str = ""
    calibration: str = ""
    skipped_rows: str = ""


def _has_ids(registry) -> bool:
    return registry is not None and bool(registry.available)


def read_arm_inputs(*, read_roster: bool, roster_path: Optional[str],
                    previous_registry) -> ArmInputs:
    """Re-read the roster (when ``read_roster``) and the reward calibration,
    and stamp both.

    ``read_roster`` is False when the tab was given its roster (tests): it is
    then neither read nor stamped. ``roster_path`` None means the default
    roster location, looked up here; a lookup that fails is reported, not
    raised. A roster file that exists but cannot be read keeps
    ``previous_registry``. A calibration that cannot be read keeps the curve
    read before (``reward_volume`` holds it)."""
    registry = previous_registry
    paths: Dict[str, str] = {}
    roster_file = ""
    lookup_error = ""
    unreadable = False
    if read_roster:
        path = roster_path
        if path is None:
            try:
                path = animals.animals_json_path()
            except Exception as e:
                lookup_error = type(e).__name__
        if path is not None:
            roster_file = os.path.basename(path)
            try:
                animals.load_records_for_write(path)   # raises if unreadable
                registry = animals.load_registry(path)
            except RecordsFileError:
                unreadable = True
            paths[ROSTER_STAMP] = path
    cal_path = str(reward_volume.calibration_path())
    cal_unreadable = False
    skipped = 0
    try:
        # One read gives both the curve and its skipped-row count, so the
        # warning describes the curve in use (docs/decisions/0266).
        skipped = reward_volume.reload_calibration()
    except Exception:
        cal_unreadable = True
        skipped = 0
    paths[CALIBRATION_STAMP] = cal_path
    return ArmInputs(
        registry=registry,
        stamps=stamp_files(paths),
        roster_file=roster_file,
        roster_lookup_error=lookup_error,
        roster_unreadable=unreadable,
        kept_previous_roster=(bool(lookup_error) or unreadable)
        and _has_ids(previous_registry),
        calibration_unreadable=cal_unreadable,
        skipped_rows=skipped)


def arm_input_notes(inputs: ArmInputs, *, no_roster_fallback: str) -> ArmNotes:
    """The warnings both tabs show after an arm-time read, in one wording.
    ``no_roster_fallback`` names what the tab uses without a roster, e.g.
    "the profile's reward is used"."""
    no_roster = f"no roster loaded, so {no_roster_fallback}."
    roster = ""
    if inputs.roster_lookup_error:
        # No file to fix: the roster's location is not set up.
        roster = (f"\u26a0 no roster found ({inputs.roster_lookup_error}); "
                  + (_KEPT_ROSTER if inputs.kept_previous_roster else no_roster))
    elif inputs.roster_unreadable:
        roster = (f"\u26a0 {inputs.roster_file} could not be read; "
                  + (_KEPT_ROSTER if inputs.kept_previous_roster else no_roster)
                  + " " + FIX_ADVICE)
    calibration = ""
    skipped = ""
    if inputs.calibration_unreadable:
        calibration = (f"\u26a0 {CALIBRATION_STAMP} could not be read; still "
                       f"using the curve read before. {FIX_ADVICE}")
    elif inputs.skipped_rows:
        n = inputs.skipped_rows
        skipped = (f"\u26a0 {n} row{'s' if n != 1 else ''} of "
                   f"{CALIBRATION_STAMP} could not be read and "
                   f"{'were' if n != 1 else 'was'} skipped, so reward widths "
                   f"may be off. {FIX_ADVICE}")
    return ArmNotes(roster=roster, calibration=calibration, skipped_rows=skipped)
