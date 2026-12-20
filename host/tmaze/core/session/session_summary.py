"""
session_summary.py - the per-session behavioral summary (pure core).

At the end of a recording session the operator wants a short, plain answer to
"what did the animal actually do this session?" - the accuracy it reached, how
side-biased it was, how much of the time it ran up the stem vs took a denied
non-stem shortcut, how far it ran, and so on. The raw per-trial Phase 3 CSV
(docs/decisions/0047) already holds everything needed to recompute that offline,
but nothing writes the ready-made summary; a human has to reprocess the CSV.

This core builds that summary. It FOLDS two already-computed readouts - the Phase
3 cued-task stats (``phase3_stats.Phase3Stats`` over the published table,
docs/decisions/0052) and the live locomotor/compliance stats
(``behavior_stats.BehaviorSnapshot``, docs/decisions/0032) - plus a little session
metadata into one ``SessionSummary``, which renders to (a) machine-readable JSON
for reanalysis and (b) a compact human-readable text block. It does NOT recompute
the stats cores' measures: those cores stay the single source of truth, this only
selects, labels, and serialises their fields (see docs/decisions/0071).

Additions widen the summary to be self-contained:
  - it carries the operator's ``notes`` for the session - now an ordered list of
    TIMESTAMPED entries (``session_notes.NoteEntry`` dicts: iso/mono/trial_index/
    text/tag/count/edited_iso), not the single free-text string of ADR-0073, so
    each note is an event on the shared timeline (docs/decisions/0074), and
  - it folds a copy of the Phase 3 task params that shape interpretation
    (``params``: sequence/cue/reward knobs, saved per session in
    ``config/phase3.json``) and derives an ESTIMATED task-reward water volume
    from the rewarded + top-up pulse counts at the configured pulse width via the
    shared ``reward_volume`` calibration (docs/decisions/0019). Like the existing
    ``duration_s``, the water figure is a session-level scalar this formatter
    derives from its inputs; it is not one of the two stats cores' measures.

    Reward water reaches the animal through two channels the summary reports
    SEPARATELY and never merges: ``estimated_water`` is the automatic TASK reward
    above; ``manual_water`` is the rare OPERATOR reward (the GUI "Solenoid test"
    button). They are disjoint and therefore additive - the day's reward intake is
    ``estimated_water + manual_water``. The shell attributes operator dispenses at
    their source and passes their ``(port, pulse_ms)`` as ``manual_pulses``; it does NOT
    read them off the wire, because the firmware echoes task and operator fires
    identically as ``REWARD,MANUAL`` and so the wire cannot tell them apart
    (docs/decisions/0084, supersedes 0078).

The thin ``session_controller.py`` shell calls :func:`build_summary` on Session
Stop and writes the two files into the session's ``summary/`` folder; this module
does no file I/O, imports no Tk/serial, and is headlessly testable like the other
pure cores (``session_log.py`` / ``phase3_stats.py``).

Scope note. Both inputs are "since Phase 3 was armed", not "since Session Start":
``published_state()`` reflects the whole Phase 3 table since arm, and the
locomotor accumulator resets on the Phase 3 arm edge (docs/decisions/0052). In the
normal arm-then-Start-then-Stop workflow that equals the session, but not if the
operator ran trials before Start. Older recordings could also span several
Start/Stop cycles on one arm; Stop now ends the run (ADR-0287).
The summary records this via its ``scope`` field / header line; exact Start/Stop-
window scoping is deferred (docs/future-work.md FW-0028).

Rules Shaping sessions (``session_mode="rules"``; docs/decisions/0245) have no
Phase 3 table. Their task water is the rule-fired reward pulses the shell counted
between Session Start and Stop (``rules_pulses``), reported in the same
``estimated_water`` block - with an explicit ``pulses: 0`` when no rule fired -
so the registry and the bundle checker read one field for both session kinds.

From docs/decisions/0309 (no schema bump: same keys) the shell also passes
the recording's classified delivery ledger, and ``estimated_water.ul`` of
both tasks is then the ledger's supported task volume - each sent command's
volume frozen at Start, nothing for an uncalibrated valve - rather than the
counts re-estimated on the current curve. ``pulses`` and ``by_ms`` still
count the task's sends. A Rules summary's ``session_limit.rewards`` counts
reward events (sent ``prime`` / ``first_reward`` on center R2), no longer
the free reward's top-ups.

Headless tests: python -m unittest test_session_summary.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime

from tmaze.core.timeutil import now_iso
from typing import Any, Dict, List, Optional, Tuple, TYPE_CHECKING

from tmaze.core.cue_command import (
    FAST_LABEL, SLOW_LABEL, STIM_AM_NOISE, format_rate)
from tmaze.core.reward import progression, reward_volume
from tmaze.core.reward.reward_calibration import (
    liquid_label, normalize_liquid, normalize_port)
from tmaze.core.session import session_limit, session_notes
from tmaze.core.session.session_meta import MODE_FREE, MODE_PHASE3, MODE_RULES

if TYPE_CHECKING:  # type-only imports - no runtime coupling to the stats cores
    from tmaze.core.behavior_stats import BehaviorSnapshot
    from tmaze.core.phase3.phase3_stats import Phase3Stats
    from tmaze.core.reward.reward_accounting import RewardAccount

# Bump when the summary JSON layout changes so an offline reader can branch on it.
# v2 adds the operator ``notes``, the folded ``task_params``, and the estimated
# water block (docs/decisions/0073). v3 changes ``notes`` from a single string to
# an ordered list of timestamped entry objects (docs/decisions/0074). v4 adds the
# ``manual_water`` figure - a sibling to ``estimated_water`` (docs/decisions/0078).
# v5 keeps the ``manual_water`` key but corrects what feeds it: only OPERATOR
# GUI-button reward dispenses, collected at their source, so it is disjoint from
# and additive with the task estimate. v4 wrongly counted task reward too, because
# the firmware echoes task and operator fires identically as REWARD,MANUAL
# (docs/decisions/0084, supersedes 0078). v6 makes ``estimated_water`` exact under a
# mid-run pulse-width change: when the Phase 3 stats carry the per-width pulse tally
# (``reward_pulses_by_ms``) the block sums volume PER WIDTH and gains a ``by_ms``
# breakdown (``pulse_ms`` then lists the widths); a pre-magnitude session still uses
# the single configured width (docs/decisions/0110). v7 adds ``pre_start_trials`` -
# the count of trials whose ``trial_start_iso`` precedes ``session_t0`` because
# Phase 3 was armed and run before Session Start (the arm-before-Start scope; L7).
# v8 adds ``session_cap`` - the trial/minute cap the session ran under and, when
# it fired, which limit ended the session and when (docs/decisions/0190) - and
# ``water_target`` - the earned water against the animal's daily target and the
# supplement still owed (docs/decisions/0191); both None when not applicable.
# v9 adds ``reward_liquid`` + ``reward_port`` - the liquid in the line and the
# task reward port - and computes both water figures on THAT curve (operator
# pulses each at their own port) instead of always assuming 10% sucrose at the
# center port (docs/decisions/0238). A v8 summary was computed on that assumption.
# v10 adds ``session_mode`` (phase3 / rules) and, for a Rules Shaping session,
# fills ``estimated_water`` from the rule-fired pulses counted between Session
# Start and Stop - a definite block even at 0 pulses (docs/decisions/0245). A
# Phase 3 summary is otherwise unchanged from v9.
# v11: after a Restart during the recording, ``estimated_water`` (``ul`` and
# ``pulses``) and ``water_target`` also count the runs the Restart ended, listed
# under ``estimated_water.earlier_runs``; before, both covered the last run only
# (docs/decisions/0262).
# v12: a Rules Shaping summary's ``estimated_water`` adds ``first_reward_pulses``
# - how many of its ``pulses`` were the profile's one-off first reward and its
# top-ups (already counted in ``pulses`` and ``ul``; docs/decisions/0272). A
# Phase 3 summary has the same contents as in v11 (only the version differs).
# v13: a Rules Shaping summary adds ``session_limit`` - the profile's limit the
# recording ran under (``max_rewards`` / ``max_minutes``, None = no limit of
# that kind), the rewards it counted and, when it fired, ``reached`` (which
# side, when, after how many rewards); None when the profile had no limit
# (docs/decisions/0273). A Phase 3 summary has no such key; its contents are
# as in v12 (only the version differs).
# v14: ``session_mode`` may be ``free`` - a Free Recording with no task: scope
# "Session Start to Stop", ``estimated_water`` None (no task reward), only the
# hand-given ``manual_water`` (docs/decisions/0284). Phase 3 and Rules
# summaries have the same contents as in v13 (only the version differs).
# v15: a Phase 3 or Rules summary adds ``training_clock`` when the task kept
# one (docs/decisions/0301): the limit, which side ended training and when,
# the active training time against the whole elapsed time, every pause with
# its cause, and the time observed after the limit. Offsets are seconds from
# Start. Older summaries have no such key. The count limit uses the non-probe
# scored trials (cued) or the counted rewards (rules); other scored choices
# are in ``cued_task``.
# v16: ``manual_water`` adds ``unknown_pulses`` (R2 presses on a valve with no
# declared liquid or no measured curve, counted in ``pulses`` but not in ``ul``)
# and ``other_valve_pulses`` (sent R1/R3 presses, liquid and volume unknown, not
# in ``pulses``) (docs/decisions/0307). Older summaries estimated every R2 press
# on the center liquid's curve and did not count R1/R3.
# v17: a Rules summary adds ``progression`` (docs/decisions/0310): for a
# procedure whose plan saved a benchmark, the earned rewards within its window
# of training time, the time observed and the saved benchmark, with no
# verdict; None when the procedure has no benchmark. Phase 3 and Free
# summaries have the same contents as in v16.
# v18 adds ``delivery_record`` (docs/decisions/0313): the closed ledger's row
# and uncertain counts, whether the file was saved after its last change,
# and whether task water came from it. From v16 a reader treats a ledger
# that disagrees with it, or a summary without it, as possibly missing
# deliveries (v16-17 were written only on the dev branch).
SCHEMA_VERSION = 18

# Both inputs are measured from the Phase 3 arm edge, not Session Start (see the
# module docstring + docs/future-work.md FW-0028); recorded so a reader knows what
# window the numbers cover.
SCOPE = "since Phase 3 arm"
# A Rules Shaping session's water is counted over the recording itself, as is
# a Free Recording's (docs/decisions/0284).
SCOPE_RULES = "Session Start to Stop"


@dataclass
class SessionSummary:
    """A session's behavioral summary: metadata + the two stat readouts.

    ``cued`` / ``locomotor`` are the frozen readouts from the two stats cores (or
    None when that half wasn't available). ``duration_s`` is derived from the
    wall-clock anchors when both are present. Renders to JSON (reanalysis) or a
    human-readable text block; it holds the readouts by reference and only
    formats them, so the stats cores remain the single source of truth.
    """
    session_id: str
    animal: str
    t0: Dict[str, Any]
    t_end: Optional[Dict[str, Any]]
    # The reward liquid in the line (canonical token, e.g. "sucrose_10pct") and
    # the task reward port ("center"/"left"/"right"); both water figures are
    # computed on this (port, liquid) calibration curve (docs/decisions/0238).
    reward_liquid: str
    reward_port: str
    cued: Optional["Phase3Stats"] = None
    locomotor: Optional["BehaviorSnapshot"] = None
    seed: Optional[int] = None
    tones: Dict[str, Any] = field(default_factory=dict)
    # The Phase 3 task params that shape interpretation (sequence/cue/reward
    # knobs), folded as a copy from the session's config/phase3.json so the
    # summary is self-contained (docs/decisions/0073); {} when unavailable.
    params: Dict[str, Any] = field(default_factory=dict)
    # Operator notes / interventions for the session as an ordered list of
    # timestamped entries (session_notes.NoteEntry dicts; docs/decisions/0074);
    # [] when none were recorded.
    notes: List[Dict[str, Any]] = field(default_factory=list)
    # ``(port, pulse_ms)`` of each OPERATOR reward dispense (the GUI "Solenoid
    # test" reward button) fired during the session. The shell collects these at
    # their source (docs/decisions/0084) - NOT off the wire, since task and
    # operator fires echo identically as REWARD,MANUAL - and this core totals them
    # into the ``manual_water`` figure, each on its own port's curve
    # (docs/decisions/0238), or with its own volume as a third item, None when
    # that valve is uncalibrated (docs/decisions/0307). [] when none occurred.
    manual_pulses: List[tuple] = field(default_factory=list)
    other_valve_pulses: int = 0
    # Count of trials whose start stamp precedes session_t0 - i.e. run while Phase
    # 3 was armed BEFORE Session Start (docs/decisions/0066; review finding L7).
    # None when unknown (no rows / no anchor); 0 in the normal arm-then-Start flow.
    pre_start_trials: Optional[int] = None
    # The session cap this session ran under (docs/decisions/0190):
    # ``{enabled, max_trials, max_minutes, reached}`` where ``reached`` is None
    # (the operator stopped first) or ``{reason, iso, trial_index, completed,
    # elapsed_s}`` naming the limit that fired. None for a pre-cap session.
    session_cap: Optional[Dict[str, Any]] = None
    # Earned task water against the animal's daily target (docs/decisions/0191):
    # ``{daily_water_ml, earned_ml, fraction, supplement_ml}`` (see
    # ``session_cap.water_target_summary``); None when the animal has no recorded
    # daily target. ``supplement_ml`` is target - earned, zero on a perfect day.
    water_target: Optional[Dict[str, Any]] = None
    # ``{runs, ul, pulses}`` of the runs a Restart ended during the recording,
    # added to ``estimated_water`` (docs/decisions/0262); None when none.
    restart_water: Optional[Dict[str, Any]] = None
    # Which kind of session this is (session_meta's labels: "phase3" / "rules";
    # docs/decisions/0245). It decides where ``estimated_water`` comes from.
    session_mode: str = MODE_PHASE3
    # ``(port, pulse_ms)`` of each RULE-FIRED reward pulse that reached the wire
    # between Session Start and Stop of a Rules Shaping session; the shell
    # counts them where they are sent. Unused in a Phase 3 session.
    rules_pulses: List[Tuple[str, float]] = field(default_factory=list)
    # How many of ``rules_pulses`` were the profile's one-off first reward and
    # its top-ups (docs/decisions/0272); 0 in a Phase 3 session.
    rules_first_reward_pulses: int = 0
    # A Rules Shaping recording's session limit (docs/decisions/0273):
    # ``{max_rewards, max_minutes, rewards, reached}``; None when the profile
    # had none. Unused in a Phase 3 session.
    session_limit: Optional[Dict[str, Any]] = None
    # The training clock's saved block (``TrainingClock.record``; ADR-0301);
    # None when the task kept none.
    training_clock: Optional[Dict[str, Any]] = None
    # The recording's delivery ledger, classified (reward_accounting.account;
    # docs/decisions/0309). When set, task water is the ledger's supported
    # volume, frozen per delivery at Start; None (no ledger) keeps the
    # estimate from counts on the current curve. Not written to the JSON.
    reward_account: Optional["RewardAccount"] = None
    # The benchmark the Rules plan saved at Start (``progression.saved_
    # benchmark``); None when the procedure has none (docs/decisions/0310).
    benchmark: Optional[Dict[str, Any]] = None
    # What the delivery ledger held at Stop and whether that was saved
    # (``delivery_record_block``; docs/decisions/0313). None when the
    # recording had no ledger.
    delivery_record: Optional[Dict[str, Any]] = None
    generated_iso: Optional[str] = None
    schema_version: int = SCHEMA_VERSION
    scope: str = SCOPE

    # ------------------------------------------------------------- derived
    @property
    def duration_s(self) -> Optional[float]:
        """Session span in seconds from the wall-clock anchors, or None if the
        end anchor is missing/unparseable."""
        try:
            start = float(self.t0.get("wall"))
            end = float(self.t_end.get("wall")) if self.t_end else None
        except (TypeError, ValueError, AttributeError):
            return None
        if end is None:
            return None
        return max(0.0, end - start)

    @property
    def estimated_water(self) -> Optional[Dict[str, Any]]:
        """Estimated water delivered by TASK rewards this session, or None if the
        cued stats or the reward pulse width aren't available.

        Counts the correct-choice prime pulses (``cued.rewarded``) plus the lick
        top-up pulses (``cued.topups``) - both from the Phase 3 stats core, not
        recomputed here - converted to microliters via the shared ``reward_volume``
        bench calibration (docs/decisions/0019). Those counts include reward the
        animal drank on a trial later Repeated/Backed (superseded attempts), so an
        edited rewarded trial is not undercounted (docs/decisions/0172; L1). This
        is an ESTIMATE of
        task-delivered reward only: operator/manual pulses are not counted here -
        they are the separate ``manual_water`` channel (docs/decisions/0073/0084) -
        so on its own it can undercount the day's true intake.

        When the stats core carries the PER-WIDTH pulse tally
        (``cued.reward_pulses_by_ms``; docs/decisions/0110), the volume is summed
        per width (``reward_volume_ul(width) * count``) - EXACT even under a mid-run
        pulse-width change, since dispensed volume is non-linear in width. A
        pre-magnitude session (empty tally) falls back to the single configured
        ``reward_pulse_ms`` for every pulse, the pre-0110 behaviour.

        A Rules Shaping session has no cued stats: its figure is the rule-fired
        pulses (:meth:`_rules_water`; docs/decisions/0245).

        When a Restart ended earlier runs during the recording, their water
        (``restart_water``) is added to ``ul`` and ``pulses`` and listed under
        ``earlier_runs``; the other fields describe the last run only
        (docs/decisions/0262)."""
        if self.session_mode == MODE_RULES:
            return self._rules_water()
        if self.session_mode == MODE_FREE:
            return None   # no task gives reward (docs/decisions/0284)
        run = self._run_water()
        earlier = self.restart_water
        if not earlier:
            return run
        ul = float(earlier.get("ul") or 0.0)
        pulses = int(earlier.get("pulses") or 0)
        out = dict(run) if run else {"ul": 0.0, "pulses": 0, "rewarded": 0,
                                     "topups": 0, "pulse_ms": None,
                                     "per_pulse_ul": None}
        out["ul"] = round(out["ul"] + ul, 1)
        out["pulses"] += pulses
        out["earlier_runs"] = {"runs": int(earlier.get("runs") or 0),
                               "ul": round(ul, 1), "pulses": pulses}
        return out

    def _run_water(self) -> Optional[Dict[str, Any]]:
        """The last run's task water from the cued stats (see
        :attr:`estimated_water`)."""
        if self.cued is None:
            return None
        rewarded = int(getattr(self.cued, "rewarded", 0) or 0)
        topups = int(getattr(self.cued, "topups", 0) or 0)
        by_ms = getattr(self.cued, "reward_pulses_by_ms", None) or {}

        if by_ms:
            total_ul = 0.0
            pulses = 0
            widths = sorted(by_ms.items(), key=lambda kv: _as_float(kv[0]))
            for width_str, count in widths:
                w = _as_float(width_str)
                if w <= 0 or count <= 0:
                    continue
                total_ul += self._task_pulse_ul(w) * count
                pulses += count
            if pulses == 0:
                return None
            total_ul = self._ledger_task_ul(total_ul)
            display = (widths[0][0] if len(widths) == 1
                       else ",".join(w for w, _ in widths))
            return {
                "ul": round(total_ul, 1),
                "pulses": pulses,
                "rewarded": rewarded,
                "topups": topups,
                "pulse_ms": display,
                "per_pulse_ul": round(total_ul / pulses, 1),
                "by_ms": {w: c for w, c in widths},
            }

        # Fallback (pre-magnitude session): one configured width for every pulse.
        pulse_raw = self.params.get("reward_pulse_ms")
        try:
            pulse_ms = float(pulse_raw)
        except (TypeError, ValueError):
            return None
        if pulse_ms <= 0:
            return None
        pulses = rewarded + topups
        per_pulse = self._task_pulse_ul(pulse_ms)
        total_ul = self._ledger_task_ul(per_pulse * pulses)
        return {
            "ul": round(total_ul, 1),
            "pulses": pulses,
            "rewarded": rewarded,
            "topups": topups,
            "pulse_ms": pulse_raw,
            "per_pulse_ul": round(total_ul / pulses, 1) if pulses else round(per_pulse, 1),
        }

    def _ledger_task_ul(self, estimate: float) -> float:
        """The ledger's supported task volume when the shell passed an
        account, else ``estimate`` (docs/decisions/0309)."""
        if self.reward_account is None:
            return estimate
        return float(self.reward_account.task.supported_ul)

    def _rules_water(self) -> Dict[str, Any]:
        """Water delivered by RULE-FIRED rewards in a Rules Shaping session
        (docs/decisions/0245): every pulse in ``rules_pulses``, each converted on
        its own port's curve for the session's liquid, like ``manual_water``.

        Always a definite block. A session in which no rule fired reports
        ``pulses: 0`` / ``ul: 0.0`` rather than None, because "the rat earned
        nothing" is a real answer here and the bundle checker compares this
        count with the reward pulses in the serial capture. ``by_ms`` is the
        pulse count per width, as in the Phase 3 block."""
        total = 0.0
        by_ms: Dict[str, int] = {}
        for port, ms in self.rules_pulses:
            total += reward_volume.reward_volume_ul(
                ms, port=port, liquid=self.reward_liquid)
            key = _ms_key(ms)
            by_ms[key] = by_ms.get(key, 0) + 1
        pulses = len(self.rules_pulses)
        total = self._ledger_task_ul(total)
        widths = sorted(by_ms.items(), key=lambda kv: _as_float(kv[0]))
        return {
            "ul": round(total, 1),
            "pulses": pulses,
            "pulse_ms": ",".join(w for w, _ in widths),
            "per_pulse_ul": round(total / pulses, 1) if pulses else None,
            "by_ms": {w: c for w, c in widths},
            # Already inside ``pulses`` / ``ul`` (docs/decisions/0272).
            "first_reward_pulses": int(self.rules_first_reward_pulses),
        }

    @property
    def manual_water(self) -> Dict[str, Any]:
        """Water delivered by OPERATOR reward dispenses this session (the GUI
        "Solenoid test" reward button).

        Totals the operator-fired pulses the shell collected at their source
        (docs/decisions/0084), each converted to microliters at its own pulse
        width via the shared ``reward_volume`` calibration (docs/decisions/0019).
        This is the channel the task estimate (``estimated_water``) deliberately
        excludes; the two are disjoint and additive, so the day's true task+manual
        intake reconciles as their sum. (v4/ADR-0078 fed this off the wire, which
        also swept in task reward - task and operator fires echo identically as
        REWARD,MANUAL - so it double-counted; v5 attributes at the source instead.)
        Always returns a definite figure (``0`` pulses / ``0.0`` uL when no manual
        dispenses occurred), unlike ``estimated_water`` which is None when it
        can't be computed. Each pulse is converted on ITS port's curve for the
        session's liquid (docs/decisions/0238).

        From docs/decisions/0307 the shell passes ``(port, pulse_ms, ul)``
        with the press's own volume from the valve grid and calibration frozen
        at Start; ``ul`` None = that valve is uncalibrated, so the press is
        counted in ``unknown_pulses`` and adds nothing to ``ul``.
        ``other_valve_pulses`` counts sent R1/R3 presses: a liquid the task
        never uses, of unknown volume, kept out of ``pulses`` (which the audit
        compares with the board's R2 ``REWARD`` lines)."""
        total = 0.0
        unknown = 0
        for entry in self.manual_pulses:
            if len(entry) > 2:
                if entry[2] is None:
                    unknown += 1
                else:
                    total += float(entry[2])
                continue
            port, ms = entry[0], entry[1]
            total += reward_volume.reward_volume_ul(
                ms, port=port, liquid=self.reward_liquid)
        return {"ul": round(total, 1), "pulses": len(self.manual_pulses),
                "unknown_pulses": unknown,
                "other_valve_pulses": int(self.other_valve_pulses)}

    @property
    def progression(self) -> Optional[Dict[str, Any]]:
        """Earned rewards inside the saved benchmark window (Rules only;
        docs/decisions/0310), or None with no benchmark."""
        if self.session_mode != MODE_RULES:
            return None
        return progression.earned_in_window(
            self.benchmark, self.reward_account,
            (self.t0 or {}).get("wall"), self.training_clock)

    def _task_pulse_ul(self, pulse_ms: float) -> float:
        """Volume (uL) of one task reward pulse on the session's (port, liquid)
        curve (docs/decisions/0238)."""
        return reward_volume.reward_volume_ul(
            pulse_ms, port=self.reward_port, liquid=self.reward_liquid)

    # -------------------------------------------------------------- JSON
    def as_dict(self) -> Dict[str, Any]:
        """The machine-readable summary as a plain dict (JSON-ready).

        Stat readouts are emitted verbatim (their own field names) so an offline
        reader gets every measure; fractions stay 0..1 (the text form does the
        percentage conversion for humans)."""
        out = {
            "schema_version": self.schema_version,
            "session_id": self.session_id,
            "session_mode": self.session_mode,
            "animal": self.animal,
            "seed": self.seed,
            "tones": self.tones,
            "task_params": self.params,
            "scope": self.scope,
            "t0": self.t0,
            "t_end": self.t_end,
            "duration_s": self.duration_s,
            "generated_iso": self.generated_iso,
            "cued_task": _stats_dict(self.cued),
            "reward_liquid": self.reward_liquid,
            "reward_port": self.reward_port,
            "estimated_water": self.estimated_water,
            "manual_water": self.manual_water,
            "water_target": self.water_target,
            "session_cap": self.session_cap,
            "pre_start_trials": self.pre_start_trials,
            "locomotion": _stats_dict(self.locomotor),
            "notes": self.notes,
            "delivery_record": self.delivery_record,
        }
        if self.session_mode == MODE_RULES:
            out["session_limit"] = self.session_limit
            out["progression"] = self.progression
        if self.training_clock is not None:
            out["training_clock"] = self.training_clock
        return out

    def render_json(self) -> str:
        """Render the summary as pretty JSON text (the shell writes it)."""
        return json.dumps(self.as_dict(), indent=2) + "\n"

    # -------------------------------------------------------------- text
    def render_text(self) -> str:
        """Render a compact, human-readable summary block (the shell writes it).

        Rates become percentages / per-minute figures; an empty measure shows as
        ``--``. Two sections mirror the two stats groups shown live in the
        behavior panel (docs/decisions/0052)."""
        lines = ["Session behavioral summary", "=" * 40]
        lines.append(f"Session:  {self.session_id}")
        lines.append(f"Animal:   {self.animal}")
        if self.seed is not None:
            lines.append(f"Seed:     {self.seed}")
        tone_line = _tone_line(self.tones)
        if tone_line:
            lines.append(f"{'Cues:' if _is_am(self.tones) else 'Tones:':<10}{tone_line}")
        lines.append(f"Start:    {_iso_of(self.t0)}")
        lines.append(f"End:      {_iso_of(self.t_end)}")
        lines.append(f"Duration: {_duration(self.duration_s)}")
        lines.append(f"Scope:    {self.scope}")
        cap_line = _cap_line(self.session_cap)
        if cap_line:
            lines.append(f"Cap:      {cap_line}")
        clock_line = _clock_line(self.training_clock)
        if clock_line:
            lines.append(f"Training: {clock_line}")
        # Flag the arm-before-Start case explicitly (L7): these trials' start
        # stamps precede session_t0, which an offline reader diffing against t0
        # would otherwise see as impossible negative offsets.
        if self.pre_start_trials:
            lines.append(
                f"          ({self.pre_start_trials} trial(s) started before "
                "Session Start; stamps precede session_t0)")

        if self.session_mode == MODE_RULES:
            # No Phase 3 table in a Rules Shaping session: one section with the
            # rule-fired reward water instead (docs/decisions/0245).
            lines.append("")
            lines.append("Rules shaping")
            lines.append("-" * 40)
            ports = sorted({p for p, _ in self.rules_pulses}) or [self.reward_port]
            lines.append(f"  Reward:      {liquid_label(self.reward_liquid)} "
                         f"at the {' + '.join(ports)} port"
                         f"{'s' if len(ports) > 1 else ''}")
            lines.append(f"  Water (est): {_rules_water_str(self.estimated_water)}")
            lines.append(f"  Limit:       {_limit_line(self.session_limit)}")
            earned = progression.text(self.progression)
            if earned:
                lines.append(f"  Earned in window: {earned}")
        elif self.session_mode == MODE_FREE:
            # No task: only the water given by hand (docs/decisions/0284).
            lines.append("")
            lines.append("Free recording (no task)")
            lines.append("-" * 40)
            lines.append(f"  Reward:      {liquid_label(self.reward_liquid)}, "
                         "given by hand only")
        else:
            lines.append("")
            lines.append("Task params")
            lines.append("-" * 40)
            lines.extend(_params_lines(self.params))

            lines.append("")
            lines.append("Cued task")
            lines.append("-" * 40)
            lines.extend(_cued_lines(self.cued, _cue_words(self.tones)))
            lines.append(f"  Reward:      {liquid_label(self.reward_liquid)} "
                         f"at the {self.reward_port} port")
            lines.append(f"  Water (est): {_water_str(self.estimated_water)}")
        manual = self.manual_water
        if manual["pulses"] or self.session_mode == MODE_FREE:
            lines.append(f"  Water (man): {_manual_water_str(manual)}")
        lines.extend(_ledger_lines(self.reward_account, self.estimated_water, manual))
        if self.water_target:
            lines.append(f"  Water target (this session only): "
                         f"{_water_target_str(self.water_target)}")

        if self.session_mode != MODE_FREE:
            lines.append("")
            lines.append("Excursions / locomotion")
            lines.append("-" * 40)
            lines.extend(_locomotor_lines(self.locomotor))

        lines.append("")
        lines.append("Notes")
        lines.append("-" * 40)
        lines.extend(_notes_lines(self.notes))

        return "\n".join(lines) + "\n"


def build_summary(*, session_id: str, animal: str,
                  t0: Dict[str, Any], reward_liquid: str, reward_port,
                  t_end: Optional[Dict[str, Any]] = None,
                  cued: Optional["Phase3Stats"] = None,
                  locomotor: Optional["BehaviorSnapshot"] = None,
                  seed: Optional[int] = None,
                  tones: Optional[Dict[str, Any]] = None,
                  params: Optional[Dict[str, Any]] = None,
                  notes: Optional[List[Dict[str, Any]]] = None,
                  manual_pulses: Optional[List[Tuple[Any, float]]] = None,
                  other_valve_pulses: int = 0,
                  pre_start_trials: Optional[int] = None,
                  session_cap: Optional[Dict[str, Any]] = None,
                  water_target: Optional[Dict[str, Any]] = None,
                  restart_water: Optional[Dict[str, Any]] = None,
                  session_mode: str = MODE_PHASE3,
                  rules_pulses: Optional[List[Tuple[Any, float]]] = None,
                  rules_first_reward_pulses: int = 0,
                  session_limit: Optional[Dict[str, Any]] = None,
                  training_clock: Optional[Dict[str, Any]] = None,
                  reward_account: Optional["RewardAccount"] = None,
                  benchmark: Optional[Dict[str, Any]] = None,
                  delivery_record: Optional[Dict[str, Any]] = None,
                  generated_iso: Optional[str] = None) -> SessionSummary:
    """Build a :class:`SessionSummary` from the session metadata + the two frozen
    stat readouts, plus the folded task ``params``, the operator ``notes``
    (an ordered list of timestamped entry dicts; docs/decisions/0074), and the
    ``manual_pulses`` ``(port, pulse_ms[, ul])`` of any OPERATOR reward
    dispenses the shell collected at their source (docs/decisions/0084, 0307;
    ``ul`` None = an uncalibrated valve). Pure: it stores and
    formats the inputs (deriving only the session-level scalars ``duration_s`` /
    ``estimated_water`` / ``manual_water``); it recomputes none of the stats
    cores' measures.
    ``reward_liquid`` (free text, e.g. the Session panel's "10% sucrose") and
    ``reward_port`` (label or firmware index) are REQUIRED and normalized; they
    pick the calibration curve both water figures use (docs/decisions/0238).
    ``session_mode="rules"`` makes this a Rules Shaping summary: its task water
    is ``rules_pulses`` - the ``(port, pulse_ms)`` of each rule-fired pulse the
    shell counted between Start and Stop - and its scope reads "Session Start to
    Stop" (docs/decisions/0245). ``rules_first_reward_pulses`` is how many of
    those pulses were the profile's one-off first reward and its top-ups
    (docs/decisions/0272). ``session_limit`` is the recording's shaping limit
    block (docs/decisions/0273). ``session_mode="free"`` is a Free Recording:
    no task water, scope "Session Start to Stop" (docs/decisions/0284). The
    default is a Phase 3 summary, unchanged. ``reward_account`` is the
    recording's classified delivery ledger: when given, task water is its
    supported volume (docs/decisions/0309). ``benchmark`` is the Rules
    plan's saved benchmark (docs/decisions/0310).
    ``generated_iso`` defaults to now (the moment the summary was built)."""
    mode = str(session_mode or MODE_PHASE3)
    return SessionSummary(
        session_mode=mode,
        scope=SCOPE_RULES if mode in (MODE_RULES, MODE_FREE) else SCOPE,
        rules_pulses=[(normalize_port(p), float(ms))
                      for p, ms in (rules_pulses or [])],
        rules_first_reward_pulses=int(rules_first_reward_pulses or 0),
        session_limit=dict(session_limit) if session_limit else None,
        training_clock=dict(training_clock) if training_clock else None,
        session_id=session_id, animal=animal, t0=t0, t_end=t_end,
        reward_liquid=normalize_liquid(reward_liquid),
        reward_port=normalize_port(reward_port),
        cued=cued, locomotor=locomotor, seed=seed,
        tones=dict(tones) if tones else {},
        params=dict(params) if params else {},
        notes=list(notes) if notes else [],
        manual_pulses=[(normalize_port(e[0]), float(e[1])) + tuple(e[2:3])
                       for e in (manual_pulses or [])],
        other_valve_pulses=int(other_valve_pulses or 0),
        pre_start_trials=pre_start_trials,
        session_cap=dict(session_cap) if session_cap else None,
        water_target=dict(water_target) if water_target else None,
        restart_water=dict(restart_water) if restart_water else None,
        reward_account=reward_account,
        benchmark=dict(benchmark) if benchmark else None,
        delivery_record=dict(delivery_record) if delivery_record else None,
        generated_iso=generated_iso or now_iso(timespec="seconds"))


def delivery_record_block(rows: List[Any], saved: bool,
                          task_from_ledger: bool) -> Dict[str, Any]:
    """The summary's ``delivery_record`` (v18; docs/decisions/0313): how many
    rows the closed ledger held, how many sends were uncertain, whether the
    file on disk was saved after the last change, and whether task water was
    taken from it. A reader checks the file against this instead of inferring
    completeness from notes, which may not have reached disk."""
    from tmaze.core.reward import reward_accounting
    account = reward_accounting.account(rows)
    return {"ledger_saved": bool(saved), "rows": len(rows),
            "uncertain": account.combined.uncertain if account else 0,
            "task_from_ledger": bool(task_from_ledger)}


def count_trials_started_before(start_isos, t0_iso: Optional[str]) -> int:
    """How many trial start stamps in ``start_isos`` precede the session anchor
    ``t0_iso`` (review finding L7).

    Phase 3 can be armed and run trials BEFORE Session Start stamps ``session_t0``
    (docs/decisions/0066), so early rows legitimately carry a ``trial_start_iso``
    earlier than t0; this counts them so the summary can flag the arm-before-Start
    scope. A missing/unparseable anchor counts nothing; blank/unparseable start
    stamps are skipped. Naive-local today (both stamps share the same convention;
    an offset-aware bump would move them together)."""
    t0 = _parse_iso_opt(t0_iso)
    if t0 is None:
        return 0
    n = 0
    for iso in start_isos:
        d = _parse_iso_opt(iso)
        if d is not None and d < t0:
            n += 1
    return n


def _parse_iso_opt(iso: Optional[str]):
    """``datetime`` from an ISO stamp, or None if blank/unparseable."""
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ helpers
def _stats_dict(stats: Any) -> Optional[Dict[str, Any]]:
    """A frozen stats readout as a plain dict (JSON-ready), or None if absent.

    Uses ``vars`` on the dataclass instance so every field is emitted with its
    own name; tuples (e.g. ``lr_bias``) become JSON arrays."""
    if stats is None:
        return None
    return {k: v for k, v in vars(stats).items()}


def _params_lines(params: Dict[str, Any]) -> list:
    """Human-readable Phase 3 task-param lines (the copy folded from the session's
    config/phase3.json; docs/decisions/0073)."""
    if not params:
        return ["  (no task params)"]

    def g(key: str) -> Any:
        return params.get(key)

    gen = g("generator") or "balanced"
    lines = [
        f"  Sequence:    block {g('block_size')}   max-run {g('max_same_run')}   "
        f"max-alt {g('max_alt_run')}   generator {gen}",
        f"  Cue:         require up-stem {g('require_up_stem')}   "
        f"min-conf {_conf(g('min_confidence'))}",
        f"  Reward:      pulse {g('reward_pulse_ms')} ms   "
        f"max top-ups {g('max_topups')}   "
        f"reward-incorrect {g('reward_incorrect')}",
    ]
    # The closed-loop debias knobs, only when that generator is in effect (ADR-0086).
    db = g("debias_blocks")
    if gen != "balanced" and db:
        lines.append(
            f"  Debias:      window {db.get('window')}   "
            f"min-errors {db.get('min_errors')}   "
            f"trigger {db.get('trigger_bias')}   "
            f"exit {db.get('exit_consecutive')}   "
            f"cap {db.get('max_block_len')}")
    return lines


def _water_str(water: Optional[Dict[str, Any]]) -> str:
    """The estimated task-reward water as a one-line string, or ``--`` when it
    couldn't be estimated (no cued stats / no pulse width)."""
    if not water:
        return "--"
    widths = f" @ {water['pulse_ms']} ms" if water.get("pulse_ms") else ""
    earlier = water.get("earlier_runs")
    restart = ""
    if earlier:
        runs = earlier["runs"]
        restart = (f"; incl. {reward_volume.format_volume(earlier['ul'])} from "
                   f"{runs} run{'s' if runs != 1 else ''} before a Restart")
    return (f"{reward_volume.format_volume(water['ul'])}   "
            f"[{water['pulses']} pulses{widths}{restart}; excl. manual]")


def _rules_water_str(water: Dict[str, Any]) -> str:
    """A Rules Shaping session's rule-fired reward water as a one-line string
    (docs/decisions/0245); a session with no rule reward reads ``0 pulses``."""
    widths = f" @ {water['pulse_ms']} ms" if water["pulses"] else ""
    first = water.get("first_reward_pulses") or 0
    incl = (f", incl. {first} first-reward pulse{'s' if first != 1 else ''}"
            if first else "")
    return (f"{reward_volume.format_volume(water['ul'])}   "
            f"[{water['pulses']} rule-fired pulses{widths}{incl}; "
            "excl. manual]")


def _manual_water_str(water: Dict[str, Any]) -> str:
    """The operator (manual) reward water as a one-line string
    (docs/decisions/0084)."""
    unknown = water.get("unknown_pulses") or 0
    other = water.get("other_valve_pulses") or 0
    extra = f", {unknown} of unknown volume" if unknown else ""
    if other:
        extra += f"; plus {other} on R1/R3, liquid and volume unknown"
    return (f"{reward_volume.format_volume(water['ul'])}   "
            f"[{water['pulses']} manual pulses{extra}]")


def _ledger_lines(account, est: Optional[Dict[str, Any]],
                  manual: Dict[str, Any]) -> list:
    """Task + manual water of this session, and any sends that may have
    opened a valve without being counted (docs/decisions/0309); [] with no
    delivery ledger."""
    if account is None:
        return []
    total = float((est or {}).get("ul") or 0.0) + float(manual.get("ul") or 0.0)
    lines = [f"  Water (all): {reward_volume.format_volume(total)}   "
             "[task + manual, this session]"]
    uncertain = account.combined
    if uncertain.uncertain:
        n = uncertain.uncertain
        upto = (f", up to {reward_volume.format_volume(uncertain.uncertain_ul)}"
                if uncertain.uncertain_ul else "")
        lines.append(f"  Uncertain:   {n} send{'s' if n != 1 else ''} may have "
                     f"opened a valve{upto}; not counted")
    return lines


def _water_target_str(target: Dict[str, Any]) -> str:
    """``earned X mL = Y% of Z mL target (this session only; shortfall W mL)``
    (docs/decisions/0191). Formats the ``water_target`` dict (see
    ``session_cap.water_target_summary``); the saved field keeps its name. The
    day's supplement is the Stop line's, not this (docs/decisions/0313)."""
    try:
        return (f"earned {float(target['earned_ml']):.2f} mL = "
                f"{100.0 * float(target['fraction']):.0f}% of "
                f"{float(target['daily_water_ml']):.1f} mL target "
                f"(this session only; shortfall "
                f"{float(target['supplement_ml']):.2f} mL)")
    except (KeyError, TypeError, ValueError):
        return "--"


def _mmss(sec: Any) -> str:
    """The shared ``m:ss`` clock text (docs/decisions/0264), or ``--`` for a
    value a summary file can hold but is not a number."""
    try:
        return session_limit.mmss(float(sec))
    except (TypeError, ValueError):
        return "--"


def _cap_line(cap: Optional[Dict[str, Any]]) -> str:
    """The session cap as one line (docs/decisions/0190): the limits, then
    whether/which one fired. "" when the summary has no cap block (pre-cap
    session)."""
    if not cap:
        return ""
    if not cap.get("enabled", False):
        return "off"
    limits = (f"{cap.get('max_trials', '--')} trials / "
              f"{_mmss(float(cap.get('max_minutes') or 0) * 60.0)} min")
    hit = cap.get("reached")
    if not hit:
        return f"{limits}   not reached (operator stopped first)"
    return (f"{limits}   REACHED on {hit.get('reason', '?')}: "
            f"{hit.get('completed', '--')} trials in {_mmss(hit.get('elapsed_s'))}")


def _clock_line(clock: Optional[Dict[str, Any]]) -> str:
    """The training clock as one line (docs/decisions/0301): active training
    time of the whole run, the pauses, and how it ended. "" with no block."""
    if not clock:
        return ""
    text = (f"{_mmss(clock.get('training_s'))} active of "
            f"{_mmss(clock.get('elapsed_s'))}")
    pauses = clock.get("pauses") or []
    if pauses:
        text += f", {len(pauses)} pause(s) {_mmss(clock.get('paused_s'))}"
    if clock.get("ended_by"):
        text += (f"; ended by {clock['ended_by']} at "
                 f"{_mmss(clock.get('limit_at_s'))}, observed "
                 f"{_mmss(clock.get('observed_after_limit_s'))} more")
    return text


def _limit_line(limit: Optional[Dict[str, Any]]) -> str:
    """A Rules Shaping recording's session limit as one line
    (docs/decisions/0273): the limits, then whether / which one fired."""
    if not limit:
        return "none"
    sides = []
    if limit.get("max_rewards") is not None:
        sides.append(f"{limit['max_rewards']} rewards")
    if limit.get("max_minutes") is not None:
        sides.append(f"{_mmss(float(limit['max_minutes']) * 60.0)} min")
    limits = " / ".join(sides) or "--"
    hit = limit.get("reached")
    if not hit:
        return (f"{limits}   not reached ({limit.get('rewards', '--')} "
                "rewards counted; operator stopped first)")
    return (f"{limits}   REACHED on {hit.get('reason', '?')}: "
            f"{hit.get('rewards', '--')} rewards in "
            f"{_mmss(hit.get('elapsed_s'))}")


def _notes_lines(notes: List[Dict[str, Any]]) -> list:
    """The operator notes as a timestamped list (docs/decisions/0074), or a
    ``(none)`` placeholder when empty.

    Each entry renders as ``HH:MM:SS  [trial N]  #tag  text (edited)``; a leading
    tally line summarises tag usage (event tags as ``xN``, counter tags as their
    ``+N`` total) - an aggregation of the given entries, not a stats-core
    measure."""
    if not notes:
        return ["  (none)"]
    lines: list = []
    tally = _tag_tally(notes)
    if tally:
        lines.append(f"  Tags: {tally}")
    for e in notes:
        lines.append("  " + _note_entry_line(e))
    return lines


def _note_entry_line(e: Dict[str, Any]) -> str:
    """One timestamped note-entry line for the text summary."""
    parts = [_hms(e.get("iso"))]
    trial = session_notes.trial_label(e.get("trial_index"))
    if trial:
        parts.append(trial)
    tag = e.get("tag")
    if tag:
        parts.append(f"#{tag}")
    head = "  ".join(parts)
    text = (e.get("text") or "").strip()
    body = text if text else "(no text)"
    if e.get("edited_iso"):
        body += " (edited)"
    return f"{head}  {body}"


def _tag_tally(notes: List[Dict[str, Any]]) -> str:
    """A compact per-tag usage tally (``non-stem x3, lift-backs x5``), or "" when
    no entry carries a tag. Sums each tagged entry's ``count`` so a counter tag
    reads as its running total; first-seen order is preserved."""
    totals: Dict[str, int] = {}
    order: List[str] = []
    for e in notes:
        tag = e.get("tag")
        if not tag:
            continue
        if tag not in totals:
            totals[tag] = 0
            order.append(tag)
        totals[tag] += int(e.get("count", 1) or 1)
    if not order:
        return ""
    return ", ".join(f"{t} x{totals[t]}" for t in order)


def _hms(iso: Optional[str]) -> str:
    """The time-of-day (``HH:MM:SS``) from an ISO stamp, or the raw value if it
    can't be parsed / is absent."""
    if not iso:
        return "--:--:--"
    try:
        return datetime.fromisoformat(iso).strftime("%H:%M:%S")
    except (TypeError, ValueError):
        return str(iso)


def _conf(x: Any) -> str:
    """A min-confidence value as a 2-decimal string, or ``--`` if unparseable."""
    try:
        return f"{float(x):.2f}"
    except (TypeError, ValueError):
        return "--"


def _pct(x: Optional[float]) -> str:
    return "--" if x is None else f"{x * 100:.0f}%"


def _lr(t) -> str:
    return "--" if t is None else f"{t[0] * 100:.0f}/{t[1] * 100:.0f}"


def _rate(x: Optional[float]) -> str:
    return "--" if x is None else f"{x:.1f}"


def _side(side: Optional[str]) -> str:
    return {"left": "L", "right": "R"}.get(side, "")


def _iso_of(anchor: Optional[Dict[str, Any]]) -> str:
    if not anchor:
        return "--"
    return str(anchor.get("iso") or "--")


def _duration(seconds: Optional[float]) -> str:
    if seconds is None:
        return "--"
    total = int(max(0.0, seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}"


def _is_am(tones: Dict[str, Any]) -> bool:
    return (bool(tones) and tones.get("cue_stimulus") == STIM_AM_NOISE
            and tones.get("am_fast_hz") is not None
            and tones.get("am_slow_hz") is not None)


def _cue_words(tones: Dict[str, Any]) -> tuple:
    """What HIGH / LOW are called in this session: HIGH/LOW, or FAST/SLOW."""
    return (FAST_LABEL, SLOW_LABEL) if _is_am(tones) else ("HIGH", "LOW")


def _tone_line(tones: Dict[str, Any]) -> str:
    """A one-line cue->side mapping, or "" when the tone info is absent."""
    if not tones:
        return ""
    high_hz = tones.get("high_tone_hz")
    low_hz = tones.get("low_tone_hz")
    high_is_left = tones.get("high_tone_is_left")
    # An AM-noise session plays the fast rate for HIGH and the slow one for LOW
    # (docs/decisions/0222); show those instead of the unused tone frequencies.
    if _is_am(tones):
        high_hz, low_hz = (format_rate(tones["am_fast_hz"]),
                           format_rate(tones["am_slow_hz"]))
    if high_is_left is None or high_hz is None or low_hz is None:
        return ""
    high_side = "LEFT" if high_is_left else "RIGHT"
    low_side = "RIGHT" if high_is_left else "LEFT"
    hi, lo = _cue_words(tones)
    line = f"{hi} {high_hz} Hz -> {high_side}   {lo} {low_hz} Hz -> {low_side}"
    if _is_am(tones):
        line += "   [AM noise]"
    # Note a per-animal override so the summary shows the mapping came from
    # animals.json, not just phase3.json (ADR-0186).
    if str(tones.get("high_tone_is_left_source") or "config") == "animals.json":
        line += "   [per-animal: animals.json]"
    return line


def _signed(x: Optional[float]) -> str:
    """A signed bias value (b > 0 = left-biased), or '--' when undefined."""
    return "--" if x is None else f"{x:+.2f}"


def _as_float(x: Any) -> float:
    """Best-effort float (a bad pulse-width key sorts/scales as 0)."""
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def _ms_key(ms: float) -> str:
    """A pulse width as a ``by_ms`` key: ``"300"`` for a whole number of ms
    (the Phase 3 tally's form), else the plain decimal."""
    ms = float(ms)
    return str(int(ms)) if ms.is_integer() else str(ms)


def _dwell_str(st) -> str:
    """The cue-zone dwell as a one-line string (median/mean seconds + n), or '--'
    when no trial carried both stamps. A RELATIVE host-clock interval, not a
    reaction time (docs/decisions/0108, relates to 0094); the raw per-trial
    ``choice_cue_on_iso`` / ``choice_time_iso`` stay in the Phase 3 CSV."""
    med = getattr(st, "cue_dwell_median_s", None)
    mean = getattr(st, "cue_dwell_mean_s", None)
    n = getattr(st, "cue_dwell_n", 0)
    if not n or med is None or mean is None:
        return "--"
    return f"med {med:.2f}s  mean {mean:.2f}s   [n={n}; relative, host-clock]"


def _cued_lines(st: Optional["Phase3Stats"],
                cue_words: tuple = ("HIGH", "LOW")) -> list:
    """Human-readable Phase 3 cued-task lines (docs/decisions/0052 measures).

    For a closed-loop debias session the learning measures above are over the
    out-of-block (counterbalanced) trials only, and two extra lines summarize the
    directional bias + the corrective-block efficacy (see phase3_stats / the debias
    ADR). Balanced sessions are unchanged (no extra lines)."""
    if st is None:
        return ["  (no cued-task data)"]
    n = st.window_n
    lines = [
        f"  Completed:   {st.completed}/{st.total}   "
        f"correct {st.correct}  incorrect {st.incorrect}",
    ]
    # UNCUED trips (a choice committed with no cue that trip; docs/decisions/0171)
    # are not scored/rewarded and the planned trial re-runs - show the count only
    # when any occurred, so a normal session's readout is unchanged.
    if getattr(st, "uncued", 0):
        lines.append(f"  Uncued:      {st.uncued}   (no cue this trip; not scored)")
    lines += [
        f"  Accuracy:    {_pct(st.accuracy_cum)}  "
        f"(last {n}: {_pct(st.accuracy_win)})   "
        f"[{st.oob_correct}/{st.oob_completed}]",
        f"  By cue:      {cue_words[0]} {_pct(st.high_accuracy)} [{st.high_completed}]   "
        f"{cue_words[1]} {_pct(st.low_accuracy)} [{st.low_completed}]",
        f"  Side bias:   {_lr(st.lr_bias)}   "
        f"[{st.left_choices}L/{st.right_choices}R]",
    ]
    # Reward rate is uninformative under the reward-incorrect shaping aid (~100% by
    # construction), so omit the line then rather than record a misleading figure
    # (docs/decisions/0094). The Choice RT readout was removed pending hardware-
    # latency characterization (docs/decisions/0094); the raw cue/choice stamps
    # remain in the per-trial CSV.
    if not getattr(st, "reward_incorrect", False):
        lines.append(
            f"  Reward rate: {_pct(st.reward_rate)}   "
            f"[{st.oob_rewarded}/{st.oob_completed}]")
    lines.append(
        f"  Win-stay:    {_pct(st.win_stay)}   "
        f"Lose-shift: {_pct(st.lose_shift)}")
    lines.append(f"  Cue dwell:   {_dwell_str(st)}")
    if getattr(st, "generator", "balanced") != "balanced":
        lines.append(
            f"  Debias:      dir-bias {_signed(st.dir_bias)} "
            f"(trigger {st.trigger_bias:.2f})   "
            f"measures over {st.oob_completed} out-of-block trials")
        lines.append(
            f"  Blocks:      {st.n_blocks} (ok {st.blocks_success}/cap "
            f"{st.blocks_capped})   in-block acc {_pct(st.inblock_accuracy)} "
            f"[{st.inblock_completed}]   mean len {_rate(st.block_mean_len)}")
    return lines


def _locomotor_lines(sn: Optional["BehaviorSnapshot"]) -> list:
    """Human-readable locomotor/compliance lines (docs/decisions/0032 measures)."""
    if sn is None:
        return ["  (no locomotor data)"]
    n = sn.window_n
    dist_m = sn.distance_cm / 100.0
    # Denied (non-stem) trips, with their L/R split when any occurred - the
    # directional pull on shortcut trips (docs/decisions/0095).
    nonstem = f"  Non-stem:    {sn.nonstem_choices} (denied)"
    if getattr(sn, "nonstem_choices", 0):
        nonstem += (f"   [{getattr(sn, 'nonstem_left', 0)}L/"
                    f"{getattr(sn, 'nonstem_right', 0)}R]")
    return [
        f"  Stem-gated:  {_pct(sn.compliance_cum)}  "
        f"(last {n}: {_pct(sn.compliance_win)})   "
        f"[{sn.stem_choices}/{sn.total_choices}]",
        nonstem,
        f"  L/R choice:  {_lr(sn.lr_cum)}   "
        f"[{sn.left_choices}L/{sn.right_choices}R]",
        f"  Same-side run: max {sn.same_side_run_max}"
        f"{_side(sn.same_side_run_max_side)}",
        f"  Throughput:  {sn.stem_choices} stem trips   "
        f"{_rate(sn.trials_per_min)}/min   "
        f"(active {_duration(sn.active_s)})",
        f"  Distance:    {dist_m:.1f} m   {_rate(sn.distance_m_per_min)} m/min"
        + (f"   [{method}]" if (method := getattr(sn, "distance_method", "")) else ""),
    ]
