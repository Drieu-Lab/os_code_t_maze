# ADR 0274: Per-rat cued presets laid over phase3.json, named in the roster

- **Status:** Accepted
- **Date:** 2026-12-11
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/phase3/cued_presets.py` (new),
  `host/phase3_presets.json` (new), `host/tmaze/core/records/animals.py`
  (`animals.json` schema v6: `task_preset`)
- **Supersedes / Superseded by:** Partly superseded by [ADR-0332](0332-fresh-procedure-choice.md): the roster's `task_preset` no longer selects a session's procedure

## Context

Cohort 1 and Cohort 2 will run the cued task (Phase 3) on the same days, but
the rig has one settings file for it, `host/phase3.json`. Cohort 2 needs its
own sound pair, probe window and session limit. Editing `phase3.json` between
rats would be error-prone and would change Cohort 1's sessions.

The owner also said (2026-12-11) that a preset should not be tied to a cohort:
rats in one cohort may get different settings, and each rat may move on at its
own pace. Cohort 1 (600 / 601 / 602) must run exactly as today (smaller Phase 4
plan, section 8).

## Decision

- **A preset** is a named block in `host/phase3_presets.json`, written in
  `phase3.json`'s own layout. It may hold only these settings (`PRESET_KEYS`):
  `cue.stimulus`, `cue.am_fast_hz`, `cue.am_slow_hz`, `sequence.high_tone_hz`,
  `sequence.low_tone_hz`, `sequence.probe_blocks.windows`,
  `sequence.probe_blocks.block_len`, `session_cap.enabled`,
  `session_cap.max_trials`, `session_cap.max_minutes`. Anything it leaves out
  comes from `phase3.json`. Adding a setting to the list is a package of its
  own.
- **The roster names it.** `animals.json` schema 5 -> 6 adds one text cell per
  rat, `task_preset` (default `""`). Blank means no preset: the rat runs on
  `phase3.json` alone. The experimenter names presets freely, most likely one
  per rat (e.g. `700`), and writes them by hand. Any non-blank cell names a
  preset, whatever its JSON type: a hand-typed whole number `700` is read and
  saved as the text `"700"`; any other non-text value is read as its text and
  so refused at arm as an unknown name. A cell is never silently read as "no
  preset".
- **Laid over in memory.** `apply_preset` returns a copy of the loaded settings
  with the preset's values in place, plus the list of settings it set (for the
  bundle record). `phase3.json` is never edited and keeps its strict check.
- **Refusals** (`preset_arm_problem`), each one message naming the file and the
  cell: the presets file cannot be read or does not exist; the name is not in
  it; the preset holds a setting not on the list; a value of the wrong JSON
  type (stricter than `phase3.json`'s loader, which turns `"false"` into on,
  `true` into a 1-trial limit and 8000.9 into 8000 Hz: `enabled` must be
  true/false, pitches, trial counts and block length whole numbers, rates and
  minutes numbers, windows pairs of whole numbers); an invalid `phase3.json`
  itself (named as such, not blamed on the preset); a value the rig cannot use
  (the same checks as `phase3.json`: noise 1-128 Hz with at most 3 decimals and
  fast above slow, probe ranges, limit above 0); a tone with no volume entry in
  `cue_calibration.json` when the sound is tones, for both pitches the session
  plays, whether they come from the preset or `phase3.json`; a trial limit above
  `sequence.max_trials` while the limit is on; a blank `high_tone_is_left` cell. A blank cell is
  never refused, whatever state the presets file is in.
- **Two templates ship**, usable directly in a cell and as starting points to
  copy: `template_tones` (tones 8000 / 4000 Hz) and `template_am_noise` (noise
  32 / 2 Hz). Both write out the probe (windows 40-100, 10 trials) and the
  limit (on, 120 trials, 45 minutes), so a copy shows every value it can
  change. Cohort 2's sound is tones for now; the owner has not decided it yet.
- **This package changes no screen.** Looking up the rat's preset at Arm,
  applying it, showing it and recording it is WP-4M5b.

## Alternatives considered

- **One preset per cohort** ("cohort2"). Rejected by the owner: rats within a
  cohort may differ or move on at different times.
- **Combinable presets** (a cell lists several small presets, one per setting
  group). Considered and dropped (owner, 2026-12-11). With one preset per rat
  there are no combinations to repeat, and one name per cell is easier to read
  and to log.
- **The settings as roster cells.** Rejected: the roster holds identity and
  water. Task settings there would grow it by one column per setting and split
  the cued task's settings across two repositories.
- **Refuse an uncalibrated tone only for pitches the preset sets.** Rejected
  (owner): a preset that switches to tones but leaves the pitches to
  `phase3.json` would still play an uncalibrated tone at full volume.

## Consequences

- Cohort 1 is unchanged: blank cells, `phase3.json` as before. Tests show a
  blank cell gets the same settings with a missing or broken presets file.
- The trial-limit refusal guards against typos only: the schedule grows past
  `sequence.max_trials` by itself if a rat runs on (ADR-0059), and probe
  trials run on top of the limit (ADR-0205).
- The noise firmware rule (protocol 11+) is not repeated here: Phase 3's
  existing arm block applies once the preset's sound reaches the tab (WP-4M5b).
- The roster file becomes v6 at the first Roster save with this code. The live
  file is upgraded at Gate 4-I, after the merge. Older code keeps the cell
  (ADR-0242).
- For WP-4M5b (recorded in its plan entry): add the presets file to the
  "changed since Arm" Start block (ADR-0248); keep the preset laid over during
  the run, because the session limit is re-read live (a Reload must not put a
  preset rat back on `phase3.json`'s limit); add `task_preset` to the Roster
  change log, which today lists only the form's fields; make Phase 3's
  existing noise firmware check see the preset's sound, and pass the real
  `cue_calibration.json` gains to the tone check; the owner's request for a
  preview of the preset when the Animal ID is typed.

## Evidence / links

- Smaller Phase 4 plan, sections 5 (WP-4M5a), 6 and 7; master plan "Locked
  Cross-WP Contracts" (`animals.json` v6, cued presets).
- `host/tests/test_cued_presets.py`, `host/tests/test_animals.py`
  (`TestSchemaV6`).
