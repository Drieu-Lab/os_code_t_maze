# ADR 0255: Background errors go to one register: a rate-limited console line, a red badge and a session note

- **Status:** Accepted
- **Date:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** new `host/tmaze/core/runtime_errors.py`;
  `host/tmaze/io/vision_actuator.py` (`_actuation_loop`),
  `host/tmaze/vision/track_worker.py` (`TrackPublisher.publish`),
  `host/tmaze/vision/maze_pipeline.py` (`on_track`),
  `host/tmaze/ui/camera_view.py` (`_grab_loop`, `_track_loop`, `_encode_loop`,
  `_close_outputs`, `_VideoWriter.close`),
  `host/tmaze/io/dlc_head_client.py` (`_fail`, `_connect`, `close`, `_record`),
  `host/tmaze/ui/phase3_controller.py` (`_note_send_failed`, `_cue_off`,
  `_note_reward_send_failed`),
  `host/tmaze/ui/session_controller.py` (Start, `apply`, `_note_new_rig_errors`,
  `_stop_session`, `_write_session_summary`),
  `host/tmaze/ui/experiment_control.py` (`build_error_badge`),
  `host/tmaze/core/session/session_notes.py` (`AUTO_RIG_ERROR`),
  `docs/operator-runbook.md`
- **Supersedes / Superseded by:** — (extends ADR-0174's write-failure warning and
  ADR-0173/0238's send-failure counter to the background threads)

## Context

The rig's background [threads](../glossary.md#thread) must keep running when
one frame or one write goes wrong, so each wraps its work in a catch-all. Several
of those catch-alls did nothing at all (`except Exception: pass`): the actuation
thread that fires cues and rewards, the tracking-result and fast-view
subscribers, the tracker step, the task-position selector, the hand-off to the
DeepLabCut head helper, the camera's `RetrieveResult`, the video sidecar flush.
The DeepLabCut head file printed to the console and quietly stopped; a helper
that died mid-recording showed only on the Tracking tab. A cue that stopped
firing, or a head file that stopped growing, looked exactly like a normal
session until someone opened the data (handover review `[A-09]`).

Two related signals were also invisible during the run:

- A Phase 3 reward or cue command that did not reach the Due (ADR-0173, 0238)
  showed only as a plain `send_fail:N` on the Phase 3 status line.
- The Due's dropped-line count (`<ms>,TXDROP,<n>`, ADR-0193; since Reflash A1 it
  also counts lines too long for their buffer, ADR-0247) was checked only after
  the session, by `bundle_audit`.

## Decision

