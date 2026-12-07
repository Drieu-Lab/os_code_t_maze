# ADR 0254: A Bench / Test Run switch writes test sessions to `bench_tests/` and labels them `test`

- **Status:** Accepted
- **Date:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/session_controller.py` (the switch, `_start_session`,
  `_collect_pre_session_state`, `_confirm_bench_run`, Storage dialog text),
  `host/tmaze/core/phase3/phase3_log_reader.py` (`discover_sessions`),
  `host/tmaze/io/derivatives_io.py` (`session_bundles`),
  `docs/operator-runbook.md`
- **Supersedes / Superseded by:** — (uses the `test` label reserved by ADR-0244)

## Context

Bench tests, demos and rig dry runs are recorded with the same Start button as
real sessions, so their bundles land in `<recordings base>\phase3_recordings`
among the rat sessions. Until now the only way to keep one out of the records
was to type its session id into `host/session_ignore.json` by hand afterwards
(ADR-0097). If the operator forgot to clear the Animal ID box, a test run was
filed under a real rat: it showed up in that rat's session list, the integrity
check, the daily water total, the DLC queue and the Phase 3 past-session overlay
(handover review finding `[A-20]`). Ephys bring-up will add many such runs.

WP-1G-1 (ADR-0244) already reserved a `test` label (`session_meta.json` and the
manifest) and taught the session registry, `dlc_offline` and `sync_fit --all` to
skip labelled bundles. Nothing wrote the label yet.

## Decision

- **A yellow "Bench / Test Run" switch on the Session panel.** It is a classic
  Tk check box (Windows ttk themes ignore background colours), on the Storage
  row; while ticked, a yellow banner row says the run is not counted as a rat
  session, and the Mode readout ends in "BENCH". It works in both Phase 3 Cued
  and Rules Shaping mode.
- **Where a bench run goes.** `<recordings base>\bench_tests\<session_id>\`,
  the sibling of `phase3_recordings` (`BENCH_TESTS_SUBDIR`; derived from the
  panel's recordings root, so it follows a Storage-dialog folder change). The
  records tools scan only the folders directly inside the configured roots,
  so nothing ever looks there. This is the first protection.
- **The label.** The bundle is labelled `test: true` (manifest and
  `config/session_meta.json`, via `session_meta.new_session_tags(..., test=True)`).
  If a bench bundle is ever moved into `phase3_recordings`, the registry,
  `dlc_offline`, `sync_fit --all` and now `phase3_log_reader.discover_sessions`
  (the Phase 3 past-sessions overlay) and `derivatives_io.session_bundles` (the
  bundle list behind `dlc_pick_frames` and `derivatives_status`) still skip it.
  This is the second.
- **Guarding against a switch left on** (the worse mistake: a real session saved
  as a bench run is missing from the records and the daily water total, and no
  tool turns it back). The switch is off at every launch and never saved to a
  settings file; it is locked while a session records. With the switch on and an
  Animal ID the roster recognises (retired rats included), Start asks "this run
  will NOT count as a session for rat X - start the bench run?", default No,
  before anything is written to disk. `000`, blank and unknown ids start without
  asking. The switch stays on from one session to the next until it is
  unticked or Experiment Control restarts; it is not reset at Stop. On a PC
  where the roster (`animals.json`) can't be read, every id counts as unknown,
  so a real rat's id also starts a bench run without the question.
- **No weight prompt on a bench run.** No rat is weighed. The animal state is
  still frozen from today's daily-log row if one has a weight, else as
  "unknown".
- **`000` without the switch** starts as before, with a status-line hint to tick
  the switch or add the id to `session_ignore.json`. It is not switched on
  automatically: the Gate dry runs use `000` on purpose to test the real save
  path into `phase3_recordings`, and still go on the ignore list.
- **The Records Manager's "N bundles not yet indexed" hint is unchanged.** It
  counts bundles in the scanned folders, and bench bundles are kept strictly in
  `bench_tests\`, so they never reach it. A test bundle moved by hand into a
  scanned folder would be counted there; that is a manual action, and the
  runbook says not to do it.

## Alternatives considered

- **Label only, in the normal folder.** The readers already skip the label, but
  the "not yet indexed" hint and any lab script that lists the folder would still
  see bench runs. Rejected: the folder keeps them out of everything at once.
- **Folder only, no label.** A bench bundle copied into the archive with the
  real sessions would then count as real. Rejected; the label costs nothing.
- **Remember the switch across launches.** Convenient for a day of bench work,
  but a switch left on from yesterday would silently file a rat's session as a
  test. Rejected.
- **Turn the switch off after every Stop** (and the combination of both
  guards). Safer, but bench work comes in series, and a question only when the
  id is a real rat catches the mistake that matters. The owner chose the
  question alone.
- **Make the Records Manager skip test-labelled bundles in its hint.** Needs one
  extra file read per bundle on every load (archives may be on a network drive)
  and a records-code change, for a case that only arises by hand. Not done.

## Consequences

- Bench runs need no hand edits to `host/session_ignore.json` any more; the list
  stays for the gate dry runs and for older or switch-less test runs.
- Bench bundles accumulate in `bench_tests\` on the rig disk (video included);
  nothing lists or cleans them yet (FW-0096). The disk readout covers the same
  drive.
- A bench run with a real rat's id is still a complete bundle; only the records
  tools ignore it. `bundle_audit` and a single-bundle `sync_fit` check it as
  usual, which is what bench testing of the sync hardware needs.

## Evidence / links

- Handover review `[A-20]`; plan package WP-2A; labels reserved in ADR-0244.
- Tests: `host/tests/test_session_bench_wiring.py`,
  `host/tests/test_phase3_log_reader.py` (`test_skips_bundles_labelled_test`),
  `host/tests/test_bundle_audit.py`
  (`test_bench_run_label_audits_like_a_real_session`).
