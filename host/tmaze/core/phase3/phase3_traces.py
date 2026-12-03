"""
phase3_traces.py - live Phase 3 within-session metric TRACES (pure core).

Where ``phase3_stats.compute`` reduces a published
``phase3_log.Phase3StateSnapshot`` to a set of scalar training measures (the
bottom-strip text readout; docs/decisions/0052), this module produces the
per-trial TIME SERIES behind those same measures, so a live panel can plot how
they move over a session instead of only showing their latest value (see
docs/decisions/0114). It is the live twin of the offline
``analysis/rolling_metrics.build_traces``, but reads the immutable snapshot
directly (stdlib only, no pandas) rather than a loaded CSV bundle.

Everything is derived from the snapshot ALONE (the same thread-safe hand-off the
ribbon and text stats read), so a caller re-reads ``published_state()`` each poll
and calls :func:`build_traces`. One point is emitted per COMPLETED trial (a trial
the snapshot has scored CORRECT/INCORRECT), placed on a wall-clock x-axis:
``t`` is seconds since the earliest trial-start stamp in the table.

Series produced (each a list parallel to the completed trials):
  - ``iti_med_s`` - rolling MEDIAN inter-trial interval in seconds, the
    disengagement signal. A trial's ITI is its DEAD TIME:
    ``trial_start_iso[N] - trial_end_iso[N-1]`` - the interval from the rat
    closing the previous trial's loop back at the hub to it next departing up
    the stem to begin this one (what climbs as the animal checks out; see the
    trial-start/-end definitions in phase3_log/phase3_task and docs/decisions/
    0114). This is a cleaner disengagement measure than the start-to-start gap
    the offline ``rolling_metrics`` uses. A default 45 s threshold (matching
    ``analysis/mode_label.ModeThresholds.disengaged_gap_s``) is a plotted line
    the view draws, not a value computed here.
  - ``accuracy`` + per-choice-cue ``high_acc`` / ``low_acc`` - rolling correct
    fraction over the OUT-OF-BLOCK (uncoerced) completed trials in the window.
  - strategy (rolling, over out-of-block trials): ``side_bias_left`` (P(LEFT)),
    ``switch_rate`` (behavioural alternation: P(switch) over truly-adjacent own
    pairs), ``win_stay``, ``lose_shift``, ``cue_follow`` (P(chose the cued arm)).
  - closed-loop trigger signals: ``dir_bias`` (signed directional-ERROR bias,
    the session-level twin of the measure the debias scheduler acts on) and
    ``sched_alt_rate`` (the scheduler's per-trial cue-aware alternation rate, a
    passthrough of the row's ``alt_rate``; blank outside an intervention run).
    The view pairs these with the snapshot's ``trigger_bias`` / ``alt_trigger_
    rate`` threshold lines.
  - ``blocks`` - contiguous INTERVENTION spans (start/end x + kind) for shading,
    each carrying the in-block response trajectory (cumulative compliance with the
    forced arm + in-block P(left)) the Metrics tab overlays (docs/decisions/0118).
  - raw per-trial marks (``choice`` / ``correct`` / ``probe`` / ``oob``) - the
    un-windowed facts behind the rate series, one per completed trial, so a
    trial-by-trial choice raster can be drawn from the same reduction the rates
    use (the Metrics tab's choice-raster panel; docs/decisions/0127).
  - dashboard twins (docs/decisions/0237), each the same definition as the
    offline ``rolling_metrics`` trace of that name: ``alt_rate`` (P(switch) over
    own pairs whose cue pointed to the rat's previous choice - computed here
    from the rows, so it exists even when the alternation detector is off),
    ``lose_switch`` / ``win_switch`` (those samples split by whether the
    previous trial was an error / correct), ``cue_switch_rate`` (how often the
    presented cue changed side), the cue-lane marks ``cue_side`` /
    ``cue_switched``, the cumulative non-stem excursion counts ``nonstem_cum`` /
    ``_left`` / ``_right``, and ``nonstem_gaps`` - one :class:`NonstemGap` per
    trial gap holding denied trips, read from the snapshot's excursion log
    (docs/decisions/0236).

Rolling windows are the trailing ``window_n`` COMPLETED trials (default 20, as in
phase3_stats); a rate is ``None`` until its denominator reaches ``min_den``
(default 3) so an early window doesn't show a spuriously extreme value. The ITI
median has its OWN window (``iti_window_n``, defaulting to ``window_n``) so the
engagement signal can be smoothed over a shorter span than the strategy rates -
a small ITI window reacts to a rat going quiet within a few trials, while the
rate windows stay long enough to be stable.

Pure stdlib, headless-testable over deterministic snapshots (build a Phase3Log,
fill it via its public methods incl. ``trial_started`` / ``trial_ended`` for the
ITI stamps, ``.snapshot(idx, armed=...)``):
    python -m unittest test_phase3_traces
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from tmaze.core.phase3.excursion_log import TYPE_NON_STEM, TYPE_UP_STEM, ExcursionRow
from tmaze.core.phase3.phase3_log import Phase3RowView, Phase3StateSnapshot
from tmaze.core.phase3.phase3_task import CORRECT, INCORRECT
from tmaze.core.phase3.trial_sequence import HIGH, LOW
# Reuse the settled definitions from the scalar readout rather than re-deriving
# them, so the live traces and the text panel never disagree: the ISO parser and
# median helper, plus the arm / intervention labels and the default window.
from tmaze.core.phase3.phase3_stats import (
    DEFAULT_WINDOW, INTERVENTION_LABEL, LEFT_LABEL, RIGHT_LABEL, _median,
    _parse_iso)

# Minimum denominator before a rolling rate is reported (else None). Mirrors
# analysis/rolling_metrics.DEFAULT_MIN_DEN - a few samples so an early window
# isn't dominated by one trial. See docs/decisions/0114.
DEFAULT_MIN_DEN = 3

# Default "disengaged" inter-trial-interval line (seconds). Not used to compute
# anything here (the view draws it); kept as the single source for that default
# so it stays in step with analysis/mode_label.ModeThresholds.disengaged_gap_s.
DEFAULT_DISENGAGED_GAP_S = 45.0


@dataclass(frozen=True)
class BlockSpan:
    """A contiguous run of INTERVENTION (corrective) completed trials, in x
    (seconds since t0), for shading behind the traces. ``kind`` is the block
    kind (``side_bias`` / ``alternation``; "" if unset).

    It also carries the in-block RESPONSE trajectory the Metrics tab overlays
    (docs/decisions/0118): ``xs`` are the x (seconds since t0) of each in-block
    completed trial with a usable stamp, and ``compliance`` / ``pleft`` the
    CUMULATIVE-from-block-start fraction that went to the forced/target arm and
    the fraction that chose LEFT at each of those trials. These are computed here
    (not windowed against the free-behaviour series) because a coerced block is a
    self-contained episode; the free lines still gap over it on purpose."""
    start_t: float
    end_t: float
    kind: str
    xs: Tuple[float, ...] = ()
    compliance: Tuple[Optional[float], ...] = ()
    pleft: Tuple[Optional[float], ...] = ()
    # The same span and trajectory on the trial-number axis (docs/decisions/
    # 0237): first/last trial of the run, and the trial of each ``xs`` entry.
    start_trial: int = 0
    end_trial: int = 0
    trials: Tuple[int, ...] = ()


@dataclass(frozen=True)
class ProbeBlockSummary:
    """A contiguous run of unrewarded PROBE completed trials, in x (seconds since
    t0), for shading + a per-block accuracy marker (probe_blocks.py). ``n`` is the
    number of scored probe trials in the run and ``accuracy`` their correct
    fraction (None if none scored) - the latent-knowledge read-out plotted at the
    span midpoint against the reinforced accuracy line. See docs/decisions/0114."""
    start_t: float
    end_t: float
    n: int
    accuracy: Optional[float]
    start_trial: int = 0            # first/last trial of the run (docs/decisions/0237)
    end_trial: int = 0


@dataclass(frozen=True)
class NonstemGap:
    """The denied non-stem trips made before one trial (the offline
    ``rolling_metrics._nonstem_gaps`` record; docs/decisions/0237). Each trip is
    credited to the trial of the next up-stem trip in the excursion log, so
    ``trial`` may be one the rat later abandoned. ``side`` is ``LEFT`` /
    ``RIGHT`` / ``BOTH``. ``detour_s`` is seconds from the first trip
    (``first_iso``) to that trial's start, None if unknown.

    ``open`` marks the trailing trips after the last up-stem trip of a session
    that is still armed: their trial hasn't started, so ``detour_s`` is None and
    a view measures the time lost so far from ``first_iso`` to now."""
    trial: int
    n: int
    n_left: int
    n_right: int
    side: str
    first_iso: str
    detour_s: Optional[float]
    open: bool = False


@dataclass(frozen=True)
class TraceResult:
    """Parallel per-completed-trial series + intervention spans for one snapshot.

    Every list has one entry per completed trial, in order; rate series hold
    ``None`` where their window denominator was below ``min_den`` (or undefined).
    ``t`` is seconds since ``t0_iso`` (the earliest trial-start stamp); an entry
    is ``None`` only if a trial carried no usable timestamp at all.
    """
    t: List[Optional[float]] = field(default_factory=list)
    trial: List[int] = field(default_factory=list)
    # engagement
    iti_med_s: List[Optional[float]] = field(default_factory=list)
    # accuracy
    accuracy: List[Optional[float]] = field(default_factory=list)
    high_acc: List[Optional[float]] = field(default_factory=list)
    low_acc: List[Optional[float]] = field(default_factory=list)
    # strategy
    side_bias_left: List[Optional[float]] = field(default_factory=list)
    switch_rate: List[Optional[float]] = field(default_factory=list)
    win_stay: List[Optional[float]] = field(default_factory=list)
    lose_shift: List[Optional[float]] = field(default_factory=list)
    cue_follow: List[Optional[float]] = field(default_factory=list)
    # closed-loop trigger signals
    dir_bias: List[Optional[float]] = field(default_factory=list)
    sched_alt_rate: List[Optional[float]] = field(default_factory=list)
    # per-trial marks (the raw, un-windowed facts behind the rate series), for a
    # trial-by-trial choice raster (the Metrics tab's choice-raster panel;
    # docs/decisions/0127). One entry per completed trial, parallel to ``trial``:
    #   choice  - "LEFT" / "RIGHT" / None (unusable side)
    #   correct - True if scored CORRECT, else False (completed => never None)
    #   probe   - unrewarded probe trial (probe_blocks.py)
    #   oob     - reinforced/uncoerced (not intervention, not probe)
    choice: List[Optional[str]] = field(default_factory=list)
    correct: List[bool] = field(default_factory=list)
    probe: List[bool] = field(default_factory=list)
    oob: List[bool] = field(default_factory=list)
    # dashboard twins (docs/decisions/0237); rates are rolling like switch_rate
    alt_rate: List[Optional[float]] = field(default_factory=list)
    lose_switch: List[Optional[float]] = field(default_factory=list)
    win_switch: List[Optional[float]] = field(default_factory=list)
    cue_switch_rate: List[Optional[float]] = field(default_factory=list)
    #   cue_side     - the arm the choice cue pointed to (LEFT / RIGHT / None)
    #   cue_switched - the cue changed side from the previous trial (None when
    #                  there is no usable previous trial)
    cue_side: List[Optional[str]] = field(default_factory=list)
    cue_switched: List[Optional[bool]] = field(default_factory=list)
    # non-stem trips so far, up to and including those just before each trial;
    # None throughout when the snapshot has no excursion log
    nonstem_cum: List[Optional[int]] = field(default_factory=list)
    nonstem_cum_left: List[Optional[int]] = field(default_factory=list)
    nonstem_cum_right: List[Optional[int]] = field(default_factory=list)
    # context
    blocks: List[BlockSpan] = field(default_factory=list)
    probe_blocks: List[ProbeBlockSummary] = field(default_factory=list)
    nonstem_gaps: List[NonstemGap] = field(default_factory=list)
    t0_iso: Optional[str] = None
    window_n: int = DEFAULT_WINDOW
    iti_window_n: int = DEFAULT_WINDOW

    def __len__(self) -> int:
        return len(self.trial)


@dataclass
class _Point:
    """Pre-reduced per-completed-trial facts the windowed rates sum over."""
    x: Optional[float]
    trial: int
    oob: bool                       # reinforced (uncoerced, non-probe) trial
    probe: bool                     # unrewarded probe trial (probe_blocks.py)
    probe_trigger: bool             # the always-correct probe trigger trial (0134)
    correct: bool
    choice: Optional[str]           # LEFT / RIGHT / None
    cue: Optional[str]              # HIGH / LOW / None (planned choice cue)
    cue_side: Optional[str]         # cued arm LEFT / RIGHT / None
    correct_arm: Optional[str]
    sched_state: str
    kind: str
    sched_alt: Optional[float]
    iti: Optional[float]
    # pair facts relative to the PREVIOUS completed trial (own-pair rules)
    pair_valid: bool
    switched: bool
    prev_correct: bool
    prev_incorrect: bool
    repeat_cued: bool               # own pair whose cue pointed to the previous choice
    cue_switched: Optional[bool]    # cue side changed vs the previous trial


def _cue_side(cue: Optional[str], high_tone_is_left: bool) -> Optional[str]:
    """Map a planned choice cue (HIGH/LOW) to the cued arm, or None if unknown.
    Mirrors ``choice_signals.cue_side`` and ``phase3_stats``' HIGH/LOW split."""
    if cue == HIGH:
        return LEFT_LABEL if high_tone_is_left else RIGHT_LABEL
    if cue == LOW:
        return RIGHT_LABEL if high_tone_is_left else LEFT_LABEL
    return None


