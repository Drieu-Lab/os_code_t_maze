# ADR 0290: Prepare five pilot procedures without changing legacy tasks

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `rules.json`, `phase3_presets.json`, session preparation and legacy Arm
- **Supersedes / Superseded by:** extends [0289](0289-prepare-one-session-plan.md);
  Habituation top-ups and AM rates amended by [0326](0326-cohort-2-pilot-defaults.md).

## Context

The incoming operator needs adjustable starting procedures. Guided and
Independent have the same reward rules but different intended physical
setups. The existing noise template uses 2, not 24 Hz for its slow rate.
Generic presets inherit settings and the scheduler permits zero or many
probe windows. Those are valid elsewhere but can change a pilot silently.

## Decision

Use the five [named entries](../config-reference.md#five-pilot-procedures-dev-preparation-only)
as stable IDs. Keep labels and shaping guidance separate from commands.
Never infer an assignment from animal number, day or performance. Preserve
`phase3` for the auditory task. Explicit selection takes precedence over
the usual cued assignment without writing to the roster. Retain the old
blank path. The legacy Rules editor must preserve hidden pilot fields as
read: filling an omitted top-up count would silently turn it into three.
Because Save rewrites all profiles, refuse it if the loaded file no
longer matches disk, both before and after confirmation. Otherwise an
unrelated edit can restore a free reward the operator just disabled.
For cued pilots, legacy Files refuses Arm; Tab ignores all presets.

The owner confirmed on 15 December that the reward decision is at the
**first valid frame entering the choice zone**, not mid-arm. This replaces
the earlier midpoint wording. Preserve the fast one-frame default, scoring
and zone map. A request is not evidence of the physical valve sound or
delivery. Check these separately at Gate 4-I.

Check the combined settings after session edits. In particular, reject
disabled choice cues, return cues, reward on errors and active corrective
blocks. In tones, HIGH must remain above LOW before and after frequency
correction or the animal's side mapping could reverse. Reject zero gain
for any active experimental cue, including with no preset. A silent
command can still be logged as cue onset. A positive setting does not
prove the speaker worked; verify the sound on the rig. Require one
initiation window even with the probe off. The window
selects a random **threshold**, not a deadline. The first eligible correct
choice at or after it starts one omission, followed by ten further cued
omissions by default. Keep 40–100 and 120 normal trials / 60 minutes from
the base task since no replacement limits were specified.

## Alternatives considered

- Repurpose old profiles or restrict the scheduler globally: changes
  established behavior outside the pilots.
- Use the label or reward settings as identity: renames would split a
  history or identical rules would merge distinct procedures.
- Use the 105-event goal as a cap: changes training and confuses earning
  with delivery. The operator alone decides when to advance.

## Consequences

The five defaults can be adjusted between sessions. This step prepares
plans, not live runs. Preview and recording must carry the selected key,
guidance and actual differences forward. The session controller must
preserve probe history through Pause, reset for a new session and never
extend a session for a probe. Compare earned events using the saved
benchmark, separately from limits and estimated water. Physical actions
belong in notes, not inferences from a label.

## Evidence / links

- [System design §§5–8](../system-design.md#5-experimental-configuration-and-settings-ownership)
- [Plan comparisons and simulated pilot trips](../../host/tests/test_session_plan.py)
- [One-window trigger behavior](../../host/tmaze/core/phase3/probe_blocks.py)
