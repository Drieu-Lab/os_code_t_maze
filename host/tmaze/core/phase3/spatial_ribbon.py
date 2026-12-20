"""
spatial_ribbon.py - display columns for the Rig view's spatial trial ribbon.

A pure, Tk-free helper that turns a published ``Phase3StateSnapshot`` into one
:class:`RibbonColumn` per planned trial, for the camera-led Rig view
(docs/decisions/0330). Each column reads stimulus, target, choice and score
together: a ring marks the cued side, a dot the observed choice (they coincide
on a correct choice), right above left as on the Metrics raster. A separate
probe band tells the drawn start, the trial that fired the probe (its reward
withheld) and the follow-up probe trials apart, so correctness and reward
omission read independently.

Everything comes from the snapshot the rig already publishes (the same rows the
older ribbon, Metrics and the trial CSV use); nothing is recomputed from the
screen. Trial numbers here are the 1-based trial numbers of the trial CSV.

Headless tests: python -m unittest tests.test_spatial_ribbon
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional, Tuple

from tmaze.core.cue_command import CueStimulus, format_rate
from tmaze.core.phase3.phase3_log import Phase3StateSnapshot
from tmaze.core.phase3.phase3_ribbon import all_ribbon_rows
from tmaze.core.phase3.phase3_task import ABANDONED, CORRECT, INCORRECT, UNCUED
from tmaze.core.phase3.trial_sequence import HIGH
from tmaze.core.session.session_notes import trial_number

WIDE_TRIALS = 21
COMPACT_TRIALS = 11

# Score cell text. A skipped or uncued trip is not a wrong choice (ADR-0058,
# 0171), so it gets a word, never the error mark.
SCORE_CORRECT = "\u2713"
SCORE_ERROR = "\u00d7"
SCORE_SKIPPED = "skip"
SCORE_UNCUED = "no cue"

# Probe band states.
BAND_NONE = ""
BAND_DONE = "done"          # a probe trial that has been scored
BAND_PLANNED = "planned"    # a probe trial still to come (provisional)


@dataclass(frozen=True)
class RibbonColumn:
    """What one trial's column shows. ``target`` / ``chosen`` are LEFT/RIGHT or
    None; ``cue`` is "" when hidden or unknown."""
    trial: int
    is_current: bool
    resolved: bool
    cue: str
    target: Optional[str]
    chosen: Optional[str]
    score: str
    probe_tag: str
    probe_band: str
    corrective: bool
    detail: str


def cue_unit(state: Optional[Phase3StateSnapshot]) -> str:
    """The cue row's unit: kHz for tones, Hz (modulation rate) for AM noise."""
    stim = getattr(state, "stimulus", None) or CueStimulus()
    return "Hz" if stim.is_am else "kHz"


def cue_value(state: Phase3StateSnapshot, label: str, *, exact: bool = False) -> str:
    """Tone frequency in kHz or AM rate in Hz. Only narrow cells round tones."""
    stim = getattr(state, "stimulus", None) or CueStimulus()
    if stim.is_am:
        return format_rate(stim.rate_for(label))
    hz = state.high_tone_hz if label == HIGH else state.low_tone_hz
    khz = hz / 1000.0
    return format_rate(khz if exact else round(khz, 1))


def window(total: int, center: int, width: int) -> Tuple[int, int]:
    """The first and last 1-based trial of a ``width``-trial window centred on
    ``center``, clamped to the plan (fewer trials than ``width`` shows them all)."""
    if total <= 0:
        return (1, 0)
    radius = width // 2
    if total <= width:
        return (1, total)
    center = max(1 + radius, min(total - radius, center))
    return (center - radius, center + radius)


def _probe_marks(state: Phase3StateSnapshot) -> Tuple[set, List[int]]:
    starts = {int(t) for t in getattr(state, "probe_start_trials", ()) if t}
    fired = sorted(int(t) for t in getattr(state, "probe_fired_trials", ()) if t)
    return starts, fired


def _probe_tag(trial: int, probe: bool, resolved: bool, trigger: bool,
               starts: set, fired: List[int]) -> Tuple[str, str]:
    if trigger or trial in fired:
        return "Start", BAND_DONE if resolved else BAND_PLANNED
    if probe:
        before = [f for f in fired if f < trial]
        n = trial - before[-1] if before else 0
        label = f"P{n}" if n else "P"
        if resolved:
            return label, BAND_DONE
        return label + "?", BAND_PLANNED
    if trial in starts:
        return "Draw", BAND_NONE
    return "", BAND_NONE


def _score(outcome: Optional[str]) -> str:
    if outcome == CORRECT:
        return SCORE_CORRECT
    if outcome == INCORRECT:
        return SCORE_ERROR
    if outcome == ABANDONED:
        return SCORE_SKIPPED
    if outcome == UNCUED:
        return SCORE_UNCUED
    return ""