def _to_float(s: Optional[str]) -> Optional[float]:
    """A stringified float cell (e.g. the row's ``alt_rate``) as a float, or
    None when absent/blank/unparseable."""
    if not s:
        return None
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _rate(num: int, den: int, min_den: int) -> Optional[float]:
    """A masked rate num/den, or None if the denominator is below ``min_den``."""
    return (num / den) if den >= min_den and den > 0 else None


def _row_iti(rows: Tuple[Phase3RowView, ...], r: int) -> Optional[float]:
    """Dead-time ITI for row ``r``: ``trial_start_iso[r] - trial_end_iso[r-1]``
    in seconds, or None when either stamp is missing/unparseable (or r == 0). A
    negative gap (a clock anomaly - a trial can't start before the prior one
    ends) is dropped rather than plotted."""
    if r <= 0:
        return None
    start = _parse_iso(rows[r].trial_start_iso)
    prev_end = _parse_iso(rows[r - 1].trial_end_iso)
    if start is None or prev_end is None:
        return None
    gap = (start - prev_end).total_seconds()
    return gap if gap >= 0.0 else None


def _row_x_iso(row: Phase3RowView) -> Optional[str]:
    """The best available wall-clock stamp to place a trial on the time axis:
    its start, else the cue-on, else the scored-choice, else its end."""
    return (row.trial_start_iso or row.choice_cue_on_iso
            or row.choice_time_iso or row.trial_end_iso)


