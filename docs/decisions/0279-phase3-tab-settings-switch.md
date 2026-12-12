# ADR 0279: The Phase 3 tab gets "Settings from: Files / Tab", new boxes, and settings frozen for the recording

- **Status:** Accepted
- **Date:** 2026-12-11
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/phase3_controller.py`,
  `host/tmaze/core/phase3/phase3_config.py` (`reward.reward_ul`,
  `default_reward_ul`, `LIVE_APPLIED_KEYS`),
  `host/tmaze/core/phase3/session_cap.py` (`resolve_reward_ul` order,
  `SOURCE_CONFIG_UL`, `SOURCE_TAB_UL`),
  `host/tmaze/core/phase3/settings_source.py` (`tab_values_from`,
  `defaults_to_save`, the "no side" refusal), `host/tmaze/ui/tooltip_text.py`
- **Supersedes / Superseded by:** supersedes in part ADR-0070 (tone pitches,
  noise rates, probe window and length and the session limit were
  "hand-edit only"), ADR-0190 and ADR-0243 (the session limit and the cue
  ticks applied at once mid-session), ADR-0210 (a re-tick or Restart inside a
  recording took the tab's edited values), ADR-0270 (each tick inside a
  recording sized the reward again), ADR-0275 (the tab's own cue type
  kept for Save and the next rat) and ADR-0276 (the probe tick unticked by
  default for every rat). Their other decisions stand.

## Context

Until now the Phase 3 tab's boxes were filled from `host/phase3.json` at launch
and Reload, and whatever was in them when Arm was ticked ran, saved or not,
with nothing on screen saying a box differed from the file. Some settings
(tone pitches, noise rates, the probe window, the session limit) had no box at
all and could only be changed by editing the file. With per-rat presets
(ADR-0274) and two cohorts on one day, the operator needs to see what a rat
will get, and to choose deliberately between "what the files say" and "what I
typed".

WP-4M8a (ADR-0277) built the bundle record and WP-4M8b (ADR-0278) the pure
*core* (plain code with no screen; see
[glossary: pure core](../glossary.md#core-pure-core--shell-thin-shell)) that
gives every setting and its source for either choice. This decision puts the
choice on screen. The owner's decisions (2026-12-11) are in the handover plan's
WP-4M8 and WP-4M8c entries.

## Decision

**The switch.** "Settings from: Files / Tab" on the Phase 3 tab, a clean
either/or:

- **Files** (the default): `phase3.json`, the rat's preset laid over it, and
  the rat's roster reward and side. Every box shows that value and is greyed
  out, except the seed and the "Probe this session" tick.
- **Tab**: the boxes decide. The preset and the roster's reward and side are
  not used. Tab starts from the Files values for that rat, so flipping changes
  nothing until a box is edited, with one exception: a rat with a blank roster
  side starts Tab with neither side button selected.
- The switch goes back to Files when the Animal ID changes and after each Stop,
  and cannot be moved while Phase 3 is armed or a recording runs.

**New boxes.** Noise fast / slow rate, tone high / low pitch, the probe windows
(typed as `40-100`, several separated by commas) and length, the session limit
(on/off, trials, minutes), FAST/HIGH = LEFT / RIGHT buttons (the label follows
the cue type), and a reward in uL beside Pulse (ms) with a uL / ms toggle (only
the chosen box is used).

**Frozen for the recording.** Every value is taken once, at a fresh Arm outside
a recording, and kept for the whole recording: a Restart (which still starts a
fresh trial budget, ADR-0262) or an untick and re-tick inside the recording
keeps the recording's values. While armed or recording every box, Save and
Reload are greyed out, so what is shown is what runs. Only
`reward.min_interval_ms` (no box, file only) is still read at once
(`LIVE_APPLIED_KEYS`).

**"Tab" checks at Arm** (ADR-0278's list plus one): no side selected; a value
the rig cannot use; an uncalibrated tone; AM noise below protocol 11 or not
reported yet; a limit beyond the schedule length; a uL value not above 0 or with
no measured curve. Each undoes the tick with a plain message.

**Reward.**

- `phase3.json` gets `reward.reward_ul` (null = use `reward.pulse_ms`): the
  default volume for a rat whose roster has no `reward_ul`. It is the same name
  as the "Tab" record's row, so it means one thing everywhere.
- Under Files the reward comes from (owner): the roster's `reward_ul`, then
  `phase3.json`'s `reward.reward_ul`, then the roster's `daily_water_ml`
  (derived under the limit, ADR-0191), then Pulse (ms). The daily target still
  drives the water readout.
- Under Tab the uL box (through the reward calibration) or the ms box decides,
  and no water target is shown or recorded (`water_target` is null).

**Save.** The button reads "Save to phase3 defaults". It writes every box as
shown, in either position (the operator is trusted), plus the reward (uL or ms,
as the toggle says) and the side. It first lists the defaults that will change
and asks OK / Cancel, and refuses while no side is selected. It never writes the
roster, the presets file, the seed or the probe tick. Under Files this can write
a rat's roster reward or preset values as the defaults for every rat without
them; the list shows it.

**Probe tick.** Still editable in both positions; on a new rat and after a
Stop it starts from the preset's probe on/off, else `phase3.json`'s. A Reload
leaves it as it is (owner, review).

**Edit notes.** During a recording the `auto:config_edit` note (ADR-0243)
watches the loaded `phase3.json` under Files (the boxes keep showing the run,
so a Reload would otherwise be hidden behind them) and the boxes under Tab.
Each note says the change "applies only at the next Arm outside a recording",
except `reward.min_interval_ms` ("applied now").

**Record.** `session_settings_used.json` is built by `files_settings` /
`tab_settings`. Under Files the boxes are labelled `phase3.json` (or
`preset:<name>` / `animals.json`) instead of `tab`; under Tab, `tab` for every
box. A preset not used under Tab keeps its manifest `cued_preset` block
{name, file, sha256} with `"used": false` (absent = used, as in older bundles)
and its presets-file copy. Start is blocked by a changed presets file only
when the preset is used (owner, review: block only when the change could make
it unclear what the rat ran on); for an unused preset the manifest's sha256 is
taken from the file as copied at Start, so the record and the copy agree.

## Alternatives considered

- **Keep the tab's boxes live in "Files"** (edit without flipping). Rejected by
  the owner: then "Files" would not mean the files.
- **Cue ticks and the limit applied at once mid-session, as before.** Rejected:
  the bundle's record is written once, at Start, so a mid-recording change made
  it untrue for the later trials; one rule (frozen for the recording) is easier
  to explain.
- **Apply edits at a Restart inside the recording, as the Pulse box did.**
  Rejected for the same reason; a correction now needs Stop and a new
  recording.
- **Save only in "Tab".** Rejected by the owner; the confirmation list is the
  safeguard instead.
- **A separate default key (`reward.default_reward_ul`).** Rejected: one key
  with one meaning.
- **The daily target before `phase3.json`'s default volume.** Rejected by the
  owner.

## Consequences

- A fourth deliberate change to a Cohort 1 session: the boxes are greyed in
  Files (flip to Tab to change sounds or cue ticks), a Pulse edit no longer
  takes effect at a mid-recording Restart, and a mid-session Reload no longer
  changes the cue ticks or the limit. A Cohort 1 rat in Files arms with the same
  values as before.
- Every new record, Cohort 1's included, has one more row, `reward.reward_ul`
  (null for today's file), and labels the old tab-held keys `phase3.json`.
- The trial file's `reward_pulse_source` and the manifest's `reward_policy` /
  `cue_mapping` may now say `phase3.json:reward_ul`, `tab:reward_ul` or `tab`.
- A Save on the rig PC changes the tracked `host/phase3.json` in the live
  checkout; the runbook tells the operator to tell the developer, and the
  Gate 4-I docs commit says how it is committed.
- The live `host/phase3.json` note still says "hand-edit here only"; it is left
  for the Gate 4-I docs commit so the gate's comparison gains no new
  difference. The built-in note (`_SCHEMA`) is updated.
- Implemented in two commits: the core (with this record), then the tab.

## Evidence / links

- Plans: the smaller Phase 4 plan's WP-4M8 and WP-4M8c entries; the master
  plan's amended "Cued presets" contract and Cohort 1 safety rule.
- ADR-0270 (volume without a measured curve), ADR-0274 to ADR-0278.
- Tests: `tests/test_settings_source.py`, `tests/test_session_cap.py`,
  `tests/test_phase3_config.py`, `tests/test_phase3_presets_wiring.py`
  (including the no-preset golden comparison), `tests/test_session_phase3_wiring.py`,
  `tests/test_phase3_settings_from_wiring.py`.