- **One register, a pure core.** `tmaze.core.runtime_errors` keeps, per
  `source` (a short fixed name such as `tracker` or `dlc_head_file`), a count,
  the first and the last message, the kind (`error`, or `write` for a failed file
  write) and whether the fault is *ongoing*. It is module-level and guarded by a
  [lock](../glossary.md#lock), the same shape as `config_problems` (ADR-0243),
  because reporters run on worker threads and the readers on the Tk thread.
  `report()` never raises, so it is safe inside any `except` block. Callers pass
  the exception itself (with an optional `prefix`) rather than formatting it,
  so even an exception whose message cannot be turned into text is converted
  inside that guard.
- **A [rate-limited log](../glossary.md#rate-limited-log).** Each report prints
  `[rig error] <source>: <message>` to the console window, the first time and
  then at most once every `LOG_EVERY_S` = 30 s per source, with how many were
  left out. A per-frame fault (25-60 a second) cannot flood the console; a fault
  that persists still shows up while someone watches.
- **A red badge in Experiment Control.** A red bar just above the status bar,
  hidden while the register is empty, reads "! N rig problems (Mx) - click for
  details". It re-reads the register every second. Clicking it opens the
  details (each source with a plain-language line, the count, the time and the
  last message) and a **Clear** button.
- **Session Start and Clear reset it, but not for parts still broken** (owner
  decision). Both drop the one-off errors so a new session starts clean. An
  *ongoing* fault — the DeepLabCut helper has stopped (`dlc_helper`), the camera
  is not open or its grab loop ended (`camera_open`) — stays, because it does not
  repeat and would otherwise vanish while still true (and the next session
  would get no note for it). Only the reporter removes it, by calling
  `resolve()` when it recovers (the helper is ready again or switched off; the
  camera starts grabbing). The DeepLabCut client reports and resolves under its
  own lock, so a `close()` racing a failure cannot leave a stale red entry.
- **One session note per source.** While a session records, the Session panel's
  fast poll adds one note for each source that first failed since Start (and
  again just before and after the summary at Stop): `auto:write_failed`
  (ADR-0174) for a `write` source, and the new `auto:rig_error` for anything
  else. The note names the source and its first message. A source noted once is
  not noted again in that session; the badge keeps the running count. A Phase 3
  send failure therefore leaves two kinds of note: its existing
  `auto:send_failed` for every failure, and one `auto:rig_error` per session.
- **`TXDROP` is read from lines the GUI already receives.** The broker sends
  `STATUS` whenever the port has been quiet for 10 s, and each reply is followed
  by a `TXDROP` line: 27-135 such lines per real session (checked in
  `600_20261204_152407`, `601_20261203_142012`, `600_20261202_154657`). The
  Session panel feeds every count to `TxDropWatch`, also between sessions, so
  the last count before Start is the baseline; a rise during the session
  reports `firmware_txdrop`. Taking the first count *after* Start instead would
  hide drops between Start and the first quiet stretch, the busiest part of a
  session. A count lower than the last one means the Due restarted and began
  again at 0, so the whole new count is lines lost since the restart. Only when
  the GUI has seen no count at all does the first one become the baseline. No
  new serial traffic.
- **Phase 3 send failures** report `phase3_reward_send` and `phase3_cue_send`
  (including a `CUE_OFF` that did not get through) beside their existing
  counter and `auto:send_failed` note.
- **The session summary.** A crash while building it reports `session_summary`
  as a write failure and sets the same "DISK WRITE FAILED" status warning. A
  failed disk write (already a status warning and an `auto:write_failed` note,
  ADR-0174) now also reports `session_summary`, without a second note.
- **Finishing the video.** A failed encoder flush or video close loses the last
  frames, so it reports `video_file` as a write failure; a failed sidecar CSV
  close reports `video_sidecar`.
- **Left as they are:** catch-alls that are meant to be quiet — optional camera
  nodes that a model may not have, encoder options, releasing the camera.
  The "DISK WRITE FAILED" status warning still lasts until the next successful
  summary write (ADR-0174), so after a summary failure it stays visible into
  the next session.

## Alternatives considered

- **Python's `logging` module with a handler for the GUI.** The host code prints
  to the console everywhere else; one module that counts and keeps the first
  message is easier to test and to read. Not done.
- **A badge per tab (Phase 3, Session, camera).** The operator would have to look
  in several places. One badge visible from every tab.
- **Poll `STATUS` from the GUI during a session.** Adds commands to the serial
  stream (and to the capture) for a count the broker's probe already delivers
  often enough. Rejected.
- **Clear the badge only with the Clear button, or never.** A fault from
  yesterday's last rat would stay red into today's first session and train the
  operator to ignore it. Clearing at Start, keeping only what is still broken,
  was chosen.
- **Let Clear hide everything, including parts still broken.** The operator
  could then empty the badge while the DeepLabCut helper is still down, and the
  next session would carry no note for it. Rejected after review.
- **Reuse `auto:write_failed` for every background error.** That tag means "a
  file is not on disk"; a tracker exception is not that. A separate tag keeps
  each one searchable.

## Consequences

- A background fault now shows within a second, on every tab, and the bundle's
  notes say when it started. The rig still carries on exactly as before; no
  cue, reward or tracking behaviour changed, and nothing is added to the normal
  (no-error) path.
- A fault that repeats every frame adds one dictionary update per frame under
  a lock; negligible next to the work that failed.
- The console now shows `[rig error]` lines; old faults that used to be silent
  may turn out to be common. That is the point, but the first days may show
  sources worth fixing at their root.
- A camera that fails to open still needs an app restart; reconnecting is
  FW-0097.

## Evidence / links

- Handover review `[A-09]`; plan package WP-3B2 (with the WP-1A reward-send and
  WP-3A1 `TXDROP` additions).
- Tests: `host/tests/test_runtime_errors.py`, `test_vision_actuator.py`,
  `test_track_worker.py`, `test_maze_pipeline.py`, `test_dlc_head_client.py`,
  `test_camera_view_recording.py` (`TrackLoopErrorTest`, `GrabLoopErrorTest`,
  `VideoFileErrorTest`), `test_error_badge.py` (the widget in a real Tk window),
  `test_session_phase3_wiring.py` (background-error section and the Phase 3
  send-failure tests).
