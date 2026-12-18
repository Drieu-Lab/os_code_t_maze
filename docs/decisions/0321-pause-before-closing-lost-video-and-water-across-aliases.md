# ADR 0321: Pause before closing lost video, report every short segment, and find the day's water under every roster name

- **Status:** Accepted
- **Date:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/ui/session_controller.py` (`_schedule_cap_poll`, `_poll_faults`, `_take_lost_segment`, `_resolve_paths`, `_on_video_toggle`, `toggle_pause`, `resume_refusal`, `_start_video_segment`, `_close_camera_segment`, `_stop_session`, `_work_out_today_water`), `host/tmaze/ui/camera_view.py` (`_encode_loop`, `_flush_remaining`, `stop_recording()`, `_toggle_record`), `host/tmaze/ui/tooltip_text.py`, `host/tmaze/ui/tracker_view.py`, `host/tmaze/ui/experiment_control.py`, `host/tmaze/core/records/daily_water.py`, `host/tmaze/core/records/today_water.py`, `host/tmaze/ui/records_manager.py` (`_day_water`), `host/tmaze/core/session/bundle_audit.py`, `host/tmaze/core/session/bundle_audit_inputs.py`, `host/tmaze/core/session/session_notes.py`, their tests
- **Supersedes / Superseded by:** — (extends ADR-0320; keeps ADR-0230, ADR-0313 and ADR-0319)

## Context

The third round of Review D (the WP-DC14b checkpoint) found these gaps in
ADR-0320 and the records around it:

1. **D-07.** When the poll found lost video, it closed the segment *before*
   pausing the task. Closing a stalled writer can block the Tk thread for up
   to `WRITER_CLOSE_TIMEOUT_S` (5 s). During that time the task still had
   permission, so Phase 3 cues and rewards, or Rules rewards and lick
   top-ups, could still be sent.
2. **D-06.** A frame write that failed in the encoder loop just before Stop
   made the encoder stop the recording by itself. `stop_recording()` then
   saw an idle camera and returned True. Stop also asked the camera nothing,
   because the session no longer owned a saving file. The segment ended
   `lost` without `close_incomplete` and without a Stop warning.
3. **D-08.** The Tracking tab's switch that makes the DLC head the task's
   position (ADR-0230) was locked only while the camera recorded. During an
   unfilmed part of a session (video off by choice, or lost), the operator
   could change it, and a DLC helper failure turned it off. Phase 3's
   position source could then drift within one session.
4. **D-09.** The Stop water line and the Records Manager looked up the day's
   daily row by exact id. A Roster rename keeps the old id as an alias, and
   the old daily rows keep the old id. The bottle and supplement water was
   then missed, and the remaining-supplement estimate came out too high.
   Related: the Records Manager built its id lookup from the roster as it
   was when the window was loaded, and the Stop line from the task's preview
   roster, so a rename saved since then was not seen.
5. **D-10.** The format-12 audit measured gaps between segments from the
   bounds the manifest declares. A segment whose sidecar held no frame, or
   far fewer seconds than declared, did not show up.
6. **D-05 (owner decision).** After lost video, Resume waits for a recovery
   segment (ADR-0320). An operator who decided to continue without video
   could turn Record video off, and Resume then went ahead without asking.

Two further review rounds of the first fixes found more gaps. The timer wrote
the new-rig-error notes before the fault poll paused the task. After a failed
frame the encoder kept writing queued frames, so a frame-timing row could
point at the wrong frame. A recovery segment made the camera forget how the
lost segment's files had closed. When the camera stopped a segment by itself,
two places could notice first: the path poll marked the segment lost and saved
the manifest without pausing (so a reward could go out while a slow drive
blocked the save), and the fault poll paused but did not mark the loss, so
unticking Record video next recorded it as a deliberate video-off and Resume
went ahead. And the audit treated a later segment's empty or unreadable
sidecar as missing, which only segment 1's file check reports.

## Decision

- **Pause first, then close.** `_poll_faults` decides and applies the pause
  first. Pausing withdraws automatic permission synchronously on both tasks.
  Only after that does it write the fault and pause notes, end the lost
  segment, close its files and close video for space. Every later fault
  follows the same order. The session timer runs the fault poll before it
  notes new rig errors, so no note is written while the task still has
  permission. One known exception remains: the throttled free-space check
  (`shutil.disk_usage`) runs before the pause decision, because the decision
  needs it.
- **One step for a segment the camera stopped by itself.** The fault poll,
  the path poll (first thing, before it writes anything) and the Record
  video box all call `_take_lost_segment`: while video is wanted and a
  segment is open but the camera no longer records it, it pauses the task,
  then ends the segment `lost` (which sets the wait for a recovery segment),
  then writes the notes and the manifest. So whichever notices first, the
  task loses permission before any write, and an untick after the camera
  stopped itself is a loss, not a deliberate video-off.
- **A frame lost before Stop is not a clean stop.** The encoder remembers a
  failed in-loop frame write for the current recording and reports it once
  (`video_file`, "frame N was not saved; recording stopped"). When it then
  closes the files, the close is not clean. A recording the encoder ended
  itself leaves `_unclaimed_close_failure`. The next `stop_recording()` waits
  for that close (or for a close still under way) and returns False, then
  clears the flag; a later Stop of an idle camera returns True again. A new
  recording clears the flag when it opens. At Stop, the session asks the camera
  even when it no longer owns a saving file, provided the camera is idle and
  the session has a segment. So a segment that the encoder ended after a failed
  write ends `lost`, with `close_incomplete`, a note, and "VIDEO NOT CLOSED
  CLEANLY" in the Stop status. The audit already reports `close_incomplete` as
  an error.
- **Nothing is written after the first failed frame.** Once one frame fails
  to save, the encoder writes no later frame of that recording, including
  the frames still queued at Stop; they count as not saved. Each saved
  frame-timing row and tracking link therefore points at the frame it
  describes.
- **The lost segment keeps its close result.** When the camera stops a
  segment by itself, the session remembers that segment's number. Before a
  recovery segment opens (the camera is idle then, so this does not block),
  and at Stop, it asks the camera how that segment closed and marks
  `close_incomplete` on that segment, not on the last one. The Stop status
  names every segment marked `close_incomplete`.
- **The task's position source is fixed for the whole session.** The
  Tracking tab gets a `session_active` check from Experiment Control. The
  DLC task-position switch is locked whenever a session is active or the
  camera records. A DLC helper failure in that time keeps the task on the
  head switch, so the rest is logged as `com_fallback` (the body centre, as
  before). The switch is cleared only once both the session and the
  recording have ended. The DLC preview and head-tracking switches keep
  their recording-only lock.
- **The Camera tab's Record button is locked during a session.** The camera
  keeps one close result, so a recording started from that button in a
  video-off stretch could set or clear a session segment's
  `close_incomplete`. While a session is active, the button's handler
  refuses and points to the session's Record video box (also when the
  session check itself fails).
- **The day's daily row is found under any of the rat's names.**
  `daily_water.daily_row_for(animal, date, rows, normalize)` collects the
  date's rows whose `animal_id` the roster normalises to the rat. Rows that
  agree on every water cell count as one row. Rows that disagree give the
  gap `daily_rows_conflict` and no daily row, so the supplement estimate is
  withheld; the known amounts still show. `today_water.today` uses it, so
  Stop and the Records Manager agree (ADR-0313). Nothing is rewritten.
- **Both estimates read the roster as saved now.** The Records Manager's
  `_day_water` and the Stop line read `animals.json` when they make the
  estimate (`load_records_for_write`) for the alias lookup and the target.
  A roster that exists but cannot be read withholds the estimate ("roster
  could not be read"). For the Stop line only, a missing roster file falls
  back to the task's roster.
- **The audit compares each segment's frames with its declared bounds.**
  For a declared (format 12+) segment whose sidecar was read, no saved frame
  is an **error** (`empty:N`). A first frame more than `VIDEO_COVER_SLACK_S`
  (5 s) after the declared start, or a last frame more than that before the
  declared end, is a **warning** (`short:N`). An empty sidecar counts as no
  saved frame; one on disk that cannot be read is an **error**
  (`unreadable:N`). A missing sidecar is still reported once, with the
  files. Video turned off on purpose is still a note. Older bundles are
  unchanged.
- **Resume without video after a loss needs a confirmation** (owner
  decision 2026-12-17; refined 2026-12-18 after a stricter rule was tried,
  see below). Camera frames for tracking are already required:
  a stopped camera, a silent tracker or tracking switched off pause the
  task and refuse Resume (ADR-0318). Losing only the saved recording, with
  tracking still live, may be continued past. When video was lost since
  the pause, no recovery segment has saved a frame, and no segment is open
  (the box unticks itself after a loss, so no tick-and-untick is needed),
  Resume first checks every other fault and the limit as if video were off.
  It then asks "Resume without video?" (default No). No keeps the task
  paused and the status says what to do. Yes makes video off a deliberate
  choice, clears the wait for a recovery segment, adds the session note
  `auto:resume_without_video` ("operator confirmed: continue training
  without video after lost video"), checks the faults once more (one may
  have begun while the question was open) and resumes. With a recovery segment
  open, Resume waits for it to save a frame, as before.

## Alternatives considered

- **Close the stalled writer on a worker thread** instead of pausing first:
  rejected. The session must know whether the close was clean before it
  records the segment's end, and pausing first is enough because pausing
  withdraws permission at once.
- **Count a failed in-loop write as "lost" only**, without
  `close_incomplete`: rejected. The file is missing frames the manifest
  covers, which is exactly what `close_incomplete` warns about.
- **Lock the DLC switch only while the task is running:** rejected. A
  paused session resumes with whatever source the switch then shows. The
  position source is a property of the whole session (ADR-0230).
- **Merge or rewrite daily rows recorded under an old id:** rejected. The
  records are the operator's; the estimate must read them as they are and
  say when they disagree (ADR-0155).
- **Pick the exact-id row when rows disagree:** rejected. Which row is
  right is a welfare record question for a person, not a guess.
- **Refuse Resume after a loss until a recovery segment saves a frame**,
  with no way to go on without video: built in one round, then not chosen
  by the owner. What training needs from the camera is frames for
  tracking, which the fault policy already requires; a recording that
  cannot be restarted would otherwise force Stop and a new session.
- **Block Resume whenever Record video is off:** rejected. Video turned off
  on purpose, without a loss, is ordinary (ADR-0316).
- **Fix each place that notices a self-stopped camera on its own:** tried,
  and each review round found another order of the two polls that slipped
  through. One shared step is simpler to check.
- **Keep writing queued frames after a failed one:** rejected. The writer's
  frame count and the sidecar can then disagree, so later links can point
  at the wrong frame.

## Consequences

- A video stall now pauses before anything that can block the Tk thread,
  so no automatic task command can go out while lost files close.
- A frame lost just before Stop is now an audit error instead of a clean
  segment. Short and empty segments are visible in the audit.
- During an unfilmed stretch of a session, the operator cannot change the
  task's position source. To change it, stop the session.
- A separate Camera-tab recording can no longer run during a session.
- Rats renamed in the Roster get their day's water from every daily row
  for that day. Rows under two names that disagree hold back the supplement
  estimate until someone fixes them in the Records Manager.
- The water-history graphs on the dashboard, weight trends and the Start
  weight prefill still match daily rows by exact id (FW-0119).
- Resuming without video after a loss leaves a note that says the operator
  chose it; the audit still reports the lost segment and the gap.
- A frame write failure loses the rest of that recording's queued frames,
  which were not trustworthy anyway; the segment ends `lost` with
  `close_incomplete`.

## Evidence / links

- Review D (WP-DC14b checkpoint, round 3) findings D-05 to D-10, and the
  WP-DC14c review rounds after it. ADR-0230, ADR-0313, ADR-0316, ADR-0318,
  ADR-0319, ADR-0320.
- Tests: `host/tests/test_session_faults.py` (pause before close and before
  any note from the timer, the path poll noticing first, an untick after the
  camera stopped itself, a second loss, Resume without video asks first and
  is refused while another fault stands, Stop claims a camera that stopped
  itself, a recovery segment keeps the lost segment's close failure),
  `host/tests/test_session_rules_wiring.py` (the same for the Rules task,
  also after the limit), `host/tests/test_fault_policy.py`,
  `host/tests/test_camera_view_recording.py` (real encoder and FFV1 writer,
  sidecar and tracking links, no wrong link after a failed frame, the Record
  button lock),
  `host/tests/test_tracker_view_options.py`, `host/tests/test_today_water.py`,
  `host/tests/test_recording_layout.py` (empty and unreadable later sidecars
  through the real loader).
