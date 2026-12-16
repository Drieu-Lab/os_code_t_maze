# ADR 0299: Activate the selected task only after recording starts

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** Experiment Control, Session, both task tabs, VisionActuator, Behavior, operator guidance and tests (WP-DC06d)
- **Supersedes / Superseded by:** Supersedes the separate Arm step, pre-recording activity and run rebinding in ADRs 0060, 0245, 0248, 0262–0265, 0279, 0281, 0293–0295. Keeps the Stop and recording contracts of ADRs 0287 and 0296–0298.

## Context

Arm could produce a cue, score a choice or request a reward with no recording.
Starting later could move that task into a new folder, without matching video
or movement. A failed Start could leave the task running. Checking only for
Stop also let a command through when no Session panel owned it. Separately,
movement totals after a mode change depended on when the display refreshed.

## Decision

Session owns activation. Both tabs show an editable preview, never a running
task. Start checks that preview and its inputs again after questions. A change
requires another review and click, not silent acceptance. The selected task
installs the checked plan (including the cued seed) with its worker closed.
It creates its files once, in the reserved folder. Only the confirmed recording
handoff, after required files, manifest and video, opens the worker. Failure
leaves no task permission. No loose shaping log or earlier trial is imported.

Rules Shaping and manual-only Free Recording still require reported Free Roam
at Start. Free never gets task permission. Cued recording can start while
waiting for Free Roam or tracking; the execution checks still apply. Bench
uses the same handoff. Changes of controller cannot activate a task.

Each open period has a distinct permission. Queued work cannot borrow a later
permission. The socket checks the same Session and permission immediately
before writing. Silence, returning cue control to the board and read-only
VERSION discovery remain possible without permission. Stop withdraws permission
before waiting, retaining receipt processing and silence retries. A fresh Start
creates a new run, budget and files, even for the same animal.

Tracking and zone changes notify both tasks immediately. The final check
also reads those prerequisites directly, including while a notification is
pending. If a prime is not sent, it cannot authorize a lick top-up. This
does not undo the record of an earlier successful send.

The shared display and state-log estimator keeps running across animals
(ADR-0041). The pipeline starts its fast view for automatic decisions
(ADR-0042) fresh at each opening. It excludes earlier observations before
estimating position, including frames delivered late. Otherwise a stationary
rat at the well could appear to have just arrived from another rat's last
position while the tracker waits for enough frames to confirm a change.
The first observed zone is a new localization; subsequent changes still
use the configured dwell.

For this boundary the camera stamps each buffer on receipt from the
driver, before conversion and orientation. This is a host time, not a
measurement of exposure. For a DeepLabCut (DLC) head position the host
keeps that time with the outstanding crop and attaches it to the matching
reply. Both a delayed head position and its held copy retain the original
time. Neither can drive a decision or count toward cued movement if it
predates the opening or its origin is unknown. The display, video and
sidecar still retain observations; this adds no wire or file fields.

On the first eligible grab the tracking worker also starts a fresh body
position estimate. It forgets the previous position, velocity and detection
count, then uses the same confirmation threshold as usual. This affects
the displayed estimate too: the tracker can briefly show `ACQUIRING`.
The reference image, model, region of interest and path are retained.
Resetting at the button click would be too early: a frame already in
conversion could rebuild the old estimate before the first eligible grab.

In each new open period, stem departure and loop credit require a hub
observation in that period. A zone held over a gap is not an observation.
Choice-only shaping still accepts an initial choice, but cannot borrow
an earlier animal's stem visit to classify its route. Reopening in an
already credited choice arm cannot pay for that excursion twice.

The cued movement display uses the recording's monotonic gate transitions
and frame capture times. It keeps valid movement on either side, skips closed
intervals and breaks trip continuity on reopening, even between display polls.
Invalid observations inside an open interval still break distance continuity.
These transitions are in memory, not a new recorded clock or pause history.

## Alternatives considered

- **Keep Arm but require the operator to wait.** A camera frame or delayed
  reward can still reach a worker while recording is unavailable.
- **Check only when work is queued or only for Stop.** Neither distinguishes a
  blocked send from work in a later open period. The latest display state alone
  also cannot classify frames captured during a gap.
- **Reset both maze views.** This would also reset unrelated consumers.
  Only the fast view serves the mutually exclusive automatic tasks.
- **Use processing time or the newest frame's time for the point.** The
  gate can reopen during conversion. Even an on-time DLC answer usually
  describes the preceding frame, not the frame carrying it (ADR-0230).

## Consequences

Review **This session**, press **Start session** and check `ACTIVE` and task
readiness before placing the rat. Keep failed attempts for diagnosis. No
firmware, scientific settings, calibration, data format or historical reader
changes. The existing `provenance.rules.armed` key describes the installed
plan, not evidence of a pulse. Historical pre-Start notes remain readable.
Manual delivery and evidence (DC09), pause and interruption accounting
(DC07–08), and ongoing video coverage (DC12–14) remain separate.

## Evidence / links

- [System design](../system-design.md), [operator runbook](../operator-runbook.md),
  [Start confirmation](0297-confirm-recording-at-start.md).
- At `a7ffa9e`, simulated movement before Start issued a choice cue and
  `R21,365`; idle shaping issued `R21,300`. One trip before, during and after
  a mode gap gave two choices with a display refresh and three without.
- Review replays caught a fresh frame completing a previous animal's
  departure or loop, a send after tracking was switched off, and a lick
  top-up after a canceled prime. The tests now exercise each with a
  successful new trip as a control.
- Continuous tracking tests vary the previous position and dwell (1–3
  frames) across Start and reopening. Check a stationary well, a genuine
  return, and a choice in the same arm as the preceding rat.
- Camera tests reopen tracking during conversion, then compare delayed
  and held pre-Start choices with fresh choices through the sender, rule
  events and summary. Selector tests include camera counter wrap.
- With the real body tracker, a rejected choice at x=425 pulled the
  next measured x=454.8 to x=444.9, across the choice boundary. Replay
  the retreat and fresh-choice controls both with and without a prior lock.
- `test_session_day`, `test_session_phase3_wiring`, `test_session_rules_wiring`,
  `test_phase3_presets_wiring`, `test_vision_actuator` and `test_rig_io` cover
  inactive inputs, recorded plans, gate gaps, pending sends and repeat runs.
  Scratch checks only; no hardware or animal validation.
