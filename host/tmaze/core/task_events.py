"""
task_events.py - task-semantic event layer over the maze-state estimator.

A pure, headless-testable core (like maze_state.py / rules_engine.py) that turns
the geometric per-tick ``RatState`` (maze_state.py) into TASK-semantic events,
predicates, and running aggregates that describe the animal's behavior in the
shaping curriculum's own vocabulary: "arrived at the well", "entered a choice
arm", "the outbound leg used the stem", "closed a clean left/right loop", and
"how many same-side loops in a row". See docs/decisions/0026.

Why a separate layer (single source of truth). Both the reward-rule engine
(rules_engine.py, which turns these events into reward) and a future
behavior-statistics module (which turns the SAME events into counts) consume this
vocabulary. Deriving "a clean left loop" or "a choice" independently in each
place risks the reward the animal earns and the statistics you report being
computed from different definitions - a scientific-validity bug, not just code
duplication. This module is the one place those definitions live. It is neutral:
it imports neither consumer and depends only on maze_state.py.

Scope. This layer is policy-free: it reports WHAT happened, never decides whether
to reward (that is the rule template's job, using these events as its
"credential"). It is stateful only for aggregates the raw RatState does not keep
(the same-side run length and per-side loop counts); everything else is a direct,
named read of the current RatState.

Thread-safety: driven single-threaded (the Tk poll loop), like the estimator and
the rules engine. It takes no locks.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional

from tmaze.core.maze_state import (
    RatState, HUB, IN_WELL, CENTRAL_STEM, LEFT_CHOICE, RIGHT_CHOICE,
    LEFT_RETURN, RIGHT_RETURN, LEFT, RIGHT,
)

# Choice-arm zone -> side, and side -> its matching return arm. Used to name the
# choice edge and to check the "returned via the matching return arm" half of a
# clean loop.
_SIDE_OF_CHOICE = {LEFT_CHOICE: LEFT, RIGHT_CHOICE: RIGHT}
_RETURN_OF_SIDE = {LEFT: LEFT_RETURN, RIGHT: RIGHT_RETURN}
_RETURN_ZONES = frozenset({LEFT_RETURN, RIGHT_RETURN})


@dataclass(frozen=True)
class TaskEventFrame:
    """Per-tick task-semantic context derived from one ``RatState``.

    Edges (``well_arrived``, ``departed_hub_via_stem``, ``choice_entered``,
    ``choice_committed``, ``loop_closed``) are true only on the tick the event
    occurs; predicates (``at_well``, ``outbound_used_stem``) describe the current
    tick / current lap;
    aggregates (``same_side_run``, ``left_loops``, ``right_loops``) accumulate
    across laps. ``rat_state`` is the source state, passed through so consumers can
    reach raw fields if needed.

    ``choice_committed`` is the single **once-per-outbound-excursion** choice-commit
    edge (see docs/decisions/0055, FW-0020): it fires the side of the FIRST
    choice-arm entry since the animal last left the HUB - regardless of route (a
    consumer applies its own ``outbound_used_stem`` check) - and re-arms on HUB
    presence. It is the shared source of truth the reward rule, the Phase 3 scorer,
    and the behavior readout all consume instead of each re-deriving the latch.
    ``trip_id`` bumps on each commit so consumers can tell excursions apart.

    ``trial_trip`` is THE single "genuine trial excursion" credential every task
    consumer reads: the Phase 3 scorer, the cue gate (fed in as ``on_outbound_leg``),
    and the reward rule's ``choice_via_stem`` all key off it, so "what counts as a
    trial trip" is defined ONCE here (docs/decisions/0168, extending 0099) rather
    than re-derived - and consistently - in three places. A trip is a trial iff it
    DEPARTED the hub up the stem (``left_hub_via_stem``) AND its outbound leg was
    not broken by a return arm before the choice commit (docs/decisions/0169). A
    stem-departed trip that dips into a return arm on the way out is denied like a
    divider-jump: no score, no reward, no cue, and the scheduled trial is preserved
    for the next clean trip. (A return-arm visit AFTER the commit is the normal
    inbound leg and does NOT break it, so the return cue still fires.)

    ``off_track`` is a passthrough of ``rat_state.off_track`` (docs/decisions/0170):
    the tracked point has sat in a polygon GAP long enough that the held zone is
    stale. It is surfaced here so perches are countable at the task level; the cue
    gate reads the same flag (via the estimator) to release a tone a perched rat
    would otherwise hold on its stale zone.

    ``left_hub_via_stem`` and ``outbound_used_stem`` sound alike but answer
    different questions (see docs/decisions/0067). ``outbound_used_stem`` asks
    whether the stem has been visited AT ALL since the HUB, so it is true on a
    backwards lap too, once the animal has walked into the stem from the junction;
    it is now a purely DESCRIPTIVE field (e.g. the ``choice`` credential's stem-vs-
    nonstem fade reads it), not a trial credential. ``left_hub_via_stem`` asks how
    the trip BEGAN - the animal stepped from the HUB into the stem - so it stays
    false for a trip that set off up a return arm, or up a side arm and then hopped
    into the stem over the divider; it is the basis of ``trial_trip`` and the level
    whose rising edge (``departed_hub_via_stem``, the Phase 3 trial-start edge) the
    controller stamps a trial start off, once per outbound run.
    """
    now: float
    valid: bool
    # ---- predicates (this tick / this lap) ----
    at_well: bool                       # zone == HUB and substate == in_well
    outbound_used_stem: bool            # stem visited since last leaving the HUB (DESCRIPTIVE only)
    left_hub_via_stem: bool             # this trip DEPARTED the HUB up the stem
    trial_trip: bool                    # THE shared trial credential: left_hub_via_stem AND outbound leg not broken (docs/decisions/0168, 0169)
    off_track: bool                     # rat_state.off_track passthrough: valid point stuck in a polygon gap (docs/decisions/0170)
    # ---- edges (true only on the tick they occur) ----
    well_arrived: bool                  # entered the well (in_well) this tick
    departed_hub_via_stem: bool         # departed the HUB up the stem this tick (rising edge of left_hub_via_stem)
    choice_entered: Optional[str]       # "left"/"right" if a choice arm entered this tick
    choice_committed: Optional[str]     # "left"/"right" on the FIRST choice entry per outbound trip
    loop_closed: Optional[str]          # "left"/"right" if a lap closed at the HUB this tick
    loop_clean: bool                    # that closed lap was clean (stem out + matching return)
    # ---- aggregates (across laps) ----
    same_side_run: int                  # consecutive same-side CLOSED loops (rewarded or not)
    same_side_choice_run: int           # consecutive same-side STEM-GATED choice entries
    left_loops: int
    right_loops: int
    trip_id: int                        # id of the current outbound excursion (bumps per commit)
    rat_state: RatState


class TaskEvents:
    """Folds a ``RatState`` stream into ``TaskEventFrame``s.

    Pure and single-threaded. Holds only the small aggregate state the raw
    RatState does not: the previous ``at_well`` (to detect the arrival edge), the
    last closed-loop side, the same-side run length, per-side loop counts, and the
    per-trip latches (the choice-commit re-arm, ``left_hub_via_stem``, and the
    ``_outbound_broken`` route-honesty flag behind ``trial_trip``; docs/decisions/0169).
    """

    def __init__(self, *, recording: bool = False) -> None:
        self._recording = recording
        self.reset()

    def reset(self, *, reopening: bool = False, after_pause: bool = False) -> None:
        """Clear the per-trip memory. ``reopening`` keeps the session's
        same-side run counters (a Pause or a gate flicker must not forget how
        many laps went one way, or a withheld side pays again; docs/decisions/
        0303). ``after_pause`` also closes the current excursion: where the rat
        is on Resume is a first sighting, so it earns only after a return to the
        hub (movement during a Pause never earns on Resume)."""
        # The shared estimator runs across animals (ADR-0041). In a recording,
        # its first edge can have started before this gate opened (ADR-0299).
        self._seen_hub = not self._recording
        self._waiting_for_position = self._recording
        self._initial_stem = False
        self._prev_at_well = False
        if not reopening:
            self._last_loop_side: Optional[str] = None
            self._same_side_run = 0
            self._left_loops = 0
            self._right_loops = 0
            # Same-side run over STEM-GATED choice entries (the Phase 2b
            # choice-side anti-bias reads this; see docs/decisions/0030). Tracked
            # separately from the closed-loop run because 2b credits at choice
            # entry, not loop close.
            self._last_choice_side: Optional[str] = None
            self._same_side_choice_run = 0
        # Once-per-outbound-excursion choice-commit latch (docs/decisions/0055,
        # FW-0020): True while the current hub->...->hub trip has not yet committed
        # a choice. Re-armed on HUB presence, consumed on the FIRST choice-arm
        # entry of the trip (any route). Starts True so a first choice commits even
        # without a prior HUB tick. Mirrors the per-excursion latch ADR-0038 added
        # to the reward rule, hoisted here as the single source. ``_trip_id`` bumps
        # on each commit so consumers can tell excursions apart.
        # Reopening does not itself start another excursion. A choice
        # already consumed in this recording still needs a return to HUB.
        if not reopening:
            self._excursion_open = True
        elif after_pause:
            self._excursion_open = False
        self._trip_id = 0
        # "This trip set off up the stem" (docs/decisions/0067): armed on the
        # HUB->CENTRAL_STEM departure, cleared while the animal is at the HUB.
        # Starts False, so a session that begins mid-maze stays uncredentialed
        # until the animal has been home once - a missed cue, not a spurious one.
        self._left_hub_via_stem = False
        # Previous tick's level, to derive the ``departed_hub_via_stem`` rising
        # edge (mirrors ``_prev_at_well`` for ``well_arrived``).
        self._prev_left_hub_via_stem = False
        # "The outbound leg was broken by a return arm" (docs/decisions/0169, G2):
        # a trip that departed the hub up the stem but then touched a return arm
        # BEFORE committing a choice is not a clean trial trip. Armed False, set on
        # any pre-commit return-arm entry (or a choice committed directly from its
        # own return arm - the G1 backstop), cleared on HUB presence like the other
        # per-trip latches (docs/decisions/0038). It is ANDed into ``trial_trip``.
        self._outbound_broken = False

    def update(self, s: RatState) -> TaskEventFrame:
        if self._waiting_for_position and s.valid:
            if not s.zone_observed:
                # A held position is not a first sighting (ADR-0272, 0299).
                s = replace(s, valid=False, entered=None, exited=None)
            else:
                self._waiting_for_position = False
                s = replace(s, entered=s.zone, exited=None,
                            loop_completed=False, loop_side=None)
        had_hub = self._seen_hub
        if s.valid and s.zone_observed:
            if s.zone == HUB:
                self._seen_hub = True
            elif s.zone == CENTRAL_STEM:
                self._initial_stem = True
        at_well = bool(s.valid and s.zone == HUB and s.substate == IN_WELL)
        well_arrived = at_well and not self._prev_at_well

        choice_entered = _SIDE_OF_CHOICE.get(s.entered) if s.entered else None

        # Once-per-outbound-excursion choice-commit edge (docs/decisions/0055,
        # FW-0020). Re-arm on HUB presence (persistent, so a dropped loop-close
        # edge cannot strand the latch - see docs/decisions/0038), consume on the
        # FIRST choice-arm entry of the trip regardless of route. The stem gate is
        # deliberately NOT applied here; a consumer that cares reads
        # outbound_used_stem on this same frame.
        if s.valid and s.zone == HUB:
            self._excursion_open = True
        choice_committed: Optional[str] = None
        if choice_entered is not None and self._excursion_open and s.valid:
            self._excursion_open = False
            self._trip_id += 1
            choice_committed = choice_entered

        # "This lap the outbound leg used the stem" == the stem was entered since
        # the animal last left the HUB (the canonical visited_since query).
        # A choice-only shaping rule can start mid-maze. Classify its route
        # using only positions actually seen here, never another animal's stem.
        outbound_used_stem = bool(s.valid and (
            s.visited_since(CENTRAL_STEM, HUB) if had_hub else self._initial_stem))

        # "This trip set off up the stem" (docs/decisions/0067). Cleared on HUB
        # PRESENCE rather than the HUB-entry edge, so a dropped edge cannot strand
        # a stale credential (the same robustness argument as the choice-commit
        # re-arm above, docs/decisions/0038). Armed on the departure edge itself,
        # read off the estimator's entered/exited fields.
        if s.valid and s.zone == HUB:
            self._left_hub_via_stem = False
        elif had_hub and s.valid and s.entered == CENTRAL_STEM and s.exited == HUB:
            self._left_hub_via_stem = True
        # The single-tick rising edge of that level (the level only changes on
        # valid frames, so the edge is never fabricated during a dropout).
        departed_hub_via_stem = bool(
            self._left_hub_via_stem and not self._prev_left_hub_via_stem)
        self._prev_left_hub_via_stem = self._left_hub_via_stem

        # Same-side run over STEM-GATED choice entries (Phase 2b anti-bias). Only a
        # stem-gated entry counts (a non-stem entry is not a valid trial and does
        # not reset the run); a switch to the other side resets to 1. This mirrors
        # the closed-loop run below but keys off the choice-entry edge, which is
        # when 2b credits. See docs/decisions/0030.
        if choice_entered is not None and outbound_used_stem:
            if choice_entered == self._last_choice_side:
                self._same_side_choice_run += 1
            else:
                self._same_side_choice_run = 1
            self._last_choice_side = choice_entered

        loop_closed: Optional[str] = None
        loop_clean = False
        if had_hub and s.valid and s.loop_completed and s.loop_side is not None:
            loop_closed = s.loop_side
            ret = _RETURN_OF_SIDE.get(s.loop_side)
            # Clean unidirectional lap: outbound via the stem AND returned via the
            # matching return arm (this rejects a stem-reversal return, which
            # would not have visited a return arm this lap).
            loop_clean = bool(
                s.visited_since(CENTRAL_STEM, HUB)
                and ret is not None and s.visited_since(ret, HUB))
            # Aggregates update on EVERY closed loop (rewarded or withheld), so
            # the run length is a faithful measure of side perseveration. A side
            # switch resets the run to 1. See docs/decisions/0026.
            if s.loop_side == self._last_loop_side:
                self._same_side_run += 1
            else:
                self._same_side_run = 1
            self._last_loop_side = s.loop_side
            if s.loop_side == LEFT:
                self._left_loops += 1
            else:
                self._right_loops += 1

        self._prev_at_well = at_well

        # Route-honesty break (docs/decisions/0169): a trip that DID depart the hub
        # up the stem still fails to be a clean trial if its OUTBOUND leg (before
        # the choice commit) touched a return arm. Strict (G2): ANY pre-commit
        # return-arm entry breaks it - before a commit ``_excursion_open`` is True,
        # so a return-arm entry while it is still open is on the outbound leg (an
        # inbound return-arm visit, after the commit, does NOT break it, so the
        # return cue still fires on a clean trial). Backstop (G1): a choice
        # committed DIRECTLY from its own matching return arm breaks it too, in
        # case that return-arm entry edge was missed (dropout / brief dwell).
        # Cleared on HUB presence like the other per-trip latches.
        if s.valid and s.zone == HUB:
            self._outbound_broken = False
        elif s.valid:
            if s.entered in _RETURN_ZONES and self._excursion_open:
                self._outbound_broken = True
            elif (choice_committed is not None
                  and s.exited == _RETURN_OF_SIDE.get(choice_committed)):
                self._outbound_broken = True

        # The single credential every task consumer reads (docs/decisions/0168):
        # a GENUINE trial excursion - this trip departed the hub up the stem AND
        # its outbound leg was not broken by a return arm (docs/decisions/0169).
        # Defined ONCE here, so the scorer, the cue gate, and the reward's
        # choice_via_stem all read the same tightened rule.
        trial_trip = self._left_hub_via_stem and not self._outbound_broken

        return TaskEventFrame(
            now=s.now, valid=s.valid,
            at_well=at_well, outbound_used_stem=outbound_used_stem,
            left_hub_via_stem=self._left_hub_via_stem,
            trial_trip=trial_trip,
            off_track=s.off_track,
            well_arrived=well_arrived,
            departed_hub_via_stem=departed_hub_via_stem,
            choice_entered=choice_entered,
            choice_committed=choice_committed,
            loop_closed=loop_closed, loop_clean=loop_clean,
            same_side_run=self._same_side_run,
            same_side_choice_run=self._same_side_choice_run,
            left_loops=self._left_loops, right_loops=self._right_loops,
            trip_id=self._trip_id, rat_state=s)
