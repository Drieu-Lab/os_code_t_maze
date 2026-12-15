# ADR 0297: Confirm the recording before reporting Start

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent (Cursor) on behalf of Céline
- **Affects:** WP-DC06b, Session, camera, both task tabs and their worker handoff
- **Supersedes / Superseded by:** Supersedes the queued Start binding of ADR-0066,
  warning-only Start failures of ADR-0265 and loose session fallback of ADR-0269;
  extends ADR-0240, ADR-0286, ADR-0287 and ADR-0295.

## Context

In simulation at `48ef7db`, Session reported ACTIVE after video refusal,
serial open failure and failed initial writes, including both Phase 3 files
and the manifest. The camera accepted a request before its worker opened
either output. A Rules event could go to a standalone log instead of the
recording. A later Stop cannot recover missing observations.

## Decision

Session owns Start. After preview checks and exclusive folder reservation,
hold the selected worker until previously admitted work finishes. Use the
bounded handoff from Stop, without ending the run. Do not send the binding
through a queue that drops frames. Create the Rules event file or both
Phase 3 files immediately, even before a first tracked position. Free has
no task files and still needs a settings record with an empty list.

Require the initial notes, animal state, metadata, settings, configuration
index, format, manual pulse log, serial header and applicable frozen inputs.
Optional source files may still be absent and reported as such.
All current Session Starts request video. Wait up to five seconds for this
request's encoder and flushed frame-log header, matching the bounded close
wait in ADR-0240. Force PyAV to open the codec and container before the
first frame. This proves opening, not subsequent coverage. Timeout cancels
the request; only the worker can signal closure and allow another open.
Never adopt or stop a standalone recording.

Write `START_FAILED.txt` before staging the manifest. The registry skips
marked folders, even after a crash or failed cleanup. A frame can fail
during the manifest rename itself. After the rename, wait up to five seconds
for any in-flight frame write, then check that same writer under its lock.
Remove the marker to publish, start the clock display and release the task
before another frame write can begin. Only a confirmed request can report
a saved session video. Manual recording still has its own start and stop.

On failure withdraw permission, request silence, finish or block on cleanup,
close this attempt's files and keep its evidence. If silence is pending,
direct the operator to check sound and the broker and retry Quit, not Stop
or Arm. Where possible, retain the staged manifest as `UNPUBLISHED.json`
and put the failure in `START_FAILED.txt`. No normal summary, earlier-session entry or registry
row. Leave pre-existing folders unchanged. Preserve operator draft notes
without carrying this failure's automatic notes into another run.

## Alternatives considered

- **Poll for filenames:** a path can be advertised before the first write;
  an empty file is not a confirmed writer.
- **Record first and flag gaps later:** a warning cannot replace missing
  serial evidence. A regular manifest would register a failed attempt.
- **Remove partial files:** loses evidence and invites reuse of an ID.

## Consequences

Start may take longer. Keep the animal off the maze until ACTIVE. The
existing Arm step can still allow activity before recording; DC06d owns
its removal. DC12–14 cover selectable video, coverage and faults after
Start. Historical recordings and the successful bundle format are unchanged.

## Evidence / links

- [System design §§3–4, 8–10](../system-design.md), [runbook](../operator-runbook.md).
- `test_session_day.py`, `test_camera_view_recording.py`, task, Bench and
  Free wiring tests: blocked and delayed opens, failed writes, ownership,
  failure during manifest rename, blocked cleanup, pending silence,
  no post-failure activity, collision, retry and normal controls.
