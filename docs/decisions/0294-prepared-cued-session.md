# ADR 0294: Run and record the cued session shown in the preview

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent on behalf of Céline Drieu
- **Affects:** WP-DC05d; Phase 3 controls, trial displays, commands, recording and audit
- **Supersedes / Superseded by:** Replaces ADR-0279's Files / Tab controls and sizing for new runs; retains historical readers. Partly superseded by [ADR-0332](0332-fresh-procedure-choice.md): blank no longer follows the roster and no choice is kept for a repeat

## Context

Changing one setting under Tab could discard the animal's assignment,
mapping and daily target. Saving that screen as defaults could instead
copy one animal's settings to others. Even a matching seed does not prove
the same trial order: at seed 42, changing the block size from 10 to 20
changed 90 of 200 correct arms in the review example.

## Decision

Select by stable procedure key. Blank follows the roster, then the base
file. Keep the animal's mapping and daily target. Only an isolated `000`
dry run can supply a separate explicit side. Compare **Usual** and **This
session** from the same inputs. Discard session edits on an animal, task
or procedure change and on Stop, even for an immediate repeat.
An explicit key stays selected for a repeat on the same animal. Bind it
to the animal on the same roster read that prepares the session. Clear it
and the dummy side if the ID changes, becomes invalid or an alias moves to
another animal. Otherwise the key would silently override the next
animal's assignment, even with no edits.

Use one [preview](0291-preview-one-session.md) for both ribbons, Planned
trials and the probe draws before Arm. Keep the seed across refresh and
reward edits; **New** redraws it. Mark an order that a probe or correction
can change as provisional. Preview alone cannot run the task.

Arm uses the prepared settings, seed, measured valve duration and sound
commands. Check the raw liquid declaration against the procedure, not a
substituted default. A volume edit is in µL; neither a duration box nor
the daily target can replace the measured conversion. Keep those values
through Start, a resumed run, Restart and Stop. Start requires the
[v3 record and original inputs](0292-record-prepared-plan.md).

For every tone procedure, require HIGH above LOW before and after
calibration. Otherwise the correct side could be rewarded for the opposite
pitch while the recorded labels still look right. AM ignores tone settings.

Edit the shared base or named procedure from disk, never from the session.
Validate affected assignments, show differences and potential users, and
check for stale inputs again after confirmation. Change only edited fields
so inherited settings remain inherited. For a separate auditory variant,
copy the complete pilot under a new key with its own label and explicit
`pilot_type`. That selects the original checks without linking the two
copies or changing an assignment.

## Alternatives considered

- Re-reading calibration during a run could put a different gain or reward
  duration in the commands than in the recording.
- Comparing every final row to the preview would flag real adaptations.
  Check the fixed schedule parameters in the header and summary, and
  compare the original rows only when not provisional. Allow extensions.

## Consequences

Blank and existing named procedures remain available. No roster migration,
automatic reassignment or change of defaults. Arm can still activate the
task before Start; lifecycle changes, including removing Arm and Restart,
belong to DC06. A consistent recording does not prove physical delivery.

## Evidence / links

[Design §§3, 5–8](../system-design.md), [operator steps](../operator-runbook.md#4-task-setup-task-tab),
[record format](../records-schema.md#session_settings_usedjson-v3-prepared-training-plans),
[preparation](../../host/tmaze/core/session/session_plan.py) and
[plan and audit tests](../../host/tests/test_plan_record.py).
