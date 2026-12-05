# ADR 0240: Close each video before the next starts, name the real animal in the sidecar, lock .pfs loads while recording, and keep rig programs off the faulty CPU core

- **Status:** Accepted
- **Date:** 2026-12-04
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/camera_view.py` (`start_recording`,
  `stop_recording`, `_encode_loop`, `_post`, `.pfs` load, `close`,
  `H264_THREADS`), `host/tmaze/ui/session_controller.py` (`_camera_start`), new
  `host/tmaze/core/cpu_policy.py` + `host/tmaze/io/cpu_affinity.py`, called from
  `rig_broker`, `experiment_control`, `lick_tuner`, `dlc_head_client` and
  `dlc_offline`; `host/dlc_offline.json`; tests `test_camera_view_recording`,
  `test_cpu_policy`, `test_session_phase3_wiring`
- **Supersedes / Superseded by:** — (refines ADR-0048's recording seams and
  ADR-0147's transport settings)

## Context

The handover review found two groups of problems (`[A-12]`, `[A-01]`):

1. **Camera recording** (`[A-12]`, FW-0073).
   - Every video sidecar's header said `animal: animal` (or the firmware's
     `RAT001`): the camera only knew the id from the serial `ANIMAL` line, never
     the canonical id the Session panel resolved.
   - `stop_recording()` only cleared a flag; the encode thread noticed on its
     next 0.2 s poll. A Start in that gap set the flag again before the old file
     was closed, so the new session's frames went into the old session's video,
     and its `_camera_stats.json` could be missing.
   - A `.pfs` file could be loaded mid-recording (grabbing stops and restarts),
     and the load could put the GigE packet size back to ~1500 B because the
     rig's transport settings (ADR-0147) were applied only at camera open.
2. **The rig PC's CPU** (`[A-01]`, Bugs.md `#261018_CpuParityErrors`) logs parity
   errors on logical processors 10/11. Only the DeepLabCut helpers avoided them;
   the broker, Experiment Control (with the camera, tracker and video encoder
   threads) and the Lick Tuner could all run there.

One more constraint was found while fixing the first group: in Tkinter,
`widget.after()` called from a worker thread waits until the Tk thread is free.
The camera's grab and encode threads sent status updates that way, so if the Tk
thread waits for the encode thread (as a synchronous Stop must), an update sent
from the encode thread would make each wait for the other until the timeout.

## Decision

- **Stop waits for the file to close; Start refuses until it has.** A
  `_writer_closed` event is set whenever no video file is open or being
  finished. `start_recording` clears it (together with setting the recording
  flag, under one lock) and the encode thread sets it after the video, sidecar
  and `_camera_stats.json` are closed, after a failed open, when a recording was
  stopped before any file opened, and when the thread exits. `stop_recording`
  waits for it for at most `WRITER_CLOSE_TIMEOUT_S` = 5 s (a normal close takes
  well under a second; the queue holds at most 2 s of frames). If the wait runs
  out, the next `start_recording` is refused with a warning instead of mixing
  two recordings. `start_recording` also refuses if the encode thread is no
  longer running (it would never close the new file, and every later Stop would
  wait the full 5 s). `CameraView.close()` (app quit) gives the encode thread
  the same 5 s instead of 3 s.
- **The session end is stamped when Stop is pressed**, before the camera wait,
  so the manifest's end time and the session duration match the session timer.
  The summary is still written after the wait, so `_camera_stats.json` exists
  by then.
- **Worker threads never call Tk directly.** `_post` puts the call on a queue
  that the preview tick (every 66 ms, on the Tk thread) runs. Status messages can
  appear up to one tick later; neither worker can be held up by a busy Tk thread.
  An error in one queued call is printed and the rest still run, so the preview
  tick (which also unlocks the Record and format controls) never stops.
  Phase 3's actuation thread never posts to Tk, so the short wait at Stop cannot
  delay a cue or reward.
- **The sidecar names the canonical animal.** `start_recording(animal=...)`; the
  Session panel passes the manifest's animal. Without one (a manual Record
  click) the serial id is used, then the placeholder `animal` that
  `bundle_audit` already recognises.
- **No `.pfs` loads while recording.** The "Load .pfs..." button is greyed out
  with the other format controls and refuses if clicked; a load requested just
  before a recording started waits for it to end. After any `.pfs` load the
  transport settings are applied again before grabbing restarts, and the
  recorded `packet_size` / `max_num_buffer` are refreshed.
- **Every rig program pins itself off logical processors 10/11.** The list lives
  only in `tmaze.core.cpu_policy.AVOID_CPUS`; `tmaze.io.cpu_affinity.
  pin_off_avoided()` applies it with psutil, prints one line and carries on if
  it can't. `rig_broker`, `experiment_control` (before any thread starts) and
  `lick_tuner` call it at start-up; the threads a process starts, including the
  video encoder's, inherit it. The DLC-Live helper and `dlc_offline` use the
  same helper; `dlc_offline.json` no longer repeats the list (its `avoid_cpus`
  key is still accepted as an override). On a machine with fewer CPUs than the
  list assumes, nothing is pinned.
