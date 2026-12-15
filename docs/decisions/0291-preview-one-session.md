# ADR 0291: Keep temporary edits and the preview with one upcoming session

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `core/session/session_plan.py`, `core/session/session_preview.py`
- **Supersedes / Superseded by:** —; extends [0289](0289-prepare-one-session-plan.md)

## Context

Between screen refreshes, switching animals could leave the previous
animal's cues, limits or reward in the editor. Even with the same animal
and a blank preset box, a changed roster assignment could keep a 93-trial
exception from the previous procedure. With the same seed, the live
progress check also missed a different stimulus or reversed cue mapping.

An enabled shaping cap of zero or less withheld **every** earned reward
in a simulated six-left, one-right sequence. It did not turn the cap off.

## Decision

The caller reports every selection change immediately, even a partial ID
or a switch away and back. Keep the original selection for roster lookup,
but tie edits to the resolved ID, task and procedure, including legacy
presets. Stop, a selection change or an unconfirmed assignment discards
the draft. Reject late actions from earlier editors. Undo restores one
setting to usual; Reset clears all differences. Neither writes defaults.

Read each input once per refresh. Prepare both columns from those bytes
and the same raw port declarations. Include changed consequences such as
valve times, sources and inactive fields. An invalid draft or setup leaves
no current preview. If the assignment still holds, allow correction
without losing other edits, such as a probe opt-out.

Use the existing trial generator and an unarmed
[snapshot](../glossary.md#snapshot) of its initial rows. Mark the schedule
provisional when corrective or probe blocks can change it. Show enabled
probe windows and draws, not predicted triggers. The generated row count
is not the session limit. Compare the prepared plan **and** seed to decide
when the ribbons and list need redrawing. Keep the draw through refreshes
and ordinary edits. New redraws for this session only. Start the next
session from the file's pinned seed, if any, or draw afresh (ADR-0285).

Require at least one for the active fixed count or both uniform bounds.
Omit the whole shaping cap or use `null` for off; older empty block
spellings still work. Leave legacy Phase 2b at 3–5, pilots uncapped for
side bias, and session limits and Phase 3 corrections unchanged.

## Alternatives considered

- Compare only the final selection on refresh: misses a round trip.
- Build a second schedule in each view: the initial rows or probe draws
  could disagree with one another or the eventual task.

## Consequences

DC05a provides the logic only. DC05b checks recording compatibility.
DC05c–d must deliver selection events, validate editor entries and use
the same preview in both views. DC06 must recheck it at Start. A preview
does not establish that any cue played or reward was delivered.

## Evidence / links

- [System design §§3 and 5](../system-design.md), [pilot procedures](0290-pilot-procedures.md).
- [Preparation tests](../../host/tests/test_session_plan.py) and
  [preview tests](../../host/tests/test_session_preview.py): assignment changes,
  native trial rows, pinned and fresh seeds, same-seed mapping changes,
  stale edits and simulated side switches.
