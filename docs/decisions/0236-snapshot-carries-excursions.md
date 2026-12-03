# ADR 0236: The published Phase 3 snapshot carries the excursion log

- **Status:** Accepted
- **Date:** 2026-12-03
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Affects:** `host/tmaze/core/phase3/phase3_log.py` (`Phase3StateSnapshot.excursions`,
  `Phase3Log.snapshot(excursions=)`), `host/tmaze/core/phase3/excursion_log.py`
  (`parse_csv`), `host/tmaze/core/phase3/phase3_log_reader.py`
  (`snapshot_from_csv`, `excursions_path_for`), `host/tmaze/ui/phase3_controller.py`
  (`_publish_state`, `_append_excursion`); tests `test_phase3_log.py`,
  `test_excursion_log.py`, `test_phase3_log_reader.py`
- **Supersedes / Superseded by:** — (extends ADR-0050 snapshot hand-off and
  ADR-0109 excursion log; first step of the Metrics-tab work in ADR-0237)

## Context

The offline progress dashboard (drieu_lab_analysis ADR-0170) marks each gap in
which the rat made non-stem excursions (darted up a side arm without going up the
stem). The lab wants the live Metrics tab to show the same markers.

The rig already records every outbound trip as it happens: `ExcursionLog`
(ADR-0109), owned by `phase3_controller` on the actuation thread, written to the
session's `_excursions.csv` after each trip. But the Metrics tab only reads the
published `Phase3StateSnapshot` (the immutable copy of the trial table handed from
the actuation thread to the Tk thread, ADR-0050), and that snapshot held no
excursions. Also, a non-stem trip does not change the trial table, so nothing
published a fresh snapshot when one happened.

## Decision

- `Phase3StateSnapshot` gains `excursions: Tuple[ExcursionRow, ...] = ()`, every
  logged excursion so far in append order. `ExcursionRow` is already a frozen
  dataclass and `ExcursionLog.rows` already returns a fresh tuple, so the copy is
  safe to hand across threads like the trial rows.
- `Phase3Log.snapshot()` takes `excursions=`; `_publish_state` passes the
  controller's `ExcursionLog.rows`.
- `_append_excursion` publishes a fresh snapshot (`armed=True`, as the other
  in-tick publishes do) after writing the log, so a non-stem trip reaches readers.
- For the Metrics tab's past-session overlay (ADR-0117), `snapshot_from_csv` also
  reads the paired `<trial csv name>_excursions.csv` when present, via a new pure
  `excursion_log.parse_csv` (the inverse of `render_csv`). A missing or unreadable
  file leaves `excursions` empty.
- The shared `progress_signature` (used by the trial ribbon and the controller to
  decide when to redraw) is NOT changed: adding the excursion count there would
  redraw those widgets on every trip for nothing. The Metrics views that draw
  excursions extend their own change check instead (ADR-0237).

## Alternatives considered

- **Have the Metrics tab read `_excursions.csv` from disk on each poll.** Rejected:
  puts a file read in the 250 ms redraw loop (the "hot path"), the file is
  rewritten after every trip, and there is no file before Start Session.
- **A separate published excursion snapshot on the controller.** Rejected: a
  second hand-off the readers would have to keep consistent with the trial
  snapshot; one snapshot keeps trial rows and excursions from the same instant.
- **Publish only the non-stem rows.** Rejected: the stem rows carry the
  `linked_trial` that credits each non-stem trip to the trial it preceded.

## Consequences

- The snapshot grows by one row per outbound trip (a few hundred small frozen
  rows per session); copying the tuple on each publish is cheap at the trial rate.
- One extra publish per trip; the views' existing change checks keep redraws to
  when something they show changed.
- Sessions recorded before 2026-08-19 have no excursion file, so a reference
  overlay of one shows no markers.

## Evidence / links

- Tests: `test_phase3_log.TestSnapshot.test_snapshot_carries_excursions`,
  `test_excursion_log.TestParseCsv`, `test_phase3_log_reader.TestFileRead`
  (`test_paired_excursions_file_is_loaded`,
  `test_excursions_path_matches_controller_naming`).
- Plan + evaluation: the Metrics-tab vs progress-dashboard comparison (2026-12-03).
