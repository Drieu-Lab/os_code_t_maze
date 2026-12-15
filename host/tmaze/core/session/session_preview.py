"""One upcoming experimental session, before any task can run (ADR-0291).

Call select on *each* selection event, even between screen refreshes. After
an edit or Stop, refresh from the files and current raw port declarations.
Only a successful refresh publishes a preview. No running task or writes.
"""

from __future__ import annotations

import random
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

from tmaze.core import rules_tab
from tmaze.core.phase3 import phase3_config as p3, settings_source
from tmaze.core.phase3.phase3_log import Phase3Log, Phase3StateSnapshot
from tmaze.core.phase3.trial_sequence import TrialSequence
from tmaze.core.session import session_plan
from tmaze.core.session.session_meta import MODE_PHASE3
from tmaze.core.session.session_plan import (
    InvalidAssignment, Selection, SessionEdits, SessionPlan,
)


@dataclass(frozen=True)
class Schedule:
    """Both ribbons and Planned trials can read the same unarmed snapshot.
    Probe draws are eligibility thresholds, never predictions of actual starts."""
    state: Phase3StateSnapshot
    probe_windows: tuple[tuple[int, int], ...]
    provisional: bool


def initial_schedule(plan: SessionPlan, seed: int) -> Schedule:
    """Same initial rows for preview and the archived-plan check (ADR-0292)."""
    values = plan.values()
    cfg = values["config"]
    trials = p3.to_trial_config(cfg)
    sequence = TrialSequence(trials, seed=seed)
    side = next(row for row in values["settings"] if row["setting"] == settings_source.SIDE_KEY)
    # The log constructor only peeks at the plan. Never commit trial 1,
    # create a live controller or write the table during preview.
    table = Phase3Log(sequence, animal=plan.selection.animal, session_start_iso="",
                      stimulus=p3.to_cue_stimulus(cfg), high_tone_is_left_source=side["source"],
                      return_enabled=p3.to_cue_params(cfg).return_enabled,
                      reward_incorrect=cfg["reward"]["reward_incorrect"])
    windows = trials.probe.windows if trials.probe else ()
    state = table.snapshot(0, armed=False)
    # The intervention generator can be selected with both corrections off.
    provisional = state.debias_enabled or state.alt_enabled or bool(windows)
    return Schedule(state, windows, provisional)


@dataclass(frozen=True)
class Preview:
    usual: SessionPlan
    proposed: SessionPlan
    schedule: Schedule | None
    # A delayed editor callback must not edit a new draft, even A -> B -> A.
    _editor: object = field(compare=False, repr=False)

    @property
    def display_key(self):
        """Live progress alone misses e.g. reversed mapping with the same seed."""
        return self.proposed, self.schedule.state.seed if self.schedule else None

    def comparison(self):
        """Setting -> (usual row, proposed row), including sources, derived
        widths and inactive fields. An absent row is distinct from value null."""
        usual = {r["setting"]: r for r in self.usual.values()["settings"]}
        proposed = {r["setting"]: r for r in self.proposed.values()["settings"]}
        return {key: (usual.get(key), proposed.get(key)) for key in usual | proposed}


def _draw_seed():
    return random.randint(1, 0xFFFFFFFF)  # same nonzero 32-bit draw as New (ADR-0285)


