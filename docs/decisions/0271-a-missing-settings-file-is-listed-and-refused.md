# ADR 0271: A missing rules.json or phase3.json is listed at launch and blocks arming, in one plain sentence

- **Status:** Accepted
- **Date:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/config_problems.py` (`missing_file_text`, the
  start-up list's closing line), `host/tmaze/ui/rules_view.py` (`_load_rules`),
  `host/tmaze/ui/phase3_controller.py` (`_load_config`),
  `host/tmaze/ui/cue_calibration_view.py` (`read_phase3_for_cues`,
  `phase3_problem_line`, the page's warning line),
  `host/tmaze/core/phase3/phase3_config.py` and `host/phase3.json` (the
  `_schema.note` text)
- **Supersedes / Superseded by:** — (extends
  [ADR-0243](0243-strict-config-and-no-host-writes-on-start.md) and
  [ADR-0267](0267-rules-refuses-to-arm-on-a-broken-rules-json.md) to a missing
  file; follows the "shared by default" rule of
  [ADR-0264](0264-guards-shared-by-the-task-tabs.md); work package WP-4G13 of
  the shared guard package)

## Context

When Experiment Control opens, it lists the settings files that could not be
read ("the start-up list", ADR-0243). Both task tabs only listed a file that
was there but broken:

- **Rules:** since ADR-0267 a missing `rules.json` was refused at Arm, but it
  was not on the start-up list, so the operator found out only when ticking
  Arm.
- **Phase 3:** a missing `phase3.json` was not listed and not refused. The tab
  armed quietly on its built-in defaults, which differ from the committed file
  in 10 settings (for example a 500 ms reward pulse instead of 365 ms, a tone
  cue instead of AM noise, a different schedule generator and a 45-minute
  limit instead of 60). The file's own note even said "Delete this file to
  reset to built-in defaults". That went against ADR-0243's aim that the rig
  never runs a rat on defaults without saying so.
- **Cue calibration page (Setup tab):** it reads `phase3.json` to know which
  tones and AM rates to offer, and showed defaults without a word when the
  file was missing or broken.

Both files are tracked in git, so a missing one should never happen. When it
does, the cause is a bad checkout or a deleted file, and the fix is to
restore it.

## Decision

- **One plain sentence (owner, 2026-12-10).** A missing file is described by
  `config_problems.missing_file_text(name)`: "the file is missing (restore it
  with: git checkout -- host/<name>)". It goes in as the `error` of the three
  sentences ADR-0267 shares (`will_not_arm_note`, `arm_refusal_text`,
  `arm_blocked_line`), so those sentences' words do not change. The start-up
  list's closing line now reads "Fix or restore the file ...".
- **Rules:** a missing `rules.json` is listed at launch, like a broken one; a
  clean Reload takes it off. The refusal at Arm and the orange line are as in
  ADR-0267, with the plain sentence instead of `FileNotFoundError: ...`.
- **Phase 3 too (owner, 2026-12-10).** A missing `phase3.json` is handled
  exactly like a broken one: listed at launch, a tick of Arm is undone, the red
  line says why, Save settings writes nothing, and a Reload while armed keeps
  the running arm on its last good settings and blocks only the next arm. The
  check is in the tab (`_load_config`). `load_phase3_config` still gives
  defaults for a missing file, because archived bundles and the session
  summary rely on it.
- **The note in `phase3.json`** (and the copy the code writes into a fresh
  file) now says "Do not delete this file: Phase 3 will not arm without it".
- **Cue calibration page (owner, 2026-12-10).** The page warns exactly when the
  Phase 3 tab would refuse the file: missing, unparseable, or failing the same
  strict check (a bad value or an unknown key; owner at review). An orange line
  under the page's title names the problem, says Phase 3 will not arm until it
  is fixed, and that the tones and AM rates shown may not be the ones it plays.
  The page offers the same tones and rates as before in every case. The
  warning is set when the page is built, like its tone list, so it clears at
  the next launch. The manual AM cue buttons in the main window read the same
  rates and keep their silent fallback (they only label buttons; nothing is
  armed from them).

## Alternatives considered

- **Keep the raw `FileNotFoundError: [Errno 2] ...` text** - rejected by the
  owner in favour of a plain sentence that says how to fix it.
- **Keep Phase 3's "missing means defaults"** (the file's note promised it) -
  rejected by the owner: the defaults change the reward, the cue and the
  schedule, so arming on them unseen is the failure ADR-0243 set out to stop.
- **List a missing `phase3.json` but still arm** - rejected by the owner, so
  that both tabs treat a missing file the same way (shared by default).
- **Make `load_phase3_config` raise for a missing file** - not taken: the
  readers of archived bundles and the session summary need it tolerant.

## Consequences

- To reset Phase 3 to the built-in defaults, an operator now restores or edits
  the file; deleting it stops Phase 3 from arming.
- The start-up list can name `rules.json` or `phase3.json` with no file
  behind it; the line says how to restore it.
- Phase 3 and Rules sessions on their committed files, Cohort 1 included, arm
  and record exactly as before. No setting changes, but the note text in the
  tracked `phase3.json` does, so every new bundle's `config/phase3.json` (Phase
  3, Rules and Bench sessions alike) carries the new note and a new
  fingerprint in `config/config_snapshot.json`. A comparison of old and new
  bundles by fingerprint (for example Gate 4-I's "matches a bundle made before"
  check) should expect that one difference.
- The restore command in the sentence works from the repository folder
  (`git checkout -- host/<file>`), not from inside `host\` (owner kept the
  sentence as it is, at review).
- The Phase 3 test fixture now writes a defaults file before building the tab
  instead of relying on "missing means defaults".
- The runbook and the settings reference describe this in Gate 4-I's docs
  commit, with the other guard-package fixes.

## Evidence / links

- Tests: `tests/test_config_problems.py`
  (`test_a_missing_file_in_each_sentence`, the closing line);
  `tests/test_session_rules_wiring.py`
  (`test_a_missing_rules_json_is_refused_and_listed`, rewritten from
  ADR-0267's `..._is_refused_too`;
  `test_a_missing_rules_json_at_launch_is_listed_until_restored`);
  `tests/test_session_phase3_wiring.py`
  (`test_a_missing_phase3_json_blocks_arming_until_restored`,
  `test_a_missing_phase3_json_at_launch_is_listed`,
  `test_a_deleted_phase3_json_mid_session_keeps_the_run`; the fixture and the
  two "Start leaves the file alone" checks); `tests/test_cue_calibration_view.py`
  (missing, unparseable, bad value, unknown key; the page with a missing, a
  broken and a good file).
- Plan: shared guard package, section 5, WP-4G13.