- **H.264 encode threads are a named constant, `H264_THREADS` = 4** (was 0, one
  per core; FFV1 keeps one per core for its slices), kept because the rig
  recording below showed no queue drops and an unchanged frame rate. Set it
  back to 0 if live sessions start showing `queue_drops`.

## Alternatives considered

- **`start /affinity FFFFF3FF` in `start_rig.bat`** (the review's and the plan's
  suggestion). Not used: a program started by hand (`python -m ...`, e.g. after a
  crash) would not be pinned, and the mask would be a third copy of the list,
  to be remembered after a CPU swap. Pinning inside each program covers every
  launch path.
- **Non-blocking Stop, waiting only at Start.** Rejected: a Stop followed by Quit
  would still race the file close, and the Stop summary would be written while
  the video was still open.
- **Only order the encode thread's posts after the "closed" signal.** Not
  enough: the "Recording -> ..." message sent when a file opens could still
  meet a Stop pressed right after Start.
- **Re-open the writer when the recording parameters change** (detect the race
  instead of preventing it). Rejected: more code in the encode loop, and a slow
  close would still overlap the next file.

## Consequences

- Stop (and Quit during a session) now returns only after the video is
  complete, normally in well under a second, at most 5 s. While it waits the
  window does not repaint and serial lines are delivered a moment later (their
  receive times are stamped on arrival, ADR-0175, so they are unchanged). Phase 3
  keeps running after Stop (ADR-0060); beam and lick events it handles through
  the window are delayed by the same moment.
- If a close ever takes longer than 5 s, the next session's camera start is
  refused. The Session panel then shows `[camera not recording]` and the camera
  tab says "The previous recording is still being saved": that session has no
  video, so stop it and start again. Expected to be rare: a normal close takes
  well under a second.
- Pinning needs psutil. It is installed on the rig but not listed as a
  dependency; without it each program prints "not pinned" and runs on every
  CPU. To be listed when the environment is written down (WP-3D1).
- New sidecars carry the canonical animal id, so `bundle_audit`'s
  `identity.sidecar_animal` check runs for them; older sidecars still read
  `animal`.
- A bundle's camera provenance reflects the transport settings actually in force
  after a `.pfs` load.
- Pinning applies however a program is started; machine-specific lists belong
  to the local overrides planned in WP-3D1. Open Ephys / SpikeGLX pinning is
  WP-3D2. The BIOS update (Bench Gate 0) remains the real fix for the CPU.
- **Rig check (2026-12-05, from the dev worktree, live GUI closed, animal
  `000`, empty maze):**
  - Pinning: `rig_broker`, `experiment_control` and `lick_tuner` (the Python
    processes) all excluded CPUs 10/11. The broker's `cmd.exe` console host is
    not pinned; it only displays text.
  - Session `000_20261205_000222`: 41 min, H.264 CRF 18, tracking and DLC-Live
    head on, `H264_THREADS = 4`. `counters_this_recording`: 62,149 frames
    saved, `queue_drops` 0, `src_drops` 0, `incomplete` 0; `fps_measured`
    24.959; Basler `failed_buffer` / `buffer_underrun` / `failed_packet` /
    `resend_request` all 0. Baseline (last 12 live sessions): `queue_drops` 0,
    `fps_measured` ~24.95, `incomplete` 13-37. The cap is kept.
  - File size 159.7 MB per 1,000 frames vs 158-159 MB in the six latest live
    sessions, so the cap does not change compression.
  - Stop -> Start -> Stop (`000_20261205_004400`, 11 s): both bundles have a
    complete `.mp4`, sidecar, `_camera_stats.json` and `_dlc_head.csv`; both
    sidecars say `# animal: 000`.
  - Limits: with no rat the tracker does less work and DLC-Live runs on the
    whole-ROI fallback crop (more skips; its counts and `task_position` are not
    comparable to real sessions). Follow-up at the first live session after
    Gate 1a: its DLC-Live skip rate and `queue_drops` against recent sessions.

## Evidence / links

- Review: `C:\Users\Celine\Documents\tmaze_handover_review\review_master.md`
  items 1 (`[A-01]`), 17 (`[A-12]`), 31 (`[A-21]`).
- Handover plan package WP-1C; FW-0073 (sidecar animal), FW-0013 (encode
  threads); `docs/notes/Bugs.md` `#261018_CpuParityErrors`.
- Related: ADR-0040 (tracking off the grab thread), ADR-0048 (recording seams),
  ADR-0147 (GigE transport + camera stats), ADR-0174 (sidecar flush),
  ADR-0239 (shutdown order).
