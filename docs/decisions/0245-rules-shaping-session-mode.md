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
  cases (it counts what was sent between Start and Stop). *(The Start side is
  understated here; see "Follow-up after review" below.)*
- **The stage and the `rules` block describe Start.** Switching the profile
  during a session rebuilds the rules but does not write a row to the event
  file or change the bundle's stage. Not changed here. *(A row is now written;
  see "Follow-up after review" below.)*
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

## Follow-up after review (2026-12-06)

A review of the two WP-1G-2 commits found gaps that this follow-up closes. The
decision above stands; where the text above and this section differ, this
section is the current behaviour. It also touches
`host/tmaze/core/session/session_notes.py` (one new note tag).

**Correction to "Known edge - a one-pulse mismatch near a click".** The
description of the Stop side is right. The Start side was understated: the
window is not the few milliseconds of the echo's delay but the whole time
between the Start click and the moment counting begins - the checks, any
question Start asks (weight, "rules not armed"), reading files and creating
the session's folders. Its length was not measured and depends on how long a
question stays open. A rule reward sent in that window is not counted, and its
echo can still land in the serial capture, so the checker can report
`rewards:serial_vs_expected` off by one or more. The note described next now
flags this case on the session itself.

**Reward given outside Start..Stop** (review item 1a). The summary's water
counts Start to Stop only, because that is the span the serial capture can
confirm. Armed rules kept rewarding before Start and after Stop, and that water
was recorded nowhere. Owner decision:

- **Stop unticks "Arm rules".** The gate is closed for the thread that fires
  rules at the moment the session's end time is stamped, not at the next
  100 ms screen update (which Stop itself holds up for seconds). The status
  line shows "[rules disarmed]". The operator ticks "Arm rules" again for the
  next rat. What remains: a reward for the one camera frame being processed at
  that instant can still go out.
- **Start writes a note when reward was already given.** The Rules tab counts
  the pulses sent while no session is recording, starting again each time
  "Arm rules" is ticked and each time a session ends. If that count is not
  zero at Start, the session gets an `auto:rules_pre_start` note - for example
  "2 rule rewards (about 140 µL) were given before Start, since the rules were
  armed; not counted in this session's water" - and the status line says so.
  The volume is added to the day's water by hand. No file format changed.
- Not chosen: counting pre-Start pulses in the session's water (the serial
  capture cannot confirm them, so the checker's 1:1 comparison would fail), and
  refusing Start while armed (it would force the rules off while the rat is
  already in the maze).

**The bundle's `rules.json` is what ran** (1b). It was a copy of the file on
disk, which can differ from what the Rules tab loaded (edited since, or a
profile picked in the dropdown and not saved). It is now written from the Rules
tab's own copy, taken each time the rules are built, with `active_profile` set
to the profile in use, and marked `rewritten: true` in the snapshot index - the
same mechanism as the Phase 3 bundle's `phase3.json` (ADR-0223). The file on
disk is not written.

**Changes during a session leave a row** (1c). This replaces "Switching the
profile during a session ... does not write a row" above. A profile switch,
Save and Reload each write one row to the session's rule-event file
(`profile_set`, `rules_saved`, `rules_reloaded`). The stage and the manifest's
`rules` block still describe Start. Outside a session no row is written, so
these actions do not create loose log files.

**Tests added or tightened** (review section 3):

- No assertion depends on the checkout's own `host/rules.json` any more.
- The stub camera now writes a frame-time file and a stand-in video file, so
  "passes the checker" means no findings at all. The checker reads the
  frame-time file but only the video's existence and size, so the stand-in is
  not a playable video.
- The two links `experiment_control.main()` makes between the Task tab and the
  Session panel are now small functions (`session_task_wiring`,
  `session_recording`) tested with a real Task tab and Session panel. `main()`
  itself is still only run on the rig.
- Pulse counting is tested with rewards fired from a second thread while Start
  and Stop run. With the count and the file row deliberately split into two
  steps, the two tests failed in 5 of 8 and 8 of 8 runs; with the real code,
  in none.
- A Phase 3 session with the Rules tab connected: the Rules tab is not bound,
  not disarmed, and nothing of it reaches the bundle.

**Raised by the review and not changed** (owner decision): the reward
calibration is re-read only when Phase 3 is armed, so a Rules-only run uses the
table as it was when the GUI opened; and a failure to open the session's
rule-event file shows in the Rules tab's log line but not in the Session
panel's status line (the bundle checker then reports that the bundle lists no
task file).
