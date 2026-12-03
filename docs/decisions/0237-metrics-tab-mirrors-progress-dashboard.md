# ADR 0237: The live Metrics tab mirrors the offline progress dashboard

- **Status:** Accepted
- **Date:** 2026-12-03
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Affects:** `host/tmaze/core/phase3/phase3_traces.py` (new series +
  `NonstemGap`), `host/tests/test_phase3_traces.py`; in follow-up commits
  `host/tmaze/ui/phase3_traces_view.py`, `host/tmaze/ui/phase3_choice_raster_view.py`,
  `host/tmaze/ui/tooltip_text.py`
- **Supersedes / Superseded by:** — (refines ADR-0114's wall-clock x-axis and
  ADR-0127's raster colours; mirrors drieu_lab_analysis ADR-0168 / ADR-0170)

## Context

The lab reads two views of the same behaviour: the live Metrics tab during a
session (ADR-0114 traces, ADR-0127 choice raster) and the offline progress
dashboard (`drieu_lab_analysis/src/tmaze_analysis/progress_dashboard.py`)
afterwards. They had drifted apart:

- The dashboard has an alternation panel with a cue-aware **alt rate**, its
  **lose-/win-switch** split and the schedule's **cue-switch rate**, a cue lane in
  the trial-sequence panel, cumulative **non-stem excursion** counts, and vertical
  lines marking each gap where the rat made non-stem trips (darker = more time
  lost before the next trial). The live tab had none of these.
- The live tab's only alternation figure was the scheduler's `alt_rate`
  passthrough, which is 0.0 whenever the alternation detector is off. Detectors
  are off since ADR-0234, so the live tab showed nothing useful there.
- The traces used minutes on the x-axis and the raster trial numbers, with
  different colours from the dashboard, so the two could not be read side by
  side.

## Decision

Make the Metrics tab a live twin of the dashboard, with the offline definitions:

- **Series (pure core, this commit).** `phase3_traces.build_traces` computes,
  from the snapshot rows alone, `alt_rate` = P(switch | own pair whose cue
  pointed to the rat's previous choice), `lose_switch` / `win_switch` (those
  samples split by whether the previous trial was an error / correct),
  `cue_switch_rate` (cue changed side, over own pairs), the cue-lane marks
  `cue_side` / `cue_switched`, cumulative non-stem counts `nonstem_cum` /
  `_left` / `_right`, and `nonstem_gaps` (one `NonstemGap` per trial gap with
  denied trips). Same rolling window and `min_den` (3) as the other live rates,
  and the same own-pair rules (ADR-0093). Each non-stem trip is credited to the
  trial of the next up-stem trip, as offline. These are computed in the tab, so
  they exist with the detectors off; they are display only and drive nothing.
- **Open gap.** Trailing trips after the last up-stem trip form an `open` gap at
  the next trial while the session is armed; the view measures its time lost
  from the first trip to now, so the marker darkens live. A stopped session or a
  replayed past session drops them, as offline does.
- **Traces view (follow-up).** x-axis = trial number (the dashboard's axis, and
  the raster's); new Alternation and Non-stem subplots; the scheduler's alt rate
  is shown only when the alternation detector is enabled.
- **Markers (follow-up).** A vertical line at x = trial - 0.5 (the gap before
  the credited trial) through the trial panels: LEFT `rgb(31,119,180)`, RIGHT
  `rgb(255,127,14)`, BOTH `rgb(227,119,194)`; opacity
  `0.35 + 0.65*min(detour_s/120, 1)` (0.6 when unknown); width `2 + min(n-1, 3)`.
- **Colours and raster encoding (follow-up).** The rig adopts the dashboard's
  colours (side-bias block `rgb(229,115,115)`, alternation `rgb(148,103,189)`,
  probe `rgb(46,160,44)`; lines accuracy black, HIGH `#1f77b4`, LOW `#ff7f0e`,
  switch `#9467bd`, alt `#6a3d9a`, P(left) `#d62728`) and its raster: up = RIGHT,
  down = LEFT, green correct / red incorrect, opacity 0.9 free / 0.3 in a block or
  probe, plus a cue lane (triangles at +/-1.35; filled = cue switched side,
  hollow = repeated, grey = unknown).

## Alternatives considered

- **Keep the scheduler's `alt_rate` as the live alternation figure.** Rejected:
  it is 0.0 with the detector off (ADR-0234), uses the detector's own window,
  and differed from the offline alt rate by 0.05-0.2 on average even when on.
- **Use the detector's definition offline instead.** Rejected: the dashboard's
  definition is the one in the lab's figures; the live tab follows it.
- **Keep minutes on the traces' x-axis.** Rejected by the operator: trial number
  matches the dashboard and the raster, and puts excursion markers in gaps
  between trials instead of at clock times.
- **Draw open-gap trips only once the next trial starts.** Rejected: a rat
  sitting in a long non-stem detour is exactly what the operator wants to see.

## Consequences

- The live and offline figures can be compared trial for trial; a change to one
  definition must be made in both (`rolling_metrics` / `alt_history` offline).
- The traces lose the wall-clock reading; the ITI subplot still gives time.
- Sessions recorded before the excursion log (2026-08-19) show no non-stem
  counts (None, not zero) and no markers.
- `TraceResult` grows; all new fields are additive with empty defaults.

## Evidence / links

- Parity check (one-off script, not committed), live `build_traces(window_n=20)`
  vs offline `rolling_metrics.build_traces(window=20)` on the 17 single-run
  sessions since 2026-08-19 with an excursion log: 0 differing points out of
  1,484 for `alt_rate`, `lose_switch`, `win_switch`, `cue_switch_rate`,
  `nonstem_cum*`, `cue_side`, `cue_switched`; all 107 non-stem gaps identical in
  trial, counts, side and detour.
- Tests: `test_phase3_traces.TestCueAwareAlternation`,
  `TestNonstemGapsAndCumulative` (same pattern as the offline test of that name).
- Offline: `drieu_lab_analysis` ADR-0168 (trial-sequence panel, lose-/win-switch,
  cue-switch rate) and ADR-0170 (non-stem markers); snapshot hand-off ADR-0236.
