# T-maze system design

> **Approved behavioral target · 2026-12-14, pilot amendments 2026-12-15 and 2026-12-18.**
> Approval is not deployment. For live sessions use the procedure verified
> for the running release; ask the session lead if it is missing or conflicts
> with the software. The [dev runbook](operator-runbook.md) is not a live
> checklist. [Section 11](#11-handover-priorities) defines acceptance,
> not a claim that the checks have passed.

## 1. Purpose and design principles

**The operator previews what the animal will experience. Start uses that
plan. The recording preserves both the plan and what actually happened.**

- Make a standard session easy. Show exceptions and explain blocked actions.
- Never let a previous animal, screen refresh or recording fault silently
  change the experiment. Never present a default as evidence of what ran.
- Give each decision one owner. Share rules across tasks unless the science
  differs. A lab member should be able to explain the whole day without
  knowing which work packages built it.

Revise this account as a whole. Keep implementation reasoning in the
[decision log](decisions/README.md) and daily instructions in the runbook.

## 2. Core concepts and terminology

- An **experiment** may compare several **task protocols** (procedures).
  A cohort groups animals; it does not select their protocol.
- A **training day** groups one animal's experimental sessions and water
  given outside the task. A new session does not reset the day's totals.
- A **session** runs from successful Start to Stop for one animal and one
  fixed plan. It has one **task run**, even across pauses, or none for Free
  Recording. A [saved bundle](glossary.md#session-bundle) has one ID and folder.
- **Video** covers zero or more parts of a session. Five trials before video,
  40 filmed and three afterwards are **48 trials in one session**, not 40.

## 3. Session lifecycle

The normal routine is **Start before putting the rat on the maze, Stop after
taking it out**. Automatic task activity happens only within a session.
The same boundaries apply to Rules Shaping and Phase 3 Cued.

### Prepare and preview

Select animal, task and phase. **No Arm step.** **Choose the procedure
afresh for every session** ([ADR-0332](decisions/0332-fresh-procedure-choice.md)):
nothing is preselected, Free recording is an explicit choice, and a change
of animal or Stop clears the choice. The Task tab neither selects nor shows
the roster's assignment; the operator works from their own plan. Show the protocol, effective
reward, limits and session edits. For Phase 3 show the cue mapping, the trial
ribbon in Rig view, scrollable **Planned trials** in Task, [probe](glossary.md#probe-block)
windows and drawn starts. Classic Task also shows a ribbon; Camera Task uses
that space for the list ([ADR-0349](decisions/0349-camera-task-overview.md)).
Mark adaptive trials provisional. Preview never
plays cues, scores choices or dispenses automatic rewards.

Draw the seed (the number used to reproduce the schedule) once per upcoming
session. **New** deliberately redraws it. Update the plan when relevant
inputs change; a refresh or reward edit must not redraw the schedule.

### Start

Check the selected animal and plan again, even before the next screen
refresh. If invalid, explain and block Start. If changed, show the revised
preview before proceeding. Freeze exactly that plan. Begin the session
history and requested video before enabling automatic activity. A failed
start must not leave a task running or appear as a successful session.

### When the training clock starts

**The training clock starts at Start** (owner, 2026-12-15, ADR-0300).
Placement time counts toward the limit. There is no detection-based
start and no setting to choose one. **Training time measures
opportunity, not engagement.** Subtract only pauses. Keep checking the
limit while the rat is idle, climbing or out of sight, even if no new
camera frame arrives. With a five-minute pause, a 45-minute limit falls
50 minutes after Start. A separate start at first reliable detection can
be added later; it would need its own design change.

### Pause and Resume

**Pause stops the task immediately, not observation.** Silence cues and
suspend scoring. Cancel unsent automatic rewards and remaining top-ups;
never replay them. Preserve commands already sent. Tracking, logging and
enabled video continue during an ordinary pause. Manual rewards remain
available while they can be recorded. Stop is always available.

Resume only when faults have cleared and no limit has been reached. Keep
the same plan, sequence, probe progress, limits and totals. Movement during
Pause cannot score or earn a reward on Resume. In Phase 3 wait for a fresh
departure from the hub up the stem:

- **Before a scored choice:** retry the same planned trial as a new attempt.
- **After a scored choice:** keep the result and continue with the next trial,
  even if the return was interrupted.

### Reaching a planned limit

**A limit ends training, not the recording.** At the first enabled count
or time limit, let only the current interaction finish (see
[task rules](#6-task-controllers-and-experimental-logic)). Pause, Stop
or a fault requiring interruption takes priority.
**After a limit, never retry an interrupted final trial.** Recovery cannot
reopen training. Show which limit fired, when training ended and the time
spent observing afterwards until Stop.

### Stop and prepare for the next animal

Stop ends automatic activity immediately. Mark only an attempt still in
progress as [interrupted by Stop](#interrupted-trial-attempts). Save events
already captured and close files before reporting success. Leave results
visible, not the task running. Later movement cannot change the bundle.

**No Restart within a session.** A fresh run, even for the same rat, needs
Stop and a new Start with its own preview, sequence and limits.

## 4. Session recording and storage

1. **Experimental / Bench test:** independent of task. Keep saved tests
   separate and out of animal records, even when using a rat's settings.
2. **Save session bundle:** on and locked for experiments. Optional for
   tests. An unsaved test shows live statistics; Stop discards the temporary
   session files (ADR-0316). Save a bench bundle to keep diagnostics. Show
   **BENCH TEST — NOT SAVING SESSION** throughout.
3. **Record video:** on by default for experiments; requires a saved bundle.
   Deliberately stopping or restarting video changes only coverage, never
   tracking, task progress, clock, water totals or session ID.

Lock session type and bundle saving at Start. Label saved
bench runs clearly, retain confirmation for a rostered ID and reset to
experimental defaults after each test. Select Bench explicitly for another test.

**Experimenter profiles (ADR-0319).** Each person launches from a shortcut that
names their experimenter profile: their write, scan and archive folders, and
their own session registry. A profile that can't be used stops the launch; it
never falls back to shared folders. Session control owns the ownership check:
under a profile, Start refuses a rat whose roster `experimenter` is blank or
someone else, so no session is counted outside its owner's records and day
water. `000` and Bench runs are exempt. Without a profile the shared folders
apply, the windows say so, and an assigned rat needs confirmation.

## 5. Experimental configuration and settings ownership

**One preview, no Files / Tab switch.** Use a few standard procedures,
with room for explicit pilot changes. For both training tasks:

- **Protocol:** task rules, cues, schedule, limits, reward liquid, volume
  and port. A lasting difference in reward size belongs here.
- **Animal roster:** identity, applicable protocol assignment, individual
  cue mapping and daily water target. Counterbalancing does not need a
  separate copy of the protocol for each animal.
- **Rig setup:** what the operator reports loading at each port and the
  measured calibrations. The software cannot inspect reservoir contents.
  Reject uncalibrated experimental tones, including session edits and
  animals without a preset. Check the actual selected stimulus.

### Cohort 2 pilot procedures

Select a procedure by its stable key, never by its display label, animal
number, cohort or day. The following are adjustable starting values, not
automatic transitions. Keep existing assignments and Cohort 1 settings.
All five start with 70 µL of 10% sucrose at the center port.

- **Habituation (shaping phase 1):** two training days as guidance,
  20 training minutes per session, no event cap. Optional chocolate
  sprinkles. One free reward on first eligible well arrival by default
  ([ADR-0272](decisions/0272-one-off-first-reward-in-shaping.md)).
- **Guided shaping (phase 2)** and **Independent shaping (shaping phase 3):**
  45 training minutes or 150 events, whichever comes first. Return arms
  may be blocked in Guided; leave them open in Independent. No sprinkles.
  Free reward off by default.
- **Lick top-ups** after the free reward and after an earned reward have
  separate limits. Habituation allows one of each by default: at most one
  additional delivery on an eligible lick per rewarded visit. Guided and
  Independent default to zero for both. See [ADR-0326](decisions/0326-cohort-2-pilot-defaults.md).
- **Auditory two-choice** (recording mode `phase3`, not Independent shaping):
  4 vs 8 kHz tones or 2 vs 32 Hz amplitude-modulated noise, the same rates
  as Cohort 1. Show the animal's side mapping, limits and
  probe window. See [ADR-0290](decisions/0290-pilot-procedures.md).

### Preparing one session

The ordinary session needs no edits. **Edit this session** changes only
selected values. Show usual and proposed values side by side, recalculate
consequences, and allow undo or reset. Save the differences and sources
with the session, never as defaults. Clear edits on Stop or a change of
animal, task or procedure, before Start can accept a new plan. Stop and a
change of animal also clear the procedure choice itself, even for a repeat
with the same animal ([ADR-0332](decisions/0332-fresh-procedure-choice.md)).

For example, changing 60 minutes to 45 and disabling a probe removes the
probe from the preview without changing cue mapping, reward or daily
target. The next session starts with 60 minutes and the probe again.

### Lasting changes

Edit the named procedure separately, never by copying
a rat's preview. Show differences and affected animals before applying
a change to everyone's next session. To run both versions, keep the
original and assign a named variant only to the relevant animals. Show
session deviations in history so repeated pilot changes remain visible.

## 6. Task controllers and experimental logic

The session controls **when** training can run. Each task determines what
the animal did, what earns a reward and what counts toward the limit.

On a valid outbound trip via the central stem, decide at the **first valid
frame entering a choice zone**, once per trip. Do not wait for a midpoint
or return to the well. In pilot shaping either side earns, without fading
or same-side withholding. In the auditory pilots present the cue in the
central stem; only a correct reinforced choice requests the center reward
and valve click. An error or probe omission requests neither.

Each auditory pilot session starts with one optional probe enabled; allow
off before Start. Draw one trial number in the initiation window (initially
40–100). Omit reward on the first eligible correct choice at or after the
draw, even if later than the window, then on ten further cued trials.
Do not extend training past a limit, Pause or Stop to finish a block.
Resume cannot grant a second block; a new session, even that day, starts
from the procedure again. The initial limits are 120 normal scored trials
or 60 training minutes.

- **Phase 3 Cued:** count scored non-probe trials, correct or incorrect.
  Exclude the entire probe block, including its trigger, from that count.
  If time expires mid-trial, allow that trial to finish, not the block.
  See [ADR-0190](decisions/0190-phase3-session-cap.md) and
  [ADR-0205](decisions/0205-cap-counts-normal-trials-only.md).
- **Rules Shaping:** count one **reward event** for the initial free reward
  and one for each earned reward whose command was sent, on the center
  port's R2 valve ([ADR-0309](decisions/0309-limits-and-session-water-from-the-delivery-ledger.md)).
  Neither top-ups nor manual rewards advance the limit. Allow eligible top-ups for the final event, but no new event.
  This changes how [ADR-0273](decisions/0273-shaping-session-limit.md)
  counts top-ups of the initial free reward.
- **Free Recording:** no automatic task, scoring or training limit.
  Require the board's Free Roam mode; all rewards must be manual
  ([ADR-0284](decisions/0284-free-recording-session-mode.md)).

## 7. Reward delivery and water accounting

For Guided and Independent, compare **each session** against its own
benchmark (initially at least 105 earned events in 45 training minutes).
Count once per qualifying excursion whose reward command was sent,
regardless of echo or licking ([ADR-0308](decisions/0308-reward-events-and-volume-from-the-delivery-ledger.md)).
Exclude free, top-up and manual deliveries. Report delivery problems
separately; missing evidence is unknown. Do not pool repeats, count them
as extra days, rescale the goal with the cap, stop at the goal or require
a streak. The rig reports the earned count in the benchmark window, the
time observed and the saved benchmark, with no verdict; the operator makes
the comparison and decides whether to advance
([ADR-0310](decisions/0310-earned-rewards-in-the-benchmark-window.md)).
Reports list each session's result under its recorded phase. They never count
"days in a phase": what counts as a training day is the operator's decision
([ADR-0313](decisions/0313-daily-water-on-screen-and-per-session-results.md)).

### What counts as a reward?

- **Event:** one task-granted opportunity whose command was sent, including
  its lick-triggered top-ups. A failed or uncertain send is not an event.
- **Delivery:** one valve activation. Link automatic deliveries to their event;
  record manual deliveries separately.
- **Volume:** sum the estimated volumes of the deliveries, each once.

An initial free or earned reward with two top-ups is **one event, three
deliveries**. At 70 µL each, that is 210 µL. Another 70 µL manually brings
the total to 280 µL and four deliveries, still one shaping event.

### Delivering the planned reward

Specify µL, not valve duration, outside calibration and bench work. For
experimental rewards, block Start on a liquid mismatch or missing measured
calibration for the port and liquid. Freeze and save the calibration used
to convert volume to valve time. Distinguish a request, a command sent,
device acknowledgment and estimated delivery. A failed send adds no volume;
a sent command alone proves neither valve opening nor consumption.

### Estimating supplemental water

**The daily target is for accounting only.** Never use it to size a reward,
set a limit or end training. A session edit cannot hide it. For **10%
sucrose** only, credit 1 mL of estimated solution dispensed as 1 mL toward
the target. This is an accounting convention, not measured consumption.

At Stop, distinguish two figures:

- **This session:** automatic, manual and combined estimates. Include
  manual deliveries during Pause. Trial edits cannot erase deliveries.
- **Today for this animal:** count each experimental session ID once,
  including the one just closed, across tasks, application restarts and
  archives. Add bottle water and supplements already given once per daily
  record. Records Manager uses the same calculation. Later entries update
  this view, not closed bundles.

Show the **estimated remaining supplement** as target minus daily total,
never below zero. Against 8 mL, two sessions of 4.2 and 2.1 mL plus 0.5 mL
already supplemented leave 1.2 mL. Record what was given, not the estimate.
With no target or incomplete evidence, show known amounts and explain why
the estimate is unavailable. An unreadable session is not zero; minutes
are not millilitres. If a sent command's delivery remains uncertain, show
it separately, not as a confirmed delivery or a failed send.

## 8. Data integrity and reproducibility

**Every experimental bundle is a self-contained, permanent record of the
session as conducted.** A scientist should be able to interpret a copy
without the rig PC, current settings, roster, registry or original software.

### What the original recording must tell us

1. **Plan:** session ID, date, operator, animal, task, protocol and, for
   Phase 3, the initial schedule, seed, probe draws and later adaptations.
2. **Actual conditions:** settings and sources, session edits, animal state,
   rig setup, calibration, recording format, host and firmware versions.
   Even Free Recording saves `session_settings_used.json` with a header and
   an empty task settings list. Empty is different from missing.
3. **History:** start, limit and end times, elapsed and training times, tracking, device events, attempts, cues,
   choices, rewards and individual deliveries. Preserve original timestamps
   so video segments can be aligned with events.
4. **Interventions:** notes, trial edits, manual rewards and timed pauses
   with causes. Stop closes any open pause.
5. **Coverage:** end reason, files saved and known gaps by interval and
   affected attempt. Distinguish video deliberately off from video lost.

Preserve the procedure key, effective settings, differences and applicable
day guidance or benchmark at Start. Never regrade from today's settings.
Keep intended setup separate from notes on actual sprinkles, blockage and
changes. Report probes as off, not triggered, partial or complete from the
recorded trial history, not the configured window alone.

### Interrupted trial attempts

**An interruption describes how an attempt ended, not whether the choice
was correct.** Record the time, stage and cause (operator, fault or session
termination). Keep three observations independent:

- **Choice:** retain cue exposure and any score. Unscored is not incorrect
  and does not enter accuracy.
- **Return:** Stop after a correct choice can leave a correct score and an
  interrupted return. Never use Stop time as an observed return to the hub.
- **Collection:** keep commands, acknowledgments, well arrival, licks and
  top-ups. Interrupted collection does not undo a completed return.
  A missing lick record does not prove the rat did not drink.

### Reading an incomplete record

An interrupted trial can be fully documented. Conversely, a folder left
by a crash does not prove saving finished. Report gaps by affected record;
preserve usable behavior even when video is missing. If required settings
are missing or unreadable, flag unsupported values as unknown. Use older
records only when the original format established what ran; never substitute
defaults. The summary, [registry](glossary.md#session-registry) and bundle
checker must agree with the history or report the discrepancy.

### After the recording closes

Link later annotations, corrections and reconstructions by session ID.
Preserve the original, who changed what, when and on what evidence.

Flag disputed animal IDs in both animals' daily reports
until resolved. Apply a confirmed correction once to subsequent reports,
never to the original. Save later clock alignment as separate
[derived data](glossary.md#derived-data-pipeline-manifest-stale). Until
readers support that move, retain only the logged timing-index edits
allowed by [ADR-0189](decisions/0189-post-stop-manifest-edit-contract.md);
they never authorize post-Stop changes to trials or rewards.

## 9. Operator interaction and error handling

Show session state, actual video status, what failed, what is still being
saved and the next safe action. Log interruption and recovery when possible.
Stop stays available. Recovery never restarts training automatically.

- **Behavioral recording lost:** takes priority over other faults. Halt
  task activity and block even manual rewards. Preserve recoverable data,
  mark the session incomplete and never continue unrecorded.
- **Camera or required tracker stops working:** pause training immediately.
  Preserve available observations. Require recovery and explicit Resume.
- **Tracker working but rat not located:** show and record the gap. Its
  duration alone never triggers Pause. Do not infer choice, reward or
  disengagement. Use fresh observations on return without requiring Resume.
  Flag attempts whose outcome cannot be established.

### Protecting trial video

Respect deliberate video-off. Automatically pause training on unexpected
loss of requested video.

- Check storage before Start, including room to close behavioral files.
  If space cannot support the requested recording, block Start and explain.
  Warn early as space falls.
- At critically low space, pause between trials if safe and close the segment.
  If waiting risks loss or video fails, pause immediately. Keep recording
  behavior if possible. Flag missing or uncertain footage even after a retry.
- Verify space and confirm a new segment is being saved before offering
  Resume, subject to the training limit. The operator may instead confirm
  continuing without video; record that choice. If a restart is needed, Stop
  and begin a new session. Free Recording has no task to pause: warn and
  record the gap.

## 10. Software architecture and responsibilities

**One owner for each decision.** These are responsibilities, not a request
for a new program or file per item. Build on the existing
[shared task interface](decisions/0265-one-task-interface-for-the-session-panel.md)
and [contribution guide](../CONTRIBUTING.md).

- **Preparation** supplies one plan to preview, execution and recording.
- **Session control** owns identity, clocks and permission to run.
- **Task logic** interprets observations and requests cues or rewards.
- **Reward delivery** checks permission at send time and uses the fixed
  calibration for both task and manual requests.
- **Recording** preserves observations and commands actually sent. Video
  reports coverage and faults; it cannot start or end training on its own.
- **Reporting** computes session results and daily totals from the records.
  The screen displays them and requests actions. No rule depends on a redraw.

## 11. Handover priorities

Deliver the daily workflow together
at Gate 4-I (the switch to live code). The combined card in the master
handover plan still governs the switch. Reconcile its checklist and final
commit with the approved scope **before** using it. The checks below are
pending, not claims of readiness.

### Required before Gate 4-I

First reproduce each known failure in an automated test across the relevant
parts of the system. Keep the failing example, fix one behavior at a time,
and rerun the whole workflow after each change.

1. **One plan per animal.** In both tasks, change one setting, switch
   animals before a screen refresh, then switch phase. Check that edits
   clear and preview, commands and saved settings agree. Change liquid or
   calibration after preview: require a new preview or block Start.
2. **One run per session.** Test failed Start, Pause and Stop before and
   after choice, during reward and after the limit. Replay movement after
   Stop: no commands or file changes. Check the limit with placement
   footage, including hands, tracking gaps and confirmed tracker failure.
3. **One history.** Compare scores, reward events, top-ups and volumes
   across logs, summary, checker and registry. Exercise failed sends,
   uncertain deliveries, legacy Restart files and missing modern settings.
   Run shaping then Phase 3, restart the app, copy a session to an archive
   and verify each session and daily entry still counts once.
4. **Recording and recovery.** Exercise no video, segmented video, low
   space and failed writes. Verify no silent loss, false success or duplicate
   trials. A saved bench run stays out of animal reports; an unsaved one
   creates no bundle. Free Recording has an empty task settings list.
5. **Migration and rollback.** On scratch records, load old rosters, save
   and reopen. The current writer upgrades directly to v7: test v5 and v6
   input separately, not as an intermediate GUI save. Compare each animal's cue,
   reward, probe and limits before and after. Approve intentional changes,
   preserve legacy values for rollback and verify the old reader. No live
   records upgrade before the approved code switch.

### Candidate acceptance

- Reconcile the [runbook](operator-runbook.md), [configuration](config-reference.md),
  [records reference](records-schema.md) and gate card. Replace obsolete
  Arm, Restart and Files / Tab exercises with their workflow equivalents.
  Retain the existing setup, refusal, performance, backup and rollback checks.
- Run the full suite and isolated `000` dry runs with live programs closed.
  Check saved bundles with `bundle_audit`. Verify the experimental path in
  the registry and workbook **before** excluding test IDs; bench runs must
  never appear. Keep scratch IDs out of live cleanup. If the candidate
  changes, repeat the gate checks.
- The owner checks the candidate, including recovery and manual reconciliation
  of the day across recording folders, before deciding whether to switch.
  Acceptance of the independent review is not permission to deploy.

### Before handover

Complete the approved gate procedure, including `pre-gate-4-i`, live `000`
checks and watched first sessions. **After Gate 4-I**, the incoming
experimenter independently follows the runbook without coaching: bench to
experiment, animal and phase changes, a second session, mistakes, interruption,
recovery and records review. Record results separately, fix failures and
repeat the affected checks before handover. This rehearsal does not block
the owner's first watched Cohort 1 session
([ADR-0327](decisions/0327-gate-and-operator-handover.md)).
Confirm Bench Gate 0 machine health,
records access, archive retrieval and operator sign-off. A failed essential
check blocks handover; do not silently drop it to meet a date.

### What can wait

Aim to finish protocol editing, correction reporting and separate clock
alignment before handover too. Dedicated editing screens can wait if the
documented procedure is tested. Moving alignment can wait if the existing
audited exception is verified. Never defer safe daily operation, visible
uncertainty or preservation of original evidence. Keep the planned GUI
file split separate. Automatic progression, neural recording, sleep and
additional outcomes are outside this consolidation.