def build_traces(snapshot: Optional[Phase3StateSnapshot], *,
                 window_n: int = DEFAULT_WINDOW,
                 iti_window_n: Optional[int] = None,
                 min_den: int = DEFAULT_MIN_DEN) -> TraceResult:
    """Reduce a published Phase 3 snapshot to per-completed-trial rolling traces.

    Reads only the frozen snapshot (no I/O, no locks), so it is safe to call on
    the Tk poll with whatever ``published_state()`` returned. ``window_n`` sizes
    the trailing rolling window for the rate series (most-recent completed
    trials); ``iti_window_n`` sizes the ITI median's own window (defaults to
    ``window_n``) so the engagement signal can be smoothed over a shorter span;
    ``min_den`` is the smallest denominator a rate is reported at. A ``None`` or
    empty snapshot yields an empty result.
    """
    n = max(1, int(window_n))
    ni = n if iti_window_n is None else max(1, int(iti_window_n))
    md = max(1, int(min_den))
    rows: Tuple[Phase3RowView, ...] = snapshot.rows if snapshot is not None else ()
    high_left = snapshot.high_tone_is_left if snapshot is not None else True
    if not rows:
        return TraceResult(window_n=n, iti_window_n=ni)

    # t0 = the earliest parseable trial-start stamp in the table (the session's
    # wall-clock origin for the x-axis). Fall back to any usable stamp so a
    # session that predates trial_start logging still plots.
    t0 = None
    t0_iso: Optional[str] = None
    for row in rows:
        dt = _parse_iso(row.trial_start_iso) or _parse_iso(_row_x_iso(row))
        if dt is not None and (t0 is None or dt < t0):
            t0 = dt
            t0_iso = row.trial_start_iso or _row_x_iso(row)

    # First pass: reduce each COMPLETED trial to a _Point (keeping its row index
    # so ITI can reach the physically-preceding row, completed or not).
    pts: List[_Point] = []
    prev_completed: Optional[Phase3RowView] = None
    for r, row in enumerate(rows):
        if row.outcome not in (CORRECT, INCORRECT):
            continue
        choice = row.chosen_arm if row.chosen_arm in (LEFT_LABEL, RIGHT_LABEL) else None
        cue = row.choice_cue if row.choice_cue in (HIGH, LOW) else None
        probe = row.probe == "1"
        probe_trigger = row.probe_trigger == "1"
        # Reinforced (uncoerced) trials feed the accuracy/strategy series: neither
        # an intervention block trial NOR an unrewarded probe (probe extinction must
        # not drag the reinforced line down). See docs/decisions/0115-probe.
        oob = row.sched_state != INTERVENTION_LABEL and not probe
        x_dt = _parse_iso(_row_x_iso(row))
        x = (x_dt - t0).total_seconds() if (x_dt is not None and t0 is not None) else None

        # Own-pair facts vs the previous COMPLETED trial (docs/decisions/0093):
        # a genuine trial-to-next-trial transition of the rat's OWN choices -
        # consecutive trial numbers (so an abandoned / in-block trial between
        # them breaks the pair), neither trial in-block, both arms L/R.
        pair_valid = switched = prev_correct = prev_incorrect = repeat_cued = False
        cue_switched: Optional[bool] = None
        cue_side = _cue_side(cue, high_left)
        if prev_completed is not None:
            pchoice = (prev_completed.chosen_arm
                       if prev_completed.chosen_arm in (LEFT_LABEL, RIGHT_LABEL) else None)
            consecutive = row.trial == prev_completed.trial + 1
            # Neither trial coerced (intervention) NOR unrewarded (probe): a probe
            # is not the rat's freely-reinforced strategy, so it breaks the pair.
            neither_block = (row.sched_state != INTERVENTION_LABEL
                             and prev_completed.sched_state != INTERVENTION_LABEL
                             and not probe and prev_completed.probe != "1")
            both_chose = choice is not None and pchoice is not None
            # The cue lane's switched/repeated mark only needs two adjacent scored
            # trials (in-block too), as choice_signals.cue_switched does.
            prev_cue_side = _cue_side(
                prev_completed.choice_cue if prev_completed.choice_cue in (HIGH, LOW)
                else None, high_left)
            if consecutive and both_chose and cue_side and prev_cue_side:
                cue_switched = cue_side != prev_cue_side
            if consecutive and neither_block and both_chose:
                pair_valid = True
                switched = choice != pchoice
                prev_correct = prev_completed.outcome == CORRECT
                prev_incorrect = prev_completed.outcome == INCORRECT
                # The cue told the rat to repeat its own last choice: the
                # alt-rate sample (offline alt_history._sample_mask).
                repeat_cued = cue_side == pchoice

        pts.append(_Point(
            x=x, trial=row.trial, oob=oob, probe=probe, probe_trigger=probe_trigger,
            correct=row.outcome == CORRECT,
            choice=choice, cue=cue, cue_side=cue_side,
            correct_arm=row.correct_arm if row.correct_arm in (LEFT_LABEL, RIGHT_LABEL) else None,
            sched_state=row.sched_state or "NORMAL", kind=row.block_kind or "",
            sched_alt=_to_float(row.alt_rate), iti=_row_iti(rows, r),
            pair_valid=pair_valid, switched=switched,
            prev_correct=prev_correct, prev_incorrect=prev_incorrect,
            repeat_cued=repeat_cued, cue_switched=cue_switched))
        prev_completed = row

    excursions = snapshot.excursions if snapshot is not None else ()
    credits, trailing = _credit_nonstem(excursions)
    # A completed trial is always an up-stem trip, so trials without any
    # excursion rows mean the session predates the log: no counts, not zeros.
    has_log = bool(excursions) or not pts
    out = TraceResult(t0_iso=t0_iso, window_n=n, iti_window_n=ni)
    for j in range(len(pts)):
        w = pts[max(0, j - n + 1): j + 1]
        p = pts[j]
        out.t.append(p.x)
        out.trial.append(p.trial)

        # Raw per-trial marks for the choice raster (docs/decisions/0127): the
        # same reduced facts the rolling rates below sum over, exposed one-per-
        # trial so the raster and those rates can't drift apart.
        out.choice.append(p.choice)
        out.correct.append(p.correct)
        out.probe.append(p.probe)
        out.oob.append(p.oob)

        # Engagement: rolling median dead-time ITI over its OWN window
        # (``iti_window_n``, often shorter than the rate window so it reacts
        # faster); a single sample is informative, so no min_den gate here.
        wi = pts[max(0, j - ni + 1): j + 1]
        itis = [q.iti for q in wi if q.iti is not None]
        out.iti_med_s.append(_median(itis))

        # Accuracy over the out-of-block completed trials in the window.
        oob = [q for q in w if q.oob]
        out.accuracy.append(_rate(sum(1 for q in oob if q.correct), len(oob), md))
        hi = [q for q in oob if q.cue == HIGH]
        lo = [q for q in oob if q.cue == LOW]
        out.high_acc.append(_rate(sum(1 for q in hi if q.correct), len(hi), md))
        out.low_acc.append(_rate(sum(1 for q in lo if q.correct), len(lo), md))

        # Strategy (out-of-block trials with a valid choice).
        sided = [q for q in oob if q.choice is not None]
        out.side_bias_left.append(
            _rate(sum(1 for q in sided if q.choice == LEFT_LABEL), len(sided), md))
        cueable = [q for q in oob if q.choice is not None and q.cue_side is not None]
        out.cue_follow.append(
            _rate(sum(1 for q in cueable if q.choice == q.cue_side), len(cueable), md))

        # Own-pair strategy rates (behavioural alternation + win-stay/lose-shift).
        pairs = [q for q in w if q.pair_valid]
        out.switch_rate.append(
            _rate(sum(1 for q in pairs if q.switched), len(pairs), md))
        after_correct = [q for q in pairs if q.prev_correct]
        out.win_stay.append(
            _rate(sum(1 for q in after_correct if not q.switched), len(after_correct), md))
        after_incorrect = [q for q in pairs if q.prev_incorrect]
        out.lose_shift.append(
            _rate(sum(1 for q in after_incorrect if q.switched), len(after_incorrect), md))

        # Cue-aware alternation (offline rolling_metrics.alt_rate): of the own
        # pairs where the cue said "repeat", the fraction the rat switched anyway.
        # Split by N-1's outcome for lose-/win-switch. Switching here is an error.
        rep = [q for q in pairs if q.repeat_cued]
        out.alt_rate.append(_rate(sum(1 for q in rep if q.switched), len(rep), md))
        rep_lose = [q for q in rep if q.prev_incorrect]
        out.lose_switch.append(
            _rate(sum(1 for q in rep_lose if q.switched), len(rep_lose), md))
        rep_win = [q for q in rep if q.prev_correct]
        out.win_switch.append(
            _rate(sum(1 for q in rep_win if q.switched), len(rep_win), md))
        # How often the presented cue changed side, over the same own pairs.
        cue_known = [q for q in pairs if q.cue_switched is not None]
        out.cue_switch_rate.append(
            _rate(sum(1 for q in cue_known if q.cue_switched), len(cue_known), md))
        out.cue_side.append(p.cue_side)
        out.cue_switched.append(p.cue_switched)

        # Cumulative non-stem trips credited to this trial or earlier ones (those
        # credited to abandoned trials included; trailing open-gap trips are not).
        if has_log:
            done = [c for t_, c in credits.items() if t_ <= p.trial]
            out.nonstem_cum.append(sum(len(c) for c in done))
            out.nonstem_cum_left.append(
                sum(1 for c in done for e in c if e.side == LEFT_LABEL))
            out.nonstem_cum_right.append(
                sum(1 for c in done for e in c if e.side == RIGHT_LABEL))
        else:
            out.nonstem_cum.append(None)
            out.nonstem_cum_left.append(None)
            out.nonstem_cum_right.append(None)

        # Signed directional-ERROR bias over out-of-block trials (b > 0 = left):
        # a left-pull is (cued/correct RIGHT, chose LEFT), a right-pull the
        # reverse; normalise by the error count, undefined (None) with no errors.
        # Mirrors phase3_stats._dir_bias. See debias.py / ADR-0090.
        left_pull = sum(1 for q in oob
                        if q.correct_arm == RIGHT_LABEL and q.choice == LEFT_LABEL)
        right_pull = sum(1 for q in oob
                         if q.correct_arm == LEFT_LABEL and q.choice == RIGHT_LABEL)
        errors = left_pull + right_pull
        out.dir_bias.append((left_pull - right_pull) / errors if errors else None)

        # Scheduler cue-aware alternation rate: a passthrough of the current
        # trial's recorded alt_rate (already a rate; blank outside an
        # intervention run), not re-windowed.
        out.sched_alt_rate.append(p.sched_alt)

    out.blocks.extend(_block_spans(pts))
    out.probe_blocks.extend(_probe_spans(pts))
    out.nonstem_gaps.extend(_nonstem_gaps(
        rows, credits, trailing,
        open_trial=(snapshot.current_index + 1
                    if snapshot is not None and snapshot.armed else None)))
    return out


