# ADR 0316: Three recording controls, reset after each session

- **Status:** Accepted
- **Date:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/session/recording_choices.py` (new),
  `host/tmaze/ui/session_controller.py`, `docs/operator-runbook.md`,
  `docs/records-schema.md`, `docs/glossary.md`
- **Supersedes / Superseded by:** — (extends ADR-0254; uses ADR-0314, 0315)

## Context

Design §4 asks the Session panel for three independent controls:
**Experimental / Bench test**, **Save session bundle** (always on for
experiments, optional for a test) and **Record video** (on by default; needs a
saved bundle). Session type and saving are fixed at Start, and the panel
returns to experimental defaults after each test (owner policy 2026-12-14).
Design §2 adds that five trials before video, forty filmed and three after
are 48 trials in one session.

Before this change:

- The Bench / Test Run switch (ADR-0254) **stayed ticked after Stop**. The
  runbook told the operator to untick it before the next rat; a forgotten tick
  saved a real session under `bench_tests\`, missing from the records and the
  day's water.
- There was no unsaved test: every Start wrote a bundle.
- Video could not be off by choice. Start refused without a confirmed video,
  and video stopping during a session was always recorded as lost.
- The session only recognised segment 1's file name (`<id>.mkv`), so a second
  segment (`<id>_v02`) would have been recorded as lost video.

The format-12 readers and the audit already handle operator gaps
(ADR-0314, 0315): `requested: false` with no segments, `started_by` /
`ended_by` = `operator`, and a "video off by choice" gap reported as a note.

## Decision

- **One small rules module**, `core/session/recording_choices.py`: the
  defaults (Experimental, saving, video on), how the three boxes resolve
  (an experiment always saves; no saving means no video), when each can be
  changed (type and saving before Start only; video whenever the bundle is
  saved, until Stop begins), the post-session notice and the labels.
  When saving comes back on (Bench unticked, as the rostered-rat question
  advises, or Save ticked again), video returns to on: it was off only
  because nothing was saved, so a real session cannot start unfilmed by
  accident. A video-off chosen while saving is kept until Start.
- **Save bundle** and **Record video** sit beside Bench / Test Run on the
  Session panel. The Start recheck after each dialog compares all three, so
  a change during the weight or bench question shows the preview again.
- **Unsaved bench test.** Start runs the normal pipeline in a fresh folder
  made by `tempfile.mkdtemp(prefix="tmaze_unsaved_bench_")`, never under a
  recordings root, with no video. Live statistics and diagnostics work as
  usual. When the session ends, and after a failed Start, that folder is
  removed. Only a folder directly under the system temporary directory with
  that prefix is ever removed; anything else is reported as left in place.
  The panel and the Mode readout show **BENCH TEST — NOT SAVING SESSION**
  throughout. A rostered rat's ID is still asked about first, saying that
  nothing will be saved (owner, 2026-12-17: delete at Stop).
- **Video off at Start**: the manifest records `{"requested": false,
  "segments": []}`; tracking, serial and task files are still required.
- **Video during a saved session.** Unticking ends the open segment
  (`ended_by: operator`, marked before the camera is stopped so the poll
  never reads it as a loss). Ticking starts segment *n*+1 with
  `started_by: operator`, confirmed like Start's (file, frame log, manifest,
  writer handoff). A failed start leaves video off, ends a just-added segment
  as `lost` and leaves the task running. A Camera-tab recording is never
  adopted: turning video on is refused while it runs. Session id, plan,
  clock, tracking file and task files never change.
- Unexpected loss is still `lost`, now for any segment; the box then shows
  video off. The single-video manifest streams keep describing segment 1.
- **Reset after every completed session** (Stop finished): Experimental,
  saving, video on (owner, 2026-12-17: video too, not only after bench
  tests). If that changed anything compared with how the session ended
  (including video turned off during it), a blue notice says so until the
  next Start or the next click on a recording box. A failed Start is not a
  completed session, so its choices stay for the retry.
- Ticking Bench leaves **Save bundle** ticked (the ADR-0254 saved bench run);
  the operator unticks it for an unsaved test (owner, 2026-12-17).

## Alternatives considered

- **Unsaved test with no files at all**: every writer (serial, task files,
  delivery ledger, tracking) would need a "no destination" path, and the
  essential-record checks (ADR-0297) would need exceptions. Much more code
  in the riskiest paths for no visible difference to the operator.
- **Keep the unsaved run's temporary folder** for diagnosis: rejected by the
  owner. Someone who needs the files ticks Save bundle.
- **Reset only after bench tests**: a deliberate video-off for one rat would
  silently carry over to the next (design §1).
- **Mark mid-session video restarts as `recovery`**: reserved for DC14b's
  verified recovery after a fault.

## Consequences

- The next real rat can no longer inherit a bench tick or a video-off choice.
- Turning video off stops the camera on the screen thread and can block the
  panel for up to the existing close timeout (ADR-0240), as Stop already did.
- Sessions with more than one segment are refused by the one-video offline
  tools (ADR-0314, FW-0117) until those tools support segments.
- Switching *tracking* off mid-session is still not recorded; DC14a/b owns
  that with tracker-failure priority.
- Not verified on hardware: the real camera starting a second segment and
  the bench-to-experiment reset on the rig belong to the Gate 4-I card.
- Design §4 says an unsaved test keeps "diagnostic logs"; here they exist
  only while it runs (owner decision above). The design wording is to be
  aligned at the documentation package (DC16).
- If a segment start fails after the camera opened but before its files
  were confirmed, those partial files stay unlisted in `video/` and the next
  attempt reuses the number.

## Evidence / links

- Design §§2, 4, 8–9; consolidation plan WP-DC13; R8.
- Reproduced on `b7b3ee2` before the change: Bench / Test Run still ticked
  after Stop, and a saving segment 2 recorded as `lost`.
- Tests: `tests.test_recording_choices`, `tests.test_session_bench_wiring`
  (reset, locks, unsaved run, failed unsaved Start, Free and Rules toggles,
  guarded removal), `tests.test_session_day` (video off → on → off → on:
  5 + 40 + 3 = 48 trials in one session; later segment lost; Camera-tab
  recording refused).
