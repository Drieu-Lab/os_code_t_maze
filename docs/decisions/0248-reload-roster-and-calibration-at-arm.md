# ADR 0248: Re-read the roster and reward calibration at arm, and block Start if they changed since

- **Status:** Accepted
- **Date:** 2026-12-05
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/phase3_controller.py` (`_on_enable_write`,
  `_reload_at_arm`, `files_changed_since_arm`, `armed_registry`, the Pulse box
  and the cue-calibration warning line), `host/tmaze/ui/session_controller.py`
  (`_start_session`, `_resolve_animal_id`), `host/tmaze/core/records/__init__.py`
  (`stamp_files`, `changed_since`), `host/tmaze/core/reward/reward_volume.py`
  (`calibration_path`), `host/tmaze/core/cue_calibration.py`
  (`uncalibrated_tones`).
- **Supersedes / Superseded by:** — (builds on ADR-0075, ADR-0091, ADR-0186,
  ADR-0191, ADR-0242)

## Context

Two files outside `phase3.json` decide what a Phase 3 session does:

- `animals.json` (resources repo) holds each rat's cue-to-side mapping and its
  reward volume (ADR-0186, ADR-0191).
- `host/reward_calibration.csv` turns that volume into a valve opening time
  (ADR-0091).

Until now the rig read each file once, the first time it needed it, and kept
the copy until the program was closed. A rat added in the Records Manager, or a
new calibration point, was not seen until the operator restarted Experiment
Control. With Cohort 2 joining, rats will be added while the GUI is open.

The obvious fix, re-reading at Session Start, is unsafe. The trial file header
(which records the cue mapping and the reward width the session ran with) is
written when Phase 3 is armed and the gate opens, from a snapshot the GUI
publishes. If Start re-read the files, the session could run with a mapping or
a width different from the one already written in its header.

The Phase 3 tab also shows a `Pulse (ms)` box. When `animals.json` sets a
reward for the rat, the rig uses that value and ignores the box, but the box
still looked editable, so an operator could type a width that had no effect.
And a tone whose frequency has no entry in `cue_calibration.json` plays at an
uncalibrated loudness without any warning.

## Decision

1. **Re-read at arm only.** When the Phase 3 Arm checkbox goes from unticked
   to ticked, the tab re-reads `animals.json` and `reward_calibration.csv` and
   records each file's modification time and a fingerprint of its contents
   (a *stamp*, `core.records.stamp_files`). Everything this arm publishes
   (cue mapping, reward width, the trial header) comes from those copies.
2. **Block Start if either file changed since arm.** `_start_session` asks the
   tab `files_changed_since_arm()` (`core.records.changed_since`: a file that
   was edited, deleted or newly created counts as changed; a file saved again
   with the same contents does not). If anything changed, Start stops before
   it creates a session folder, shows "re-arm Phase 3 first", and names the
   file. Unticking and re-ticking Arm clears it. Once the recording has
   stopped, that re-arm starts a fresh run (ADR-0210), so the content check
   keeps a Roster save that changed nothing from costing a stop-restart its
   run.
3. **One roster for both panels.** The session panel checks the typed animal id
   against the tab's armed roster (`armed_registry()`), not its own copy read
   at startup, so a rat added before arm is recognised at Start. A rat marked
   `active: false` (ADR-0242) starts normally with a warning in the status line
   ("600 is marked retired in animals.json").
4. **Pulse box locked when overridden.** While the reward width comes from
   `animals.json` (`reward_ul` or `daily_water_ml`), the `Pulse (ms)` box is
   disabled and a label beside it names the source. It is editable again when
   the width comes from `phase3.json`.
5. **Uncalibrated tone warning.** If the stimulus is a tone and a cue
   frequency has no gain entry in `cue_calibration.json`, a red line on the
   Phase 3 tab names the frequency, like the existing reward-calibration
   warning. The tab's regular refresh keeps it up to date, so it doesn't
   wait for the next arm. It does not block arming.
6. **Unreadable files are named.** If `animals.json` exists but can't be read
   at arm (a typo, a merge-conflict marker), the tab keeps the roster read at
   the previous arm and the red line says so. If there is no earlier roster,
   it says the rewards and cue sides come from `phase3.json`. A missing file
   is still allowed (ADR-0075) and shows no warning. Likewise, an unreadable
   `reward_calibration.csv` keeps the previous curve, and rows it had to skip
   (a typo in a number) are counted on the red line, because a skipped row
   silently changes the curve.
7. **No re-read during a recording.** Unticking and re-ticking Arm while a
   recording runs resumes the same run (ADR-0210), so it does not re-read
   either file. The run's volume tally and its Stop-time water target keep
   using the files it started with.

A registry passed in at construction (tests) is kept across arms and not
re-read.

## Alternatives considered

- **Re-read at Start.** Rejected: the header is already written by then (see
  Context), so the header could disagree with the session.
- **Watch the files and reload whenever they change.** Rejected: the mapping
  could change in the middle of a session. Reading at one known moment (arm)
  keeps every session tied to one version of each file.
- **Warn at Start instead of blocking.** Rejected: a warning is easy to click
  past, and the cost of re-arming is one untick and tick.
- **Block arming on an uncalibrated tone.** Rejected for now: the existing
  cohort runs with the tones already in the file, and a missing entry is a
  calibration gap, not a wrong session. A warning keeps it visible.

## Consequences

- Records edits made while the GUI is open take effect at the next arm, with no
  restart.
- An operator who edits `animals.json` (for example in the Records Manager)
  after arming must re-arm before Start. The message says so.
- The reward calibration cache in `reward_volume` is shared by the whole
  program, so re-reading it at arm also refreshes it for the other readers.
- Revisit if Phase 3 ever writes its header at Start rather than at arm.

## Evidence / links

- Plan WP-1D ("Reload rule (corrected)"); handover review items `[A-10]`,
  `[B-03]`, `[B-07]`.
- Tests: `host/tests/test_animals.py` (`TestArmStamps`),
  `host/tests/test_session_phase3_wiring.py` (`test_arm_rereads_the_roster`,
  `test_start_is_blocked_when_the_roster_changed_since_arm`,
  `test_start_is_blocked_when_the_reward_calibration_changed`,
  `test_rat_added_to_the_roster_before_arm_is_recognised_at_start`,
  `test_retired_rat_starts_with_a_warning`,
  `test_new_reward_calibration_changes_the_width_at_the_next_arm`,
  `test_unreadable_roster_at_arm_keeps_the_previous_one_and_warns`,
  `test_re_arming_during_a_recording_does_not_reload`), plus the Pulse-lock
  and uncalibrated-tone tests.
- WP-1D review (2026-12-05) asked for items 6 and 7. The second review asked
  for the content check in item 2, the calibration part of item 6 and the
  live tone warning in item 5 (`test_roster_saved_again_unchanged_does_not_block_start`,
  `test_unusable_reward_calibration_rows_are_named_at_arm`,
  `test_tone_warning_follows_the_calibration_without_an_arm`;
  `test_reward_calibration.py` `test_skipped_rows_are_counted`).
- Refs ADR-0242 (v5 `active` field).
