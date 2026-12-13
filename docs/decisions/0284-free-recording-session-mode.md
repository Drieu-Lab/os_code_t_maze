# ADR 0284: A "Free Recording" session mode: camera, serial and settings with no task

- **Status:** Accepted
- **Date:** 2026-12-13
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/session/session_meta.py`,
  `host/tmaze/core/session/session_start.py`,
  `host/tmaze/core/session/task_interface.py`,
  `host/tmaze/core/session/task_summary.py`,
  `host/tmaze/core/session/session_summary.py`,
  `host/tmaze/core/session/settings_used.py`,
  `host/tmaze/core/session/bundle_audit.py`,
  `host/tmaze/ui/session_controller.py`, `host/tmaze/ui/task_view.py`,
  `host/tmaze/ui/tooltip_text.py`
- **Supersedes / Superseded by:** —

## Context

The Task tab offers two controllers, "Phase 3 Cued" and "Rules Shaping"
(ADR-0244 / 0245). Every recording therefore ran one of the two tasks: with
the Phase 3 tab present, Start refuses an unarmed Phase 3 (ADR-0060), so
there was no way to record a rat on the maze with no task running.

The lab also wants plain recordings of a rat on the maze, with water given
only by hand. Those need the camera, the full serial log and the session files,
but no rules engine and no Phase 3, and a label that says so, so readers do
not mistake them for a task session with missing data.

This is not WP-1G-3's `passive` mode (ADR-0246, reserved): `passive` is the
sleep-box epoch around a task, recorded without the maze. A free recording is
a maze session with no task.

## Decision

The owner's choices in the WP-4M11 chat (2026-12-13):

1. **A third Task-tab choice, "Free Recording"**, with the session label
   (`session_mode`) `free` (`session_meta.MODE_FREE`, added to
   `SESSION_MODES`). Selecting it disarms Phase 3 and the rules, as switching
   between the other two already did. It is always offered, even when neither
   task controller loads (proposed in the chat and accepted by the owner
   with the rest of the plan; see Consequences for what this changes when
   the task modules fail to load).
2. **Auto stage "Free"** (`session_start.FREE_STAGE`); the operator can still
   override the stage as in other modes.
3. **Weight prompt as in the other modes.**
4. **Start requires the rig to report Free Roam**, the same check as Rules
   Shaping (`start_refusal`). In the deprecated Full-task firmware mode the
   rig runs its own task and gives reward that no session file counts
   (FW-0068). The message names the Free Recording. No task refusal applies
   (rat armed for, files changed since arm, pending re-arm).
5. **Minimal summary**: start, end, duration, liquid, hand-given water and
   notes. No task section, no task water (`estimated_water` is `null`) and no
   excursion counts: the behaviour panel resets its counts only at a Phase 3
   arm, so in a free session they could be left over from earlier. The text
   summary shows a "Free recording (no task)" section and always shows the
   hand-given water line, even at zero. `scope` is `SCOPE_RULES` (Start to
   Stop, no task trials). Summary schema 13 -> **14**.
6. **`config/session_settings_used.json` is written** with its header
   (`session_mode` `free`, `stage`, `task_label` `free recording`,
   `settings_from` `files`) and an empty `settings` list, so every free bundle
   says it ran on no task settings rather than leaving a reader to guess why
   the file is missing.
7. The core object is **`FreeTask`** (`task_interface.py`), a `NoTask` that
   gives the settings record. `NoTask` itself answers a free label with stage
   "Free" and the free summary inputs, so a failure path never gives a free
   session Phase 3-shaped summary inputs. `is_no_task(FreeTask())` is false,
   so the panel does not note "task unavailable".

Manual presses are counted in the manual-pulse file as in every bundle
(ADR-0257). The bundle checker (`bundle_audit`) expects no task file for a
free bundle and checks that every serial REWARD line was a counted hand
press: the count must equal the summary's `manual_water.pulses`, and a
mismatch is an error (the rig gave reward nobody counted).

The session registry, `records_audit`, `dlc_offline`, `sync_fit` and the
Records Manager keep free bundles in like task sessions and needed no code
change. The first four have tests with a free bundle; the Records Manager
does not read the mode at all, and no test shows a free bundle in its views.

## Alternatives considered

- **Let Start record with Phase 3 not armed** — Start refuses that on
  purpose (ADR-0060), and the bundle would claim `phase3` with no trial file,
  so a deliberate plain recording would look like a fault.
- **Reuse `passive`** — wrong meaning (a sleep-box epoch, ADR-0246), and the
  readers leave passive bundles out of tracking and sync, which a maze
  recording needs.
- **No settings record for free** — readers would have to tell "no task"
  apart from "the record failed to write".
- **Show the excursion counts** — they can be stale (reset only at a Phase 3
  arm), so a number there would mislead.
- **Allow Start in any firmware mode** — the Full-task mode can give
  uncounted reward; requiring Free Roam matches Rules Shaping.

## Consequences

- A free bundle is labelled, checked and listed like any real session; a
  Bench / Test Run tick still marks a dry run.
- Summary readers that branch on `schema_version` see 14; the layout is the
  same apart from the free mode itself.
- If both task modules fail to load (a broken install), the tab used to say
  "Task tab unavailable" and Start recorded a `phase3`-labelled bundle with
  no mode check. It now shows only Free Recording, so Start records a free
  bundle and requires Free Roam. If only Phase 3 loads, a selector now
  appears where there was none. Only the tab side of this is tested.
- Treating an uncounted reward pulse in a free bundle as an error is a
  data-quality choice copied from Rules Shaping, not a welfare rule.
- Tools on a checkout older than this change (and analysis code that
  branches on `session_mode`) do not know `free`: the older bundle checker
  warns "unknown mode" and checks the bundle as a Phase 3 session.
- Phase 3 Start still does not check Free Roam; that stays with FW-0068.
- Revisit if free recordings need their own counts (e.g. excursions reset at
  Start) or another label for a recording with a planned experimenter action.

## Evidence / links

- Work package WP-4M11 (Phase 4 smaller plan), owner decisions 2026-12-13.
- Tests: `host/tests/test_session_free_wiring.py` (a full headless free
  session: Start in Free Roam with nothing armed, refusal otherwise, labels,
  stage, settings record, summary, audit, registry, selector), plus free cases
  in `test_session_meta`, `test_session_start`, `test_task_interface`,
  `test_settings_used`, `test_session_summary`, `test_bundle_audit`,
  `test_session_registry`, `test_records_audit`, `test_dlc_offline`,
  `test_sync_fit`.
- Related: ADR-0244 (session labels), 0245 (Rules Shaping start), 0246
  (passive, reserved), 0257 (manual-pulse file), 0277 / 0283 (settings record),
  FW-0068 (Full-task firmware mode).
