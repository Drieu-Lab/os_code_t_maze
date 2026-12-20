"""The operator choosing each rat's roster-assigned cued procedure.

Since ADR-0332 the roster's ``task_preset`` no longer selects a procedure:
a blank cued selection is ``phase3.json``. Tests written for the old roster
fallback still check what an assigned procedure does once it runs (limits,
records, refusals). They now stand for an operator who picks that procedure,
so they make the same choice explicitly through these helpers. Tests of the
choice itself are ``TaskSelectorTest`` in ``test_session_rules_wiring``.
"""

from dataclasses import replace
from pathlib import Path

from tmaze.core.session import session_plan
from tmaze.core.session.session_meta import MODE_PHASE3


def assigned(selection, roster_path):
    """``selection`` with a blank cued phase replaced by the roster's
    assignment for its animal; unchanged when the roster cannot say."""
    if selection is None or selection.task != MODE_PHASE3 or selection.phase:
        return selection
    try:
        registry, animal = session_plan._roster(
            Path(roster_path).read_bytes(), selection.animal, dry_run=True)
    except (OSError, ValueError):
        return selection
    return replace(selection, phase=registry.task_preset(animal) or "")


def operator_picks_assigned(phase3):
    """Make ``phase3`` (a Phase3ControlView) prepare each rat's assigned
    procedure whenever its procedure box is blank, as an operator following
    the roster would."""
    real = phase3._selection_now
    phase3._selection_now = lambda: assigned(real(), phase3._roster_path)
    phase3._selection_unassigned = real


def operator_uses_own_plan(phase3):
    """Undo ``operator_picks_assigned``: a blank box is Standard cued."""
    phase3._selection_now = phase3._selection_unassigned
