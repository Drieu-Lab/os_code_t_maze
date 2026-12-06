# ADR 0245: Record Rules Shaping (Phase 1 / 2) sessions as full bundles

- **Status:** Accepted
- **Date:** 2026-12-06
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** new `host/tmaze/core/session/session_start.py`;
  `host/tmaze/core/session/session_summary.py` (schema 9 -> 10);
  `host/tmaze/ui/session_controller.py`, `host/tmaze/ui/rules_view.py`,
  `host/tmaze/ui/task_view.py`, `host/tmaze/ui/experiment_control.py`,
  `host/tmaze/ui/tooltip_text.py`; `docs/records-schema.md`; `host/tests/`.
- **Supersedes / Superseded by:** — . Builds on ADR-0244 (the session labels and
  the `rules_task` / `estimated_water` contract this change writes to),
  ADR-0060 (Start requires Phase 3 armed), ADR-0053 (the Task tab's exclusive
  selector), ADR-0054 (the shared reward dispatcher), ADR-0079 (stage),
  ADR-0084 (hand-given water), ADR-0239 (Free Roam locked during a session).
- **Refs:** handover review findings [A-04], [B-01]; work package WP-1G-2.

## Context

Cohort 2 starts with Phase 1 and Phase 2 shaping, which run on the Rules tab,
not Phase 3. Session Start refused to start unless Phase 3 was armed
(ADR-0060), so a shaping session could not be recorded as a session at all.
Cohort 1 did its shaping with the Rules tab, the camera's own Record button
and a loose rule-event file in `track_logs/`. That left:

- no saved session folder (a *bundle*): no manifest, serial capture, notes,
  config snapshot or animal state for those days;
- no row in the session registry, so the reward water the rat earned was typed
  into the Records Manager by hand (the animal protocol RA26A102 needs the
  daily water total);
- nothing for the bundle checker to check.

ADR-0244 already reserved the label (`session_mode: "rules"`) and told the
checker what a Rules bundle must contain. This change makes the rig write one.

## Decision

**The Task tab's Controller selector is the session mode.** Its two entries are
renamed `Phase 3 Cued` and `Rules Shaping`. Session Start records whichever is
selected, and the Session panel shows it read-only ("Mode: ...") next to the
Storage button. There is no second selector to keep in step.

**The selector is locked while a session records.** Changing it disarms the
controller that is switched away from (ADR-0053), so a change mid-session would
stop the task being recorded. A change is now refused with "Stop the session
first", for both kinds of session.

**What Start checks, per mode** (the pure function
`session_start.start_refusal`):

| Mode | Start is refused when |
| --- | --- |
| Phase 3 Cued | Phase 3 is not armed (unchanged, ADR-0060) |
| Rules Shaping | the rig is not in Free Roam, or has not reported its mode yet |

The rules only give reward in Free Roam, and the Free Roam button is disabled
during a session (ADR-0239), so a Rules session started in another mode could
never reward the rat. The Session panel now remembers the last `MODE` line.

**Rules not armed: ask, don't refuse.** If "Arm rules" is not ticked, Start asks
"Rules are not armed - start anyway?". No leaves nothing on disk. Yes starts,
shows "rules not armed" in the status line and records `armed: false` in the
manifest (owner decision: a habituation session with no reward is legitimate).

**What a Rules bundle holds:**

- Labels: `session_mode: "rules"`, `epoch: "task"` in the manifest and
  `config/session_meta.json` (ADR-0244).
- **Stage:** the front part of the active Rules profile's label in
  `rules.json`, up to the first " - ": "Phase 1", "Phase 2a", "Phase 2b"
  (`session_start.rules_stage`). It sits beside "Phase 3" in the registry's
  `stage` column. A label with no " - " is used whole, a profile with no label
  gives its key, a file with no profiles gives `rules`. A typed Stage override
  still wins (ADR-0079).
- **The rule-event file** `task/rules_<session_id>.csv`, listed in the manifest
  as stream `rules_task`. The Rules tab opens it at Start, with its header row,
  so a session in which no rule fires still has the file. At Stop it is closed;
  rule events outside a session go to a loose `track_logs/` file as before.
- **A manifest `provenance.rules` block:** `{profile, label,
  nonstem_reward_prob, armed}` as they were at Start. A profile picked in the
  Rules tab's Phase dropdown is not written to `rules.json` until Save is
  pressed, so the bundle's copy of that file alone does not say which profile
  ran.
- **Reward water in the summary** (schema 10): the Rules tab counts every
  rule-fired pulse that reached the wire between Start and Stop, as
  `(port, pulse width)`. The summary's `estimated_water` block is built from
  that count, each pulse converted on its own port's calibration curve for the
  session's reward liquid. A session with no rule reward writes the block with
  `pulses: 0` rather than leaving it empty, so the checker can confirm 0 = 0.
  The registry's `task_reward_ml` reads it as for Phase 3; hand-given water
  stays in `manual_water` (ADR-0084).