class SessionPreview:
    """Temporary edits for one selection. Keep the original
    selector (blank means follow the roster), not the resolved preset name."""

    def __init__(self, *, host: Path, roster: Path, draw_seed=_draw_seed, dry_run=False):
        self._host = host
        self._roster = roster
        self._dry_run = dry_run
        self._draw_seed = draw_seed
        self._selection = None
        self._procedure_animal = None
        self.stop()

    def stop(self):
        """Even an immediate repeat for the same animal is a new session."""
        self.current = None
        self._editor = object()
        self._owner = None
        self._changes = {}
        self._pin = self._seed = None

    def select(self, selection: Selection | None):
        if selection != self._selection:
            self.stop()
            self._selection = selection
            self._procedure_animal = None

    def _check_editor(self, shown):
        if shown._editor is not self._editor:
            raise ValueError("The selection or session changed; refresh before editing")

    def edit(self, shown: Preview, changes: dict, *, replace=False):
        """Keep invalid draft values for correction, never the prior plan."""
        self._check_editor(shown)
        self.current = None
        if replace:
            # The shaping form submits all differences, including reversions.
            self._changes.clear()
        for path, mode in changes.items():
            if path.startswith("rules.") and path.endswith(".debias.mode"):
                # Drop earlier edits to now-hidden counts. An explicit
                # contradictory batch still goes through validation (0293).
                for key in rules_tab.DEBIAS_NUMBER_BOXES:
                    if key not in rules_tab.active_counts(mode):
                        self._changes.pop(path.removesuffix("mode") + key, None)
        self._changes.update(deepcopy(changes))

    def undo(self, shown: Preview, path: str):
        """Return just this setting to the procedure's current value."""
        self._check_editor(shown)
        self.current = None
        self._changes.pop(path, None)

    def reset(self, shown: Preview):
        self._check_editor(shown)
        self.current = None
        self._editor = object()
        self._changes.clear()
        if self._pin is not None:
            self._seed = self._pin

    def new_seed(self, shown: Preview):
        self._check_editor(shown)
        if shown.schedule is None:
            raise ValueError("Only cued sessions have a trial schedule")
        self.current = None
        self._seed = self._draw_seed()

    def refresh(self, *, loaded: dict[int, str], read_edits=None) -> Preview:
        """Resolve identity before asking an editor to parse unfinished numbers.

        read_edits submits the form through edit() only while it still belongs
        to this animal and procedure. Use the same roster read for preparation.
        """
        previous = self.current
        self.current = None
        if self._selection is None:
            raise ValueError("Select an animal and task")
        try:
            assignment = session_plan.resolve_assignment(
                self._selection, self._roster, dry_run=self._dry_run)
            resolved, _, _ = assignment
            if self._selection.task == MODE_PHASE3 and self._selection.phase:
                # A repeat keeps the explicit procedure, not the session edits.
                # Bind it before other checks: even a failed preview must not
                # transfer it when an alias changes animals (ADR-0294).
                if self._procedure_animal not in (None, resolved.animal):
                    raise InvalidAssignment("Animal changed; clear the explicit procedure")
                self._procedure_animal = resolved.animal
            if read_edits is not None:
                if self._owner != resolved:
                    raise InvalidAssignment("Animal or procedure changed")
                read_edits()
            edits = SessionEdits(self._owner, self._changes) if self._owner else None
            usual, proposed = session_plan.prepare_pair(
                assignment, host=self._host, loaded=loaded, edits=edits)
        except InvalidAssignment as exc:
            # Even an invalid intermediate assignment ends the previous draft.
            self.stop()
            raise InvalidAssignment(f"{exc}; session edits cleared") from exc
        if previous is not None and previous.proposed == proposed and previous.usual == usual:
            self.current = previous
            return previous
        if usual.selection != self._owner:
            self.stop()
            self._owner = usual.selection
        values = proposed.values()
        # A value edited back to usual is not a lasting override on refresh.
        self._changes = values["edits"]
        schedule = None
        if proposed.selection.task == MODE_PHASE3:
            pin = p3.resolve_seed(values["config"])
            if self._seed is None or pin != self._pin:
                self._pin = pin
                self._seed = pin if pin is not None else self._draw_seed()
            schedule = initial_schedule(proposed, self._seed)
        # A redraw must also replace the callbacks bound to the older values.
        self._editor = object()
        self.current = Preview(usual, proposed, schedule, self._editor)
        return self.current

    def matches_start(self, shown: Preview, selection: Selection, loaded: dict[int, str]) -> bool:
        """Rebuild from current inputs without changing the displayed draft (ADR-0295).

        Compare even the input bytes and the original draw, never a live
        trial table which may already contain adaptations before DC06d.
        """
        # The typed spelling may be an alias. Check the explicit procedure
        # choice here, then compare canonical identities from the roster.
        if self.current is not shown or selection.phase != self._selection.phase:
            return False
        assignment = session_plan.resolve_assignment(selection, self._roster, dry_run=self._dry_run)
        if assignment[0] != self._owner:
            return False
        usual, proposed = session_plan.prepare_pair(
            assignment, host=self._host, loaded=loaded,
            edits=SessionEdits(self._owner, self._changes))
        if usual != shown.usual or proposed != shown.proposed:
            return False
        if selection.task == MODE_PHASE3:
            return self._seed is not None and initial_schedule(proposed, self._seed) == shown.schedule
        return shown.schedule is None
