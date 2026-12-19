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
banner draws attention back to the rig. We still need to establish the
schematic's role and how well the remote feed shows subtle movements.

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

## Interim usability pass

**Purpose:** reduce first-use overload within the existing applications.
These are candidates for screenshot review, not an approved work order.
Keep this pass useful even if the eventual layout is different.

1. **Make essential actions reachable.** The gate rehearsal reported that
   *Animal identity correction* was unreachable even maximized. Reserve
   room for actions in Sessions; let long notes scroll. Check *Save
   annotation* too. Dummy `000` roster eligibility is a separate rehearsal
   issue; a layout fix does not verify the correction workflow.
2. **Make the ordinary path obvious.** Group animal, procedure, effective
   changes and readiness near Start. Keep routine priming accessible.
   Collapse infrequent editors, not their warnings or consequences.
3. **Protect the live view.** Give the camera priority, use task-specific
   readouts and keep intervention and recording states easy to find while
   inspecting metrics. Separate manual rewards from bench tests. Check
   that hidden panels still supply any statistics used in saved summaries.
4. **Make marking a moment discoverable.** Experiment Control already
   binds `Ctrl+Shift+N` to stamp an empty note; editing its text preserves
   the timestamp. Consider a visible *Mark moment* action with quiet
   confirmation. Check keyboard focus and remote delivery before relying on
   the shortcut. See [ADR-0074](../decisions/0074-timestamped-note-entries.md).
5. **Simplify Records Manager and companion windows.** Group routine daily
   work apart from imports, storage and offline jobs. Find out which Broker
   and Lick Tuner signals matter before minimizing or relocating anything.
   Distinguish pausing a plot from pausing training.

Keep new automation, playback, a framework migration and a second interface
mode outside this pass. A near-term onboarding need is not release approval.

## Full redesign

**Working direction:** reveal detail according to the activity. Test whether
one shared interface with optional explanations serves newcomers and experts
before committing to Simple/Full modes. Hiding settings is not access control.
The workspace names below describe jobs, not a settled set of tabs.

### Experiment Control

**Prepare.** Bring the physical setup, today's animal context and effective
plan together. Show what the software verified, what the operator declared
and what still needs a physical check. A matching calibration cannot verify
reservoir contents. Explore which repeated tracking steps can be assisted
without silently choosing a stale background or the wrong model.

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

## Next design review

Start with full-window views of the startup desktop, an active dummy cued
session and the Task preview. Use the [dev isolation rules](../../AGENTS.md).
Review at the reported 2560 × 1440, 100% scaling, then check smaller windows
and the remote view. Distinguish observed clipping from suspected crowding.

Ask Ravi which questions the schematic and each habitual readout answer,
what prompts a switch to Metrics, and what is rarely used. Check whether
remote video preserves the movements of interest. Ask the incoming operator
to narrate what they think is happening before explaining the controls.

Use concrete scenarios to judge proposals:

- Can a newcomer identify the animal, effective procedure, one-run edits
  and outstanding physical checks without opening an editor?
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