def _side_letter(side: Optional[str]) -> str:
    return {"LEFT": "L", "RIGHT": "R"}.get(side or "", "?")


def ribbon_columns(state: Optional[Phase3StateSnapshot], *,
                   reveal_upcoming: bool = True) -> List[RibbonColumn]:
    """One column per planned trial (empty when there is no plan).

    With ``reveal_upcoming`` off, the current and later trials hide their cue
    and target so the operator can watch without knowing what comes next; the
    probe band still shows where a probe is planned."""
    rows = all_ribbon_rows(state)
    if not rows:
        return []
    starts, fired = _probe_marks(state)
    unit = cue_unit(state)
    current = max(0, min(state.current_index, state.total - 1))
    columns = []
    for i, row in enumerate(rows):
        raw = state.rows[i]
        trigger = (getattr(raw, "probe_trigger", None) == "1")
        shown = row.resolved or i < current or reveal_upcoming
        cue = cue_value(state, row.choice_cue) if shown and row.choice_cue else ""
        target = row.choice_side if shown else None
        score = _score(row.outcome)
        tag, band = _probe_tag(row.trial, row.probe, row.resolved, trigger,
                               starts, fired)
        if shown and cue:
            what = f"{cue} {unit} \u2192 {_side_letter(row.choice_side)}"
        else:
            what = "cue hidden"
        if row.resolved and row.chosen_arm:
            result = f"chose {_side_letter(row.chosen_arm)} \u00b7 " + {
                SCORE_CORRECT: "correct", SCORE_ERROR: "error"}.get(score, score)
        elif score:
            result = score
        elif row.is_current:
            result = "unscored"
        else:
            result = "plan only"
        extra = []
        if tag == "Start":
            extra.append("probe start, reward withheld")
        elif tag == "Draw":
            extra.append("probe draw")
        elif tag:
            extra.append(f"probe {tag}")
        if row.corrective:
            extra.append("corrective block")
        detail = " \u00b7 ".join([f"Trial {row.trial}", what, result] + extra)
        columns.append(RibbonColumn(
            trial=row.trial, is_current=row.is_current, resolved=row.resolved,
            cue=cue, target=target, chosen=row.chosen_arm, score=score,
            probe_tag=tag, probe_band=band, corrective=row.corrective,
            detail=detail))
    return columns


def probe_status(state: Optional[Phase3StateSnapshot]) -> str:
    """One line on the probe: off, waiting for its draw, waiting for an eligible
    correct choice, running, or complete."""
    if state is None or not getattr(state, "probe_enabled", False):
        return "Probe off"
    starts = tuple(getattr(state, "probe_start_trials", ()) or ())
    fired = tuple(getattr(state, "probe_fired_trials", ()) or ())
    windows = tuple(getattr(state, "probe_windows", ()) or ())
    if not starts:
        return "No probe window"
    parts = []
    for i, start in enumerate(starts):
        span = (f"window {windows[i][0]}\u2013{windows[i][1]} \u00b7 "
                if i < len(windows) else "")
        f = fired[i] if i < len(fired) else 0
        if f:
            later = [t for t in fired[i + 1:] if t]
            state_text = _fired_text(state, f, later[0] if later else None)
        elif state.current_index + 1 >= start:
            state_text = "awaiting an eligible correct choice"
        else:
            state_text = "not reached"
        parts.append(f"{span}drawn {start} \u00b7 {state_text}")
    text = "; ".join(parts)
    if not getattr(state, "probe_armed", True):
        text += " \u00b7 turned off"
    return "Probe " + text


def _fired_text(state: Phase3StateSnapshot, fired: int,
                next_fired: Optional[int] = None) -> str:
    """Follow-ups of the probe started at ``fired``, stopping before the next
    window's start so two windows are not counted together."""
    probe_rows = [r for r in state.rows if r.trial > fired and r.probe == "1"
                  and (next_fired is None or r.trial < next_fired)]
    done = sum(1 for r in probe_rows if r.outcome is not None)
    running = (next_fired is None
               and getattr(state, "probe_state", "NORMAL") == "ACTIVE")
    planned = len(probe_rows) + (
        int(getattr(state, "probe_upcoming", 0) or 0) if running else 0)
    if running:
        return f"started {fired} \u00b7 {done} of {max(planned, done)} follow-ups"
    return f"started {fired} \u00b7 {done} follow-ups done"


def marked_trials(trial_indices: Iterable[Optional[int]]) -> set:
    """1-based trial numbers from notes' 0-based ``trial_index`` values."""
    numbers = (trial_number(i) for i in trial_indices)
    return {n for n in numbers if n is not None}
