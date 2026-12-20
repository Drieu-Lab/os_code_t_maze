# T-maze GUI design

**Working draft · 2026-12-19 · Design owner: Ravi (RJ)**

**Give the operator more attention for the animal.** A newcomer should be
able to run an ordinary day and recognize when to ask for help. A scientist
should be able to notice something unexpected, preserve the moment and
investigate it days later.

This is the living design brief for Experiment Control, Records Manager and
their relationship to the Rig Broker and Lick Tuner. It records why we are
considering changes. It does **not** authorize implementation or release.

- [What we know about the work](#what-we-know-about-the-work)
- [Constraints on both designs](#constraints-on-both-designs)
- [Implementation priorities](#implementation-priorities)
- [Rig view: revision 3](#rig-view-revision-3)
- [Interim usability pass](#interim-usability-pass)
- [Full redesign](#full-redesign)
- [Next design review](#next-design-review)
- [Keeping this document current](#keeping-this-document-current)

## What we know about the work

Ravi's account of behavioral sessions, 2026-12-19. Treat this as evidence
from one experienced operator. The incoming operator found the first look
overwhelming; we do not yet know where they will hesitate during a session.
Electrophysiology is expected soon. Its workflow has not yet been observed.

**In the room.** The operator cleans the maze, loads and primes sucrose,
enters weights in Records Manager, selects an animal and procedure, checks
the plan and starts with the animal off the maze. Protocol edits are rare.
Tracking setup repeats familiar steps. Priming currently uses *Solenoid
test*: what looks like a diagnostic control serves a daily physical task.

**In the office.** The operator leaves to avoid distracting the animal.
Remote Desktop occupies one monitor; other work occupies another. The live
animal is the main focus, followed by the trial ribbon and behavioral
readouts. The operator occasionally opens Metrics. A conspicuous completion
banner draws attention back to the rig. Ravi finds the preview smooth enough
but wants a larger image. The schematic is a hardware check, not the main
way to watch behavior.

**Between animals.** The operator returns, removes the animal, stops the
session, checks trends and results, cleans and repeats. Finishing training,
closing the recording and finishing work in the room are separate events.

**Later.** Supplemental water is given and recorded an hour or two later.
Clock alignment, offline pose tracking, refreshing reports, committing records
and transferring recordings can be forgotten. Analysis often starts days
later, when the reason a particular trial stood out may be hard to recall.

### What makes a moment interesting?

Sometimes one conspicuous pause draws attention. Sometimes a pattern emerges
over many trials. The next question determines what the scientist consults:
head position, trajectory, previous choice, outcome history or upcoming cue.
There is no single order of inspection.

- **A lean on the stem:** when does position start to predict a turn relative
  to cue onset? The task's scored choice is not proof of when a decision was made.
- **A pause near a corner:** an apparent distraction initially attributed to
  an air vent was later attributed to nearby sucrose vials. Preserve the
  observation even when the explanation changes.
- **A routine after errors:** grooming or a lap around the perimeter may
  recur before an animal returns to the task. A long interval between trials
  alone does not establish disengagement.

The scientist sometimes watches without a hypothesis. At other times the
next trial on which alternation and cue following predict different choices
is precisely the one worth watching. Both styles of observation matter.

### One task, two training stages

Ravi describes an animal as learning the **cue-guided T-maze task**,
currently in a particular training stage. For Cohort 2, use that language
in preparation, live monitoring and history:

- **Shaping** includes Habituation, Guided shaping and Independent shaping.
  These are procedures. Keep the differences in physical maze setup visible.
- **Cue-guided 2AFC** (two-alternative forced choice) uses pure tones or
  amplitude-modulated noise. These are stimulus conditions of the same task.
- **Free recording** is outside that progression, with no automated task.

Shaping may last only a few days. Keep the same landmarks for animal, plan,
readiness and session controls as training progresses. Do not make the
operator distinguish two meanings of “Phase 3” to select the right activity.
This vocabulary does not rename recorded identifiers, change assignments
or authorize automatic progression.

## Constraints on both designs

The [system design](../system-design.md) governs target behavior, particularly
§§3–10. Use release-matched operating instructions for live work. The
[dev runbook](../operator-runbook.md) describes the workflow, and
[ADR-0327](../decisions/0327-gate-and-operator-handover.md) separates release
approval from independent operator handover.

- The screen presents decisions. Preparation owns the plan; session control
  owns identity, clocks and permission to run; task logic scores; delivery
  checks commands; recording preserves evidence; reporting computes results.
  Opening, hiding or refreshing a panel must not change any of these.
- Distinguish the selected animal from the recorded animal, the profile owner
  from the trainer and records editor, and this run's edits from shared
  defaults. A collapsed editor must not hide an effective change.
- Show whether **starting a recording** and **running the task** are each
  possible. A recording can be active while training waits. Separate
  training, behavioral recording and actual video coverage throughout.
- Keep Stop, applicable pause and recovery actions, refusals, ownership
  checks, welfare exceptions and faults visible or directly reachable.
  Never rely solely on color, hover text or a diagnostics window.
- Preserve the difference between requested, sent, acknowledged and
  estimated delivery. Keep diagnostic tallies apart from session estimates
  and the animal's whole day. Missing evidence is not zero. Never turn an
  estimate into a record of water actually given.
- No presentation preference changes task rules, permissions, reward
  behavior, welfare policy or what is saved. Changes to those need separate
  owner decisions. Original records remain intact.

## Implementation priorities

**Ravi's design review, 2026-12-19.** Start with an independently useful
[usability pass](#interim-usability-pass) in Experiment Control. Then
prioritize Rig view, Task and Setup, in that order. Keep existing Metrics
available during sessions; new plots are not needed for Monday. Design
Records Manager separately. These priorities do not change the live release
or the operator handover checks.

Keep detailed controls in the workspace where they are used: tracking and
calibration in Setup, settings and sources in Task, and the schematic and
hardware checks in Rig diagnostics. An advanced edit must be visible in
the ordinary preview. There is one plan, not one per view.

During the transition, retain the familiar layout as a fallback if it can
use the same session controls, checks and recording paths. Select one layout
at launch, never two applications controlling the rig at once. Verify that
both show the same plan and produce the same records before offering the
fallback. Retire it only after operators can do their work in the new layout.

## Rig view: revision 3

**Design review, 2026-12-19.** Ravi preferred the camera-led layout and
spatial ribbon in the integrated prototype. This is the direction to plan
against, not a tested rig layout. The prototype uses drawings and synthetic
numbers; neither its calculations nor its controls define rig behavior.

Design for **1920 × 1080 at 100% Windows scaling** now. Allow for the
taskbar, window borders and Remote Desktop. At an illustrative 1760 × 940
working size, a wide ribbon below the camera leaves a 750 × 600 preview;
a compact ribbon beside it leaves 950 × 760. Fit the actual image without
cropping or stretching. These measurements illustrate a trade-off, not
fixed sizes. A larger monitor should give the image more room.

### What stays in sight

- Open on Rig view with the empty-maze preview. Keep **Start session** here
  only, in the bottom action bar. Moving from Task to Rig view is navigation,
  not consent to start. Keep the camera and ribbon in place as planned
  trials become observations; never show last session's results as live.
- Keep recorded identity, stage, training time and limits, actual behavioral
  and video recording states, and any required response together. Keep
  *Mark moment*, notes, permitted manual reward, Pause/Resume and Stop
  reachable while inspecting another trial or looking at metrics.
- Show the **full camera field**. The left edge shows interventions; the
  right includes the board, synchronization LEDs and an area an animal
  could reach. Keep the yellow trail at its familiar length, zones off by
  default. Overlays belong to the preview only. Check remote smoothness
  before trading more processing time for a larger preview.
- Keep the schematic in diagnostics. For the current center-port setup,
  flank the well with two small indicators: a brief signal and a readable
  count so a glance after the event is still useful. **Center licks** counts
  sensor activations. **Valve pulses** counts board-reported pulses of the
  center reward valve (R2). Ravi found “R2 reports” unclear; keep the
  hardware code in the explanation. Neither confirms liquid delivery or
  consumption. Identify the count's reset boundary; never use these
  counters for water accounting. A single pulse can produce both `SOL`
  and `REWARD` messages; [count it once](../../firmware/PROTOCOL.md).
- Make camera and tracking details available on demand without hiding
  faults. Try the larger preview for several days before deciding whether
  the optional stem and choice-point close-up is needed.

### Behavioral readouts

Use the same locations for the same questions. Use the rig's existing
definitions, not a calculation made from what is visible on screen.

- **Cued performance:** completed, correct and incorrect counts; overall
  and recent accuracy with window and denominators; accuracy by actual cue
  and mapped side. Separate all completed trials from those eligible for
  accuracy and from normal trials toward the limit.
- **Choice patterns:** left/right choices, cue-aware alternation (switching
  when the cue indicated the previous choice), win-stay and lose-shift.
  Use the observational measure even when corrective interventions are
  off. Do not enable an intervention to get a readout.
- **Both stages:** stem-gated and non-stem excursions, fraction through the
  stem, current and longest same-side run with side. A stem trip is not
  necessarily a scored trial.
- **Shaping:** emphasize earned events, free rewards and top-ups as applicable,
  stem trips and distance. For Guided and Independent, distinguish the
  earned count in the saved benchmark window from the event limit. Earned
  means the command was sent, not that the animal collected the reward.

### Reading the ribbon

Each column is a trial. Show stimulus, target, choice and score together.
Follow the existing Metrics orientation: right above left. A ring marks the
cued side; a dot marks the observed choice. They coincide on a correct
choice. Keep an explicit score, leave unscored choices blank and distinguish
provisional cues. Allow watching without revealing upcoming cues.

Keep the probe on a separate band so correctness and reward omission can
be read independently. Distinguish the draw window, drawn trial, actual
trigger and subsequent probe trials. For example, an error on drawn trial
68 does not trigger a probe. If 69 is the first eligible correct choice,
mark its omission, then distinguish planned from completed follow-ups.

Try **wide (21 trials)** first: the trigger plus ten follow-ups can fit
between five trials on either side. **Compact (11)** favors the camera.
Preserve full-plan scrolling, automatic following, deliberate browsing and
*Jump to current*. Keep the live trial identifiable when browsing elsewhere.
Changing width should preserve the inspected trial and observation marks.
The preferred default remains a question for real use.

## Interim usability pass

**Purpose:** reduce first-use overload within the existing applications.
Build toward the reviewed layout in small changes where practical. These
are candidates for planning, not an approved work order.

1. **Make essential actions reachable.** Reserve space for the session
   controls and faults. Let long settings panels scroll. Check the camera
   controls at the actual available height, including over Remote Desktop.
2. **Make the ordinary path obvious.** Group animal, procedure, effective
   changes and readiness near Start. Keep routine priming accessible.
   Collapse infrequent editors, not their warnings or consequences. In the
   screenshots, shaping rules and scale calibration compete with procedure
   guidance, and a legacy *Start* competes with *Start session*.
3. **Protect the live view.** Give the camera priority, use task-specific
   readouts and keep intervention and recording states easy to find while
   inspecting metrics. Separate manual rewards from bench tests. Check
   that hidden panels still supply any statistics used in saved summaries.
4. **Make marking a moment discoverable.** Experiment Control already
   binds `Ctrl+Shift+N` to stamp an empty note; editing its text preserves
   the timestamp. Consider a visible *Mark moment* action with quiet
   confirmation. Check keyboard focus and remote delivery before relying on
   the shortcut. See [ADR-0074](../decisions/0074-timestamped-note-entries.md).

Keep new automation, playback, a framework migration and changes to session
rules outside this pass. Leave Broker and Lick Tuner in place. Distinguish
pausing a plot from pausing training.

## Full redesign

Reveal detail according to the activity, without a permanent Simple/Full
switch. Hiding settings is not access control.

### Experiment Control

**Setup: remember equipment preferences, not experimental decisions.**
Ravi wants his shortcut to enable tracking, load the chosen appearance model
(`animal_ratmodel_261219.npz` for his current cohort), initialize DLC-Live
head tracking and select head position for the task with center-of-mass
(CoM) fallback. Keep these preferences per experimenter. Another operator
chooses their own model and settings. Show what was requested, what is
loading, what actually loaded and any failure. A failed model load is not
the same as a missing head position in one frame. Never silently substitute
a model or change the planned tracking method. Show the task position
choice before it locks at Start.

- **Decided 2026-12-20** ([ADR-0335](../decisions/0335-tracking-startup-per-experimenter.md),
  proposed): an optional `tracking_startup` block in each experimenter
  profile, hand-edited, applied automatically when the rig opens under that
  profile. Setup → Tracking shows each step's state; the Session panel shows
  the task's position source and marks it locked from Start to Stop. No
  Start confirmation dialog.

- Leave background capture to the operator. Support enabling tracking
  first. Show the camera and tracking mask side by side after capture,
  with *Recapture background* beside them. A capture request is not a
  completed capture; a completed capture is not a quality check.
- Ravi checks the empty-maze mask after each capture. Disinfectant drying
  after cleaning can create bright patches where nothing moved. Make it
  easy to compare locations, wait for drying and capture again. Reuse the
  background between animals during the same run of the application unless
  the operator suspects a change. Do not assume a previous day's image is valid.
- Offer `animal_blockermodel.npz` as an optional model for Guided shaping.
  Loading it does not establish whether the return arms are blocked.
  Keep priming accessible with the maze empty. Distinguish the declared
  liquid and measured calibration from physical checks of contents and flow.
- **Valves & cues** (requested by Ravi 2026-12-19, for Checkpoint D).
  Priming and cleaning are routine operations, not diagnostics. Before
  experiments Ravi primes the sucrose lines with Solenoid test; after the
  day's sessions he flushes them with 70% ethanol (currently three separate
  5000 ms activations); he occasionally checks the speakers with the audio
  cue test. Give Setup a section for **Prime**, **Clean** and **Test cues**
  (tone and AM noise), with a way to the full detailed controls.
  - Reuse the existing valve and cue command paths, validation and
    acknowledgements.
  - Keep maintenance durations apart from the experimental reward width, so
    a cleaning pulse cannot become a rat's manual reward.
  - Offer maintenance actions only outside sessions, including paused ones.
    In-session manual reward and its accounting stay as they are.
  - Never run a flushing sequence automatically, and add no new cleaning
    protocol, without Ravi's agreement.
  - A commanded valve opening is not proof that liquid flowed.
  - The complete Solenoid test and audio cue test remain in Rig
    diagnostics.
  - **Decided by Ravi 2026-12-20** ([ADR-0333](../decisions/0333-setup-line-flush.md)):
    priming and cleaning are one operation (only the vial changes), for the
    center R2 valve only for now: one **Flush line (center R2)** button with
    its own width (default and maximum 5000 ms), one activation per press,
    locked from Start to Stop. Flushes outside sessions are not logged. The
    speaker test stays available during sessions, in Setup and in Rig
    diagnostics. Instead of a long-press confirmation, the Solenoid test
    width returns to 365 ms at every Start.

**Task: choose a procedure for every session.** In the 2026-12-19 review,
Ravi preferred a fresh choice because the operator arrives with a plan.
Start with no selection. Changing animal or stopping a session clears the
choice and one-run edits, even for another run with the same animal. Keep
the choice when switching tabs within the same preparation. Neither the
roster nor the last session selects a procedure. Free recording is an
explicit choice too. Show the plan only after selection; keep *Start
session* on Rig view, disabled until the operator chooses and the existing
Start checks permit it. Opening Rig view never starts a session.

[ADR-0332](../decisions/0332-fresh-procedure-choice.md) (accepted)
replaces the parts of [ADR-0294](../decisions/0294-prepared-cued-session.md)
that treated a blank as the roster's procedure and kept an explicit choice
for a repeat. Keep roster ownership, cue mapping and water targets intact; do not
write a session choice back to the roster.

Ravi, 2026-12-19, in chat: the Task tab does not show the roster's
assignment at all, neither tagged in the list nor as a hint beside it; the
operator works entirely from their own plan. (He first chose a tag in the
list, then changed his mind the same evening.) Choosing a different
procedure needs no warning or confirmation. Would be challenged if
operators repeatedly start the wrong procedure.

Group the choices by training stage and show the effect of the selected
procedure: cue-to-side mapping or shaping contingencies, reward, limits,
probe window and draw where applicable. Keep one-run changes visible beside
usual values, with undo. Separate shared edits. Do not recommend or enforce
a training progression based on yesterday's performance. The operator owns
that decision; existing safety checks and recorded benchmarks still apply.

**Run.** Design for three levels of attention on the same remote monitor:

- From the other screen, notice a training limit, interruption or required
  action. Reserve strong visual changes for events that warrant attention.
- At a glance, locate the animal, recognize the current trial and progress,
  and tell whether training and recording are proceeding as expected.
- During deliberate observation, see the whole animal, including its tail
  and relation to the walls. Explore overlays, trials and trends without
  losing the live context. Allow a clear view without predictions in the way.

For faults, explain what happened, what is still working, what evidence may
be affected and the next safe action. A frozen remote image can still show
a healthy rig. Freshness of the view and health of the recording are
different questions; a frozen display cannot announce its own failure.

**Metrics: compare changes across the current session.** Ravi usually
looks for a few seconds, sometimes longer. Keep live Metrics accessible
with recording status, alerts, Pause/Resume and Stop. Returning to Rig view
should preserve the observation context. The closed-session mockup alone
does not demonstrate this.

For a later redesign, align the following on a common trial axis so a
high-accuracy stretch lasting tens of trials can be compared with changes
in choice patterns, excursions and probe timing:

- Overall and per-cue accuracy, with the averaging window identified.
- Side bias, alternation, win-stay, lose-shift and the cue switch rate.
  Distinguish changes in the cue schedule from changes in the animal's choices.
- Intertrial intervals and non-stem excursions, retaining when they occurred.
- The trial-by-trial display of cued and chosen sides.

Shade probe periods consistently and let one cursor inspect the same trial
across plots. Keep plot controls and previous-session comparisons available
on demand. Do not infer a cause from coincident changes.

**Review.** Keep a readable result after Stop: closure status, what ran,
behavior, interventions, coverage gaps and uncertainty. Put *This session*
beside *Today for this animal*. Let the operator inspect the contributing
records, then prepare a new run or move to daily review. A failed close
must never look like a completed session.

**Rig and diagnostics.** Keep calibration, engineering tests and detailed
device information available without making them prerequisites for ordinary
observation. Preserve access to stop any ongoing test.

### From observation to analysis

The trial ribbon answers three questions: what just happened, what is
happening and what upcoming trial might test a hypothesis? A continuous
timeline would complement it by retaining context between trials.

Explore marking a point immediately and describing it later, or identifying
an interval across several trials. Keep the time of the mark distinct from
the inferred time of the behavior. Link later interpretation to the original
session and evidence. Quantitative analysis belongs in the analysis workflow.

If recent replay is feasible, make past footage unmistakable, keep live
state and controls available, and never let playback compete with recording.
Do not imply footage or clock alignment exists where it is missing.
Before integrating electrophysiology, establish who controls acquisition,
which clocks can be aligned and how partial success would be communicated.

### Records Manager

**Separate review.** The gate rehearsal reported *Animal identity correction*
unreachable even maximized. It and *Save annotation* were near the bottom
in a later screenshot. Check several heights, reserve room for actions and
let long notes scroll. Dummy `000` roster eligibility is a separate issue;
a layout fix does not verify the correction workflow.

**Interim redesign (2026-12-20, agent for RJ).** Implemented on the dev
branch, uncommitted and not deployed ([ADR-0337](../decisions/0337-records-manager-safe-daily-edit-and-one-water-account.md)).
Both actions now stay in view at 1920 × 1032 and 1366 × 700 on synthetic
records. Remote Desktop, keyboard-only use and a newcomer walkthrough are
not yet checked. Evidence and open items are in the
[implementation checklist](records-manager-implementation.md#implementation-record-20-december-2026).

**Today** would show each animal's dated measurements, sessions, known
water sources, existing flags and unresolved items. Keep animal and date
visible during entry. Separate editable measurements from computed values.
Let someone leave and return hours later without reconstructing the day.

**Animal and session history** would connect training, procedure changes,
trends, annotations and applicable rig notes. Reuse the same session review
as Experiment Control. Compare what actually ran, not today's defaults.

**Finishing the day** would distinguish records saved locally, reports
refreshed, checks completed, version history, verified remote copies and
optional processing. Decide which steps can run unattended only after
defining failure handling and recording priority. A shared drive (`Z:`) is
not by itself a version history or proof of backup. No storage policy or
automatic commit, push or transfer has been chosen here.

## Candidate status (2026-12-20)

Experiment Control checkpoints A–E are implemented on the dev branch
`handover/implementation` (agent, for Ravi). This is a candidate, not a
release: nothing is deployed, and the live checkout is unchanged.

| Checkpoint | Commit | Decision |
| --- | --- | --- |
| A: fit at 1080p, Mark moment | `833319a` | [ADR-0329](../decisions/0329-rig-view-space-priority.md) |
| B: camera layout (`--layout camera`) | `1270528`, `200fde1` | [ADR-0330](../decisions/0330-camera-led-rig-view.md) |
| B: one-based trial numbers | `3908b00` | [ADR-0331](../decisions/0331-one-based-trial-numbers-for-people.md) |
| C: fresh procedure choice | `10ff0fd` | [ADR-0332](../decisions/0332-fresh-procedure-choice.md) |
| D: Valves & cues line flush | `9d7f41b` | [ADR-0333](../decisions/0333-setup-line-flush.md) |
| D: background check beside the camera | `a8fddef` | [ADR-0334](../decisions/0334-background-check-beside-the-camera.md) (proposed) |
| D: tracking startup per experimenter | `f78fe19` | [ADR-0335](../decisions/0335-tracking-startup-per-experimenter.md) (proposed) |
| Integration fixes | `5c1f779` | [ADR-0336](../decisions/0336-classic-totals-start-to-stop.md) |
| E: Metrics on one trial axis, session strip | this change | [ADR-0338](../decisions/0338-metrics-shared-trial-axis-and-session-strip.md) |

**Integration review (2026-12-20).** An independent review of the whole
package found nothing blocking. Its fixes: the camera layout keeps the last
procedure's readouts after Stop; the classic reward and lick totals count
from Start to Stop (owner's choice, ADR-0336); a camera layout that cannot
load says so in a dialog; a test now builds the camera layout's wiring; and
wording that still named the old Controller selector, or a location that
only fits the classic layout, was corrected.

**Verified (dev, no hardware).** The full host suite passes on the final
commit, including the session day run in both layouts. Each checkpoint had
an independent review, and its fixes are in the commit.
An isolated harness (stub broker client, a looped bench recording, no
camera or serial port) shows every workspace in both layouts at 1920 × 1032
and 1366 × 768, with the tracking startup applied and a fake DLC-Live
helper.

**Not yet verified.** Nothing has run on the rig camera, over Remote
Desktop, or with live programs closed and dummy `000`. Ravi's profile can't
be used in dev (its folders lie outside the scratch folder), so the tracking
startup has only run against fakes. Known limits: on a 768-pixel-high
window the classic layout's camera preview is small and the bottom of the
Setup → Tracking controls column is cut off; at 1280 px wide the camera
Output/Browse row is cut.

**For Ravi to check before any gate.** ADR-0334's layout choices and
ADR-0335 on the rig, both still proposed: the box wording, the Session
panel's **Task position** line, his model loading and the DLC-Live start.
Then the usual candidate acceptance
([system design](../system-design.md#candidate-acceptance)).

**Checkpoint E (Metrics).** The traces sit above the choice raster on one
trial axis: one Width, scroll, Latest, window and Probe switch, and the
same horizontal margins, so a trial lines up in both. A click inspects one
trial in every plot, with a facts-only line of what was recorded at it;
without a cursor that line names the rolling windows. **Hide plot options**
folds away the Show grid and Reference row. A session strip on top shows the
state by the camera header's rules and offers Mark moment, Pause/Resume,
Stop session (never Start) and Back to Rig view, with the Session panel's
status line below. The owner chose the full strip, the stacked plots and
options that start shown. Checked in the harness at 1920 × 1032 and
1366 × 768 in both layouts; at 768 px the six trace subplots need the
options hidden to be readable.

## Next design review

Ravi's screenshots showed a stopped cued session with clipped camera
controls and a new preview alongside final results. Check the active view
separately with dummy `000` under the [dev isolation rules](../../AGENTS.md).
Compare both ribbon widths locally and remotely. Check the smallest usable
window with a long fault message, and verify that a limit still attracts
attention when the schematic is hidden. Ask the incoming operator to narrate
what they think is happening before explaining the controls.

Use concrete scenarios to judge proposals:

- After a profile switch or a missing model, can the operator tell which
  tracking method will run? Can they spot a drying patch and recapture?
- Can a newcomer identify the animal, effective procedure, one-run edits
  and outstanding physical checks without opening an editor?
- After Stop, does repeating the same animal require a fresh procedure,
  with no one-run edits left over? Does switching tabs preserve a draft?
- Can an observer distinguish lost video, a missing position, a training
  limit and a failed save, and find the appropriate action from Metrics?
- Can Ravi mark a pause without missing the next trial, then find the
  relevant context days later, including when video is missing?
- After two sessions and a later supplement, can the records editor explain
  the day's total and recognize when no reliable estimate is available?

These are usability questions, not substitutes for release or welfare checks.

## Keeping this document current

After each substantive review, update the relevant section in place. Record
the date, whose observation or test informed the change, the choice and why,
and what would confirm or challenge it. Keep proposals distinct from owner
decisions and verified results. Retire resolved questions from the next review.

Link approved non-obvious choices to the [decision log](../decisions/README.md)
and concrete deferred implementation to [future work](../future-work.md).
Keep operating steps in the runbook, not here. An implementation brief should
name the agreed slice, what must stay unchanged and how to verify it.