- **Nothing from Phase 3.** The Phase 3 tab is not asked for anything: no cue
  mapping, session cap, reward policy, `phase3.json` override, trial stats,
  water target, pre-start trials or cap alert. A disarmed Phase 3 tab can still
  hold an earlier rat's numbers, and they must not land in this bundle. The
  summary also has no locomotion block: that snapshot is the Phase 3 one.

**Counting and logging are one step.** The pulse is added to the count and its
row written to the session's file under the same [lock](../glossary.md#lock),
and the count starts right after the session's start time is stamped and stops
right after its end time is stamped (before the camera's close wait). This
keeps the count, the file and the serial capture covering the same span.

**Summary schema 9 -> 10.** Every summary gains `session_mode`. A Phase 3
summary is otherwise unchanged. A Rules summary has `scope: "Session Start to
Stop"`, empty Phase 3 fields, and a "Rules shaping" section in the text file.

## Alternatives considered

- **A second mode selector in the Session panel** - two controls that can
  disagree (Rules selected in one, Phase 3 in the other). Rejected by the owner.
- **Refuse Start when the rules are not armed**, like Phase 3 - blocks a
  no-reward habituation session. The owner chose a question instead.
- **Stage from the profile key** (`phase2a`) - stable, but the plan's locked
  contract says the label, and "Phase 2a" reads like "Phase 3". The key is kept
  in the manifest (`rules.profile`).
- **Count rewards from the serial `REWARD` lines** - a rule-fired pulse and a
  hand-given one are the same command and echo identically (ADR-0084), so the
  wire cannot tell them apart. Counting at the source can.
- **Open the rule-event file on the first event**, as the loose file does - a
  session with no reward would have no task file and fail the checker.
- **Put the Start rules in `session_controller.py`** - they are plain decisions
  on plain values, so they sit in a small core with their own tests, and the
  already large Tk file gains only the call.

## Consequences

- Phase 1 / 2 days now produce the same bundle as Phase 3 days, appear in the
  session registry with their reward water, and pass the bundle checker.
- For a Phase 3 session the only changes are: the selector entry reads
  "Phase 3 Cued"; the selector cannot be changed while recording; the Session
  panel shows "Mode: Phase 3 Cued"; the summary is v10 with one more key.
- The Session panel is about 7 pixels wider in Rules mode ("Phase 2b" is one
  character longer than "Phase 3"); the Mode readout itself adds no width or
  height (measured off-rig with `winfo_reqwidth`, not yet looked at on the
  rig's screen).
- **Known edge - a one-pulse mismatch near a click.** The firmware's `REWARD`
  echo arrives a few milliseconds after the pulse is sent. A rule reward sent
  just before the Start click is not counted but its echo can land in the
  capture; one sent just before the Stop click is counted but its echo can
  arrive after the capture closes. The checker then reports
  `rewards:serial_vs_expected` off by one. The summary's water is right in both
  cases (it counts what was sent between Start and Stop).
- **The stage and the `rules` block describe Start.** Switching the profile
  during a session rebuilds the rules but does not write a row to the event
  file or change the bundle's stage. Not changed here.
- **Not in a Rules bundle yet:** behaviour measures (trips, stem compliance),
  a per-rat reward volume / daily-water target, a session cap and the
  "supplement owed" line. Those come with the unified stage profiles (WP-4A).
- The Rules tab's live "non-stem reward prob" control has had no effect since
  ADR-0068 (it looks for the value on the rule, where it no longer lives). The
  manifest therefore reads the probability the engine is actually running, from
  the rule's `status()`. The control itself is left as it was; see FW-0093.
- The label is free text: rewording a profile label in `rules.json` changes the
  stage of later sessions.
- Revisit when WP-4A folds Phases 1-2 into Phase 3 stage profiles (FW-0069):
  this mode then becomes the way to read Cohort 2's early bundles, not the way
  to record new ones.

## Evidence / links

- Tests: `host/tests/test_session_start.py`; `test_session_summary.py`
  (`TestRulesSession`); `test_session_rules_wiring.py` (a real Session panel
  and Rules tab with stub camera / tracker: Start rules, the not-armed
  question, bundle contents, pulse counting, `bundle_audit` clean apart from
  the stub camera's missing video, the registry row's `task_reward_ml`, the
  selector lock).
- Not yet run on the rig. A 10-minute Rules dry run with animal `000` is
  planned for the Gate 1b dry-run.
- Review: `C:\Users\Celine\Documents\tmaze_handover_review\review_master.md`
  findings A-04, B-01.