def _credit_nonstem(excursions: Tuple[ExcursionRow, ...]
                    ) -> Tuple[Dict[int, List[ExcursionRow]], List[ExcursionRow]]:
    """Credit each denied non-stem trip to the trial of the NEXT up-stem trip in
    the log (offline ``rolling_metrics._nonstem_events``: a backward fill of
    ``linked_trial``). Returns ``{trial: [non-stem rows]}`` in log order plus
    the trailing trips no up-stem trip has followed yet."""
    credits: Dict[int, List[ExcursionRow]] = {}
    pending: List[ExcursionRow] = []
    for e in sorted(excursions, key=lambda r: r.event_index):
        if e.type == TYPE_NON_STEM:
            pending.append(e)
        elif e.type == TYPE_UP_STEM and e.linked_trial is not None:
            if pending:
                credits.setdefault(e.linked_trial, []).extend(pending)
                pending = []
    return credits, pending


def _gap(trial: int, trips: List[ExcursionRow], start_iso: Optional[str],
         open_: bool) -> NonstemGap:
    nl = sum(1 for e in trips if e.side == LEFT_LABEL)
    nr = sum(1 for e in trips if e.side == RIGHT_LABEL)
    side = "BOTH" if nl and nr else LEFT_LABEL if nl else RIGHT_LABEL if nr else ""
    stamps = [(dt, e.iso) for e in trips
              for dt in (_parse_iso(e.iso),) if dt is not None]
    first_dt, first_iso = min(stamps) if stamps else (None, "")
    start = _parse_iso(start_iso)
    detour = ((start - first_dt).total_seconds()
              if start is not None and first_dt is not None else None)
    return NonstemGap(trial=trial, n=len(trips), n_left=nl, n_right=nr, side=side,
                      first_iso=first_iso,
                      detour_s=detour if detour is None or detour >= 0 else None,
                      open=open_)


