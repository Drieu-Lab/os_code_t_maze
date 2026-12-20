# ADR 0331: Show one-based trial numbers to people; keep zero-based indices in data

- **Status:** Accepted
- **Date:** 2026-12-19
- **Author / Agent:** Agent (Cursor) on behalf of Ravi (RJ)
- **Affects:** host/tmaze/core/session/session_notes.py,
  host/tmaze/core/session/session_summary.py,
  host/tmaze/ui/session_controller.py, host/tmaze/core/phase3/spatial_ribbon.py,
  docs/bundle-data-dictionary.md, docs/operator-runbook.md, docs/glossary.md
- **Supersedes / Superseded by:** —; resolves the numbering mismatch left
  open in [0329](0329-rig-view-space-priority.md) point 7 and
  [0330](0330-camera-led-rig-view.md)

## Context

Each note carries `trial_index`, the Phase 3 trial in progress when it was
stamped, counted from 0 (`Phase3ControlView.current_trial_index()` returns
the snapshot's `current_index`). The Notes dialog's Trial column and the
text summary's note lines printed that value as is, so a note on the first
trial read "trial 0". Everything else people read counts from 1: the trial
CSV's `trial` column, the trial ribbon, the Phase 3 status line, probe
messages and the bundle checker. Mark moment therefore showed only the time
([0329](0329-rig-view-space-priority.md)).

Ravi decided on 2026-12-19: every human-facing trial number is 1-based, as
on the ribbon and in the trial CSV; internal 0-based indices and
machine-readable data stay as they are; historical records are not
rewritten; trial numbers are kept distinct from attempt numbers.

## Decision

1. `session_notes.trial_number(trial_index)` is the one conversion: index
   + 1, or None when there is no trial (also for a value that is not a
   number). `trial_label()` gives `"trial N"` or "".
2. The Notes dialog's Trial column, the text summary's note lines and the
   camera ribbon's note marks use it.
3. Mark moment shows `Marked HH:MM:SS · trial N`, or the time alone when
   there is no trial (Rules Shaping, Free Recording, between sessions, a
   finished plan).
4. Unchanged: `trial_index` in `summary/notes_<id>.jsonl`, in the summary
   JSON's `notes` list and in the session-cap record; the trial CSV's
   `trial` and `attempt`; `current_trial_index()`. Saved text summaries are
   not rewritten. No schema or format number changes, because no saved
   field changes meaning.
5. A trial number is not an attempt number. A trial re-run after an
   interruption keeps its trial number; the trial CSV's `attempt` counts
   the runs. The notes carry no attempt.

## Alternatives considered

- **Store 1-based numbers in the notes** — would change the meaning of a
  saved field and split old and new bundles; Ravi ruled out changing the
  data contracts.
- **Add a 1-based `trial` field beside `trial_index`** — duplicates a value
  readers can compute, and needs a schema bump for no new information.
- **Leave the trial out of Mark moment** — loses a useful cue now that all
  surfaces agree.

## Consequences

- The Notes dialog, Mark moment, the ribbon and the text summary agree with
  the trial CSV.
- A text summary written before this change shows notes one trial lower
  than one written after (the old "trial 4" is the new "trial 5"). Live
  sessions switch at the merge that brings this change into the live
  checkout, not on the day it was written, and a bundle does not record which
  code wrote it. The JSON summary and the notes file are unaffected, so
  analysis should read `trial_index`; the bundle data dictionary says how to
  tell an old text summary from a new one.
- A note stamped between trials carries the next trial, the one the ribbon
  shows as current; that is unchanged.

## Evidence / links

- Tests: `tests.test_session_notes.TestTrialNumber` (first trial, ordinary
  trial, missing or unreadable context, saved index unchanged),
  `tests.test_session_summary.TestNotes.test_note_trial_numbers_are_one_based`,
  `tests.test_session_day.SessionDay.test_trial_numbers_agree_across_surfaces`
  (Mark moment, Notes dialog, ribbon current trial and marks, saved
  `trial_index`, text summary, and Mark without trial context in one
  running session), `tests.test_spatial_ribbon.MarksTest`.
- Verification class: changes text in saved summaries, so the full host
  suite ([0328](0328-gui-verification-by-risk.md)).
