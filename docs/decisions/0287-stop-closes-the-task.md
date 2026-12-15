# ADR 0287: End automatic activity at Stop and keep the result read-only

- **Status:** Accepted
- **Date:** 2026-12-14
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** Session, Phase 3, Rules, behavior and trial controls, rig input, reward dispatcher
- **Supersedes / Superseded by:** Supersedes the stay-armed part of [0060](0060-session-button-owns-phase3-session.md) and the manual untick after Stop in [0285](0285-start-after-stop-needs-a-fresh-arm.md).

## Context

Phase 3 kept running to keep its results visible. In a simulated session a
correct trip after Stop sent a cue and reward and changed the trial file,
while the summary still said zero. An outstanding firmware reply could also
rewrite a closed manifest. Rules already unticked Arm, but a frame that had
passed the earlier check could still ask for a reward. This is FW-0113 and
design consolidation case R2.

## Decision

- Session withdraws the selected task's permission first, before waiting for
  video. A pending frame or edit cannot start new work. Both tasks check
  again at reward dispatch, including after waiting for the shared rate
  check. The broker client checks again after waiting its turn to send,
  including for cues. Silence and restoring the normal cue source stay
  allowed. A send already underway finishes and is counted if successful.
  Only a refusal before writing is a cancellation. A failed reward send
  still gets a failure note and no water, even if Stop arrived during it.
- Limit the wait for a turn and the send itself to one second each.
  These short commands go to a local broker; a longer stall indicates a
  fault and must not leave the Stop button waiting indefinitely. A failed
  write drops the connection so the next command cannot extend a partial
  line. A quiet read is normal and simply waits again.
- Queue connection messages for the interface to collect every 100 ms.
  This small display delay keeps a failed send from waiting on the screen
  while the screen waits for that send to finish. Serial timestamps and
  task commands do not go through this display queue.
- The Stop time is the cutoff for complete serial lines, by the host's
  [monotonic clock](../glossary.md). Deliver those lines once. Preserve
  already received echoes and lick evidence, not new lick top-ups. The
  trial and serial files use the same lick receipt time, not the time the
  screen caught up. Keep this final batch separate so a full frame queue
  cannot drop it. Later
  MODE lines still update the board state for the next Start, even during
  a Stop retry. They do not belong in the closing recording.
- The behavior panel has its own movement queue. Finish it through Stop,
  reset its Phase 3 trip history on a new arm and exclude older frames,
  even if there was no screen refresh between animals. Use the validity
  of the captured observations before marking a gap. A tracking loss,
  mode change or untick can close the gate before a screen refresh.
  Keep movement up to that closure. A temporary closure and reopening
  between refreshes can still include movement during the gap; recheck
  this when Arm is removed (WP-DC06, DC02-MOVEMENT).
- Put a marker behind accepted work. The [worker thread](../glossary.md)
  acknowledges it only after finishing the item in its hands. The interface
  thread can then finish the last batch and close the task safely. Allow
  five seconds each to enqueue and acknowledge the marker: ample for a
  normally near-empty queue, bounded like the camera close wait. On a stall,
  keep permission closed, try to silence the cue, withhold the summary and
  require another Stop with the original cutoff. Freeze the shaping clock
  there and check its limit once more when all successful sends are counted.
  A Phase 3 frame already in progress uses no time beyond that same cutoff
  when checking the limit. Time spent waiting or retrying is not training.
- If disarming or releasing the task fails, keep Start, Arm and manual
  valve presses blocked until Stop completes. If only the final release
  failed, retry just that step. Never publish a second summary. Quit and
  window close must also wait for a successful Stop: leave the window,
  camera and broker available for a retry if Stop fails.
- Phase 3 requests silence before waiting for queued evidence or the
  worker. Keep the first successful send time across retries and enter
  it in the trial file once the worker releases it. Restore the normal
  cue source and cancel outstanding automatic work. A failed silence warns
  and retries without changing closed files. A fresh Phase 3 Arm must
  successfully send any outstanding silence first. Quit and window close
  check for an outstanding silence before closing any panel. A failed
  send can drop the connection, so leave the window and broker open to
  reconnect and retry. Switching cue source alone cannot stop a tone.
  Before Start, Quit withdraws permission from both tasks before waiting
  on either worker. Check both closing flags at the socket until both
  workers finish: an unsent reward can still be cancelled even if its tab
  is hidden or Quit is retrying. Retry silence while waiting for Phase 3
  and check it again after hand-off. A paused Quit leaves the window
  open for recovery only. Keep the closing controller selected and refuse
  all new sessions until Quit succeeds: both tasks use the same sender,
  so switching could otherwise start a session with rewards silently blocked.
  Both tasks untick Arm before video close. Use final values for the summary,
  then release the settings and file paths. Keep the result visible without
  measurement or editing. Its trial number is not a current trial for
  notes written between animals.
- Before switching controllers, withdraw permission and wait for the old
  worker just as at Quit. Hiding its panel alone let a delayed Rules reward
  outlive another controller's entire recording. Cancel unsent work, finish
  accounting for any send already attempted, and require silence before
  changing the selection. A failed hand-off keeps the old panel selected
  for recovery via Quit. A successful switch leaves the old worker closed
  until a fresh Arm; it does not reset the seed as a recorded Stop would.
  Discard any Rules choice credit and pending lick top-ups once the worker
  finishes, even when using Files. Give Phase 3 the newly armed animal's
  settings before reopening it. Otherwise a frame before the next screen
  refresh could play the previous animal's cue.

## Alternatives considered

- **Untick on the next screen refresh:** the camera wait can delay that
  refresh, and an old frame can still be in progress.
- **Discard all pending work:** loses evidence for real sends. An empty
  queue alone does not prove the last item finished.
- **Log later water separately or rewrite the summary:** neither prevents
  the unintended reward; both complicate the operator's water total.

## Consequences

Every task recording needs a fresh Arm. Stop resets Files and the probe default
and draws the next seed unless pinned. The fresh limit, earlier-session
note, and historical formats remain unchanged. Arm can still activate a
task before Start; keep the rat off the maze until Start succeeds. Moving
activation to Start and recording interruption reasons are later packages.
Host send success does not prove physical water delivery or silence.

## Evidence / links

- [System design §§3, 11](../system-design.md), [operator steps 7–8](../operator-runbook.md).
- [Operator-day replay](../../host/tests/test_session_day.py),
  [Rules wiring](../../host/tests/test_session_rules_wiring.py),
  [serial cutoff](../../host/tests/test_rig_io.py) and
  [worker hand-off](../../host/tests/test_vision_actuator.py).