def _nonstem_gaps(rows: Tuple[Phase3RowView, ...],
                  credits: Dict[int, List[ExcursionRow]],
                  trailing: List[ExcursionRow],
                  open_trial: Optional[int]) -> List[NonstemGap]:
    """One :class:`NonstemGap` per credited trial, in trial order, plus an open
    gap for the trailing trips when ``open_trial`` is given (the session is
    armed). Without it the trailing trips are dropped, as offline."""
    start_by_trial = {r.trial: r.trial_start_iso for r in rows}
    out = [_gap(t, credits[t], start_by_trial.get(t), False)
           for t in sorted(credits)]
    if trailing and open_trial is not None:
        out.append(_gap(open_trial, trailing, None, True))
    return out


def _block_spans(pts: List[_Point]) -> List[BlockSpan]:
    """Contiguous runs of INTERVENTION completed trials as x-spans for shading,
    each carrying its in-block response trajectory (cumulative compliance +
    P(left); docs/decisions/0118). A run's span is [first.x, last.x]; runs with no
    usable x are skipped. In a block the forced arm IS the scored ``correct_arm``,
    so a correct trial == the rat complied - cumulative compliance is the running
    fraction correct within the run."""
    spans: List[BlockSpan] = []
    run: List[_Point] = []

    def flush() -> None:
        xs: List[float] = []
        trials: List[int] = []
        comp: List[Optional[float]] = []
        pl: List[Optional[float]] = []
        complied = scored = left = choices = 0
        for q in run:
            scored += 1
            if q.correct:
                complied += 1
            if q.choice is not None:
                choices += 1
                if q.choice == LEFT_LABEL:
                    left += 1
            if q.x is not None:
                xs.append(q.x)
                trials.append(q.trial)
                comp.append(complied / scored)
                pl.append((left / choices) if choices else None)
        if xs:
            spans.append(BlockSpan(
                start_t=min(xs), end_t=max(xs), kind=run[0].kind,
                xs=tuple(xs), compliance=tuple(comp), pleft=tuple(pl),
                start_trial=run[0].trial, end_trial=run[-1].trial,
                trials=tuple(trials)))
        run.clear()

    for p in pts:
        if p.sched_state == INTERVENTION_LABEL:
            run.append(p)
        elif run:
            flush()
    if run:
        flush()
    return spans


def _probe_spans(pts: List[_Point]) -> List[ProbeBlockSummary]:
    """Contiguous runs of unrewarded PROBE completed trials, each as an x-span plus
    its per-block accuracy (correct / scored), for shading + the accuracy marker.
    The span covers the whole run (including the correct-choice trigger trial), but
    the accuracy + ``n`` are computed over the BLOCK trials only - the always-correct
    trigger (probe_trigger; docs/decisions/0134) is excluded so it can't inflate the
    latent-knowledge read-out. A run with no usable x is skipped. See
    docs/decisions/0115-probe."""
    spans: List[ProbeBlockSummary] = []
    run: List[_Point] = []

    def flush() -> None:
        xs = [q.x for q in run if q.x is not None]
        if xs:
            block = [q for q in run if not q.probe_trigger]
            n = len(block)
            acc = (sum(1 for q in block if q.correct) / n) if n else None
            spans.append(ProbeBlockSummary(start_t=min(xs), end_t=max(xs),
                                           n=n, accuracy=acc,
                                           start_trial=run[0].trial,
                                           end_trial=run[-1].trial))
        run.clear()

    for p in pts:
        if p.probe:
            run.append(p)
        elif run:
            flush()
    if run:
        flush()
    return spans
