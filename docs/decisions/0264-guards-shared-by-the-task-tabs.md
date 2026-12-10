# ADR 0264: Guards the Rules and Phase 3 tabs both need are written once, in the pure core

- **Status:** Accepted
- **Date:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/session/session_start.py` (`FREEROAM_TOKENS`;
  from WP-4G2 the Start refusals), `host/tmaze/ui/rules_view.py`,
  `host/tmaze/ui/phase3_controller.py`, `host/tmaze/ui/session_controller.py`
  (WP-4G2), `host/tests/test_session_rules_wiring.py`,
  `host/tests/test_session_start.py` (WP-4G2),
  `host/tmaze/core/session/session_limit.py`,
  `host/tmaze/core/phase3/session_cap.py`,
  `host/tmaze/core/session/session_summary.py` (WP-4G6)
- **Supersedes / Superseded by:** —

## Context

The rig has two task tabs: Rules Shaping and Phase 3 Cued. Around each task sit
the same guards: arming, the gate that decides whether reward may fire, the
refusals at Session Start, and the sizing of the reward. A read-only survey on
2026-12-09 found these guards written twice, once per tab, and drifting apart.
The owner decided that both tabs adopt shared functions, one small package at
a time, with no change to what a session does or records until the visible
fixes that follow (WP-4G8 onward).

This record starts with the smallest case. The firmware tells the PC which mode
it is in with a word on a `MODE` line. The PC treats two words as
[Free Roam](../glossary.md#free-roam): `FREEROAM` and `FREE`. That list was
written three times:

- `session_start.py`, for the Start refusal in Rules Shaping mode (ADR-0245);
- `rules_view.py`, for the Rules tab's reward gate;
- `phase3_controller.py`, for the Phase 3 tab's reward gate (ADR-0046).

The three copies were identical. One test compared the Start copy with the
Rules copy; nothing compared the Phase 3 copy. A change to one copy alone could
have let a tab give reward in a mode where Start refuses, or the reverse.

## Decision

- **One list.** `FREEROAM_TOKENS` stays in
  `host/tmaze/core/session/session_start.py`, a
  [pure core](../glossary.md#core-pure-core--shell-thin-shell) with no screen
  code. Both tabs import
  it; neither holds a copy.
- **The test that only compared copies is removed**
  (`test_free_roam_tokens_match_the_rules_gate`): with one list there is
  nothing to compare.
- **Nothing else changes.** The list still holds `FREEROAM` and `FREE`. Each
  tab still asks `self._mode in FREEROAM_TOKENS`, and Start still asks
  `is_free_roam()`.
- **Where a shared guard lives, in general:** in the pure core, as a plain
  value or function, and each tab keeps its own wording and its own moment of
  asking. Each later package of the shared guard package records its own
  function under "Follow-ups".

## Alternatives considered

- **Keep three copies and add a second "copies match" test for Phase 3** —
  rejected: the test only reports a drift after someone has made it, and a
  fourth user of the list would need a fourth copy and a third test.
- **Put the list in `tmaze.core.protocol`,** next to the `MODE` line parser —
  not chosen: the list already lived in the Start rules file with the function
  that uses it (`is_free_roam`), and the shared guard package plan names that
  file. Moving it later is a one-line change for each importer.
- **Have both tabs call `is_free_roam()` now** — left for WP-4G3, which hands
  the shared gate check a yes/no for Free Roam. The function also trims spaces
  and upper-cases; the tabs upper-case the token themselves and the line parser
  trims it, so the answers agree today.
- **Remove `FREE` from the list** — not done: it would change what the gate
  accepts, and this package changes no behaviour. The firmware in this
  repository reports `FREEROAM` only; `MODE,FREE` is the command the PC sends.

## Consequences

- A new word for Free Roam on the serial line is one added entry in one file,
  and the old word can stay beside it for old firmware and saved logs.
- No change for the operator, the rats or the saved data. A Cohort 1 session
  (no preset, on `host/phase3.json`) arms, gates, starts and records as before.
- No new test guards against a copy being added back to a tab (owner,
  2026-12-10). The tests that record the gate's behaviour are the check.
- The name "Free Roam" no longer says what the mode is for: it now only tells
  the PC that the Due has (re)started its session and is not running the old
  Full task. Renaming it is deferred to
  [FW-0105](../future-work.md#fw-0105-rename-free-roam-now-that-it-is-the-only-mode-in-use).

## Evidence / links

- Tests that pass unchanged: `test_gate_opens_for_both_free_roam_tokens` and
  `test_gate_reasons_and_their_order` in `host/tests/test_session_phase3_wiring.py`
  and `host/tests/test_session_rules_wiring.py` (written in WP-4G0 to record the
  behaviour before this package); `test_is_free_roam` and
  `test_free_roam_may_start_without_phase3` in `host/tests/test_session_start.py`.
- Firmware: `firmware/cue-guided-task/cue-guided-task.ino` (`logModeLine`
  reports `FREEROAM` or `FULLTASK`; the command parser accepts `MODE,FREE` and
  `MODE,FULL`).
- Plan: shared guard package, WP-4G1 (`wp-4g1-free-roam-list`), the first of
  its packages WP-4G1 to WP-4G6 that share a guard; owner decisions
  of 2026-12-09 (both tabs adopt the shared functions) and 2026-12-10 (start
  this record with WP-4G1; no guard test; the rename goes to the backlog).

## Follow-ups

Each later package of the shared guard package adds a dated entry here for the
function it shares. Earlier text is not rewritten.

- **2026-12-10 - WP-4G2: Start refusals in one place.** Every refusal Session
  Start shows now lives in `session_start.py`; the Session panel only gathers
  the inputs and shows the result.
  - The Phase 3 "files changed since arm" refusal (ADR-0248) moved there from
    `session_controller.py` as `phase3_files_changed_refusal`, with the same
    words. Start still asks the Phase 3 tab only outside Rules mode, at the
    same point in the order (after the armed / Free Roam check, before the
    pending re-arm).
  - Each pair of look-alike refusals is one check that takes the wording:
    `armed_for_another_rat_refusal` ("armed for another rat", ADR-0261 /
    ADR-0263) and `files_changed_refusal` ("changed since arm", ADR-0248 /
    ADR-0263; owner, 2026-12-10, beyond the plan's first pair). The four
    wordings are named templates (`PHASE3_ARMED_FOR_ANOTHER_RAT`,
    `RULES_ARMED_FOR_ANOTHER_RAT`, `PHASE3_FILES_CHANGED`,
    `RULES_FILES_CHANGED`), so each tab keeps its own words.
  - The four per-tab names (`animal_mismatch_refusal`,
    `rules_animal_mismatch_refusal`, `phase3_files_changed_refusal`,
    `rules_files_changed_refusal`) stay as short wrappers that keep each
    tab's mode check; WP-4G0's wording tests call them and pass unchanged.
  - Kept as is: a "files changed" check that raises in a tab counts as
    nothing changed, so Start goes ahead. Noted for WP-4G7, which replaces
    those lookups.
- **2026-12-10 - WP-4G3: the three shared gate checks.** The checks both
  tabs make before they may cue or reward - a maze zone map when the task
  needs one, tracking running, firmware in Free Roam - are one function,
  `shared_block_reason` in `host/tmaze/core/task_gate.py`, checked in the
  order both tabs already used.
  - Each tab keeps its own checks ahead of these and works out the inputs
    itself: Rules needs the zone map only when a rule uses zones (and counts
    it as present only when its task-events helper exists); Phase 3 always
    needs it.
  - The function takes the firmware mode text, not a yes/no, because the
    reason shows the mode that was seen (`mode=FULLTASK`, `mode=?`). It asks
    Free Roam through `session_start.is_free_roam`, so the tabs and Session
    Start now ask the question the same way (it also trims and upper-cases;
    the tabs' mode text was already trimmed and upper-cased, so no answer
    changes).
  - **One gate wording (owner, 2026-12-10, a change from the package plan's
    "each tab keeps its own way of printing").** Every gate reason in both
    tabs, the tab-only ones included, reads `gated: <reason>` (`gated_text`).
    The Rules gate line already read that way and does not change. Phase 3's
    status line changes from `gated (<reason>)` to `gated: <reason>` (for
    example `gated: not armed`); the disk-write warning in front of it stays.
    When the gate opens or shuts, and everything a session saves, do not
    change.
  - Noted for WP-4G7: in each tab the yes/no gate check and the gate text are
    still two lists of the tab's own conditions.
- **2026-12-10 - WP-4G4: what the tabs read when Arm is ticked.** Both tabs
  re-read the roster (`animals.json`) and the reward calibration
  (`reward_calibration.csv`) at arm and take a
  [file stamp](../glossary.md#file-stamp) of each (ADR-0248, ADR-0263). That is
  now one module, `host/tmaze/core/reward/arm_inputs.py`.
  - **Shared by default (owner, 2026-12-10).** This refines the Decision's
    "each tab keeps its own wording and its own moment of asking", which is
    not rewritten: from this package to WP-4G7, any mechanism or wording both
    tabs share goes through one implementation, to prevent drift. A
    difference stays only with a stated reason (for example, Stop disarms
    Rules but leaves Phase 3 armed, ADR-0245 / ADR-0060).
  - **When to read** is one rule, `should_read_at_arm`: read unless a
    recording is running and the tab already read at an arm. That was the
    Rules rule (ADR-0263). Phase 3's rule was "never during a recording"
    (ADR-0248). The two give the same answer in every case Phase 3 can reach:
    Session Start refuses a Phase 3 session until Phase 3 is armed, Phase 3
    gets a session only in Phase 3 mode, and every arm leaves a stamp, so
    Phase 3 has always read at an arm before a recording starts.
  - **The read and the stamps** are `read_arm_inputs`. As before, a roster
    file that cannot be read keeps the roster read before, a calibration that
    cannot be read keeps the curve read before, and only those two failures
    are caught. Stamps keep their order (roster, then calibration), which is
    the order Start's refusal names them in.
  - **One wording, in the Phase 3 form (owner, 2026-12-10):**
    `arm_input_notes` writes every warning, each with the warning sign and,
    where a file can be fixed, "Fix the file, then untick and re-tick Arm."
    Phase 3's text is unchanged. Rules' reward line changes: one note per
    line, each with that form. Each tab chooses only where its notes show
    and names what it falls back to without a roster ("the profile's reward
    is used" / "rewards and cue sides come from phase3.json").
  - **The roster's location is looked up in the shared function too.** When
    it cannot be found (only in the dev copy started without the preflight,
    ADR-0260) the note is "no roster found (<error>)", without the "Fix the
    file" advice since there is no file to fix. Rules already showed a note;
    Phase 3 used to let the error escape the Arm click, before it recorded
    that it was armed. It now shows the note and arms. The note also says
    when a roster read earlier is still in use, where Rules used to say the
    profile's reward was used.
  - Rules now counts unusable calibration rows at arm as Phase 3 does (one
    more read of the file), but does not show the count until WP-4G8. If
    that count fails, Rules reports the calibration as unreadable, as
    Phase 3 already did.
  - Nothing a session saves changes, and Phase 3's warnings read as before.
    Tests: `host/tests/test_arm_inputs.py`, and the tab tests that pin each
    warning.
- **2026-12-10 - WP-4G5: a reward volume as a valve time.** Both tabs turn a
  volume (the rat's roster `reward_ul`, a shaping profile's `reward_ul`, or
  Phase 3's volume from `daily_water_ml`) into a valve time with one function,
  `width_for_volume` in `host/tmaze/core/reward/reward_volume.py`. It returns
  `VolumeWidth(pulse_ms, measured)`: the time rounded to 5 ms as before, and
  whether the calibration has measured rows for exactly that port and liquid
  (`has_measured_curve`, ADR-0263). Shaping used to ask the two questions in
  two steps; Phase 3 asked only the first.
  - **One rule for a volume that cannot be sized (owner, 2026-12-10).** When
    the curve turns a volume into no time above 0 ms, `pulse_ms` is None, and
    each tab treats that exactly as it treats "no measured curve". Shaping
    refuses to arm, with a message. Before, it fired 5 ms without saying so:
    the rounding step never returns less than 5 ms, which ADR-0263 never
    chose. Phase 3 uses its Pulse field, as it already did in that case
    (ADR-0191). This cannot happen with today's calibration file; it needs a
    curve whose first segment reaches 0 uL below 0 ms and a small volume.
  - **The difference that stays:** Phase 3 still sizes a volume on the water
    curve or the in-code point when the liquid has no measured curve, and
    ignores `measured`, until WP-4G12 (FW-0103) makes it refuse as shaping
    does.
  - **One wording, moved now (owner, 2026-12-10):**
    `unmeasured_curve_text` ("reward_calibration.csv has no measured curve
    for <liquid> at the <port> port") and `no_positive_width_text`
    ("reward_calibration.csv gives no valve time above 0 ms for <n> uL of
    <liquid> at the <port> port") live beside the function. Shaping builds
    its refusals from them; its existing refusal reads word for word as
    before. WP-4G12 reuses them for Phase 3.
  - A Cohort 1 session (rat 600, 70 uL, 10% sucrose) still arms and saves
    365 ms. Tests: `TestWidthForVolume` in `host/tests/test_reward_volume.py`,
    the new refusal tests in `host/tests/test_rules_reward_ul.py`, and the
    Phase 3 tests that record its fallback in
    `host/tests/test_session_phase3_wiring.py`.
- **2026-12-10 - WP-4G6: the session-limit arithmetic.** The check "has the
  limit been reached?", the `m:ss` clock text and the live countdown token
  moved from the Phase 3 file `core/phase3/session_cap.py` to a task-neutral
  `host/tmaze/core/session/session_limit.py` (`evaluate`, `LimitStatus`,
  `mmss`, `format_countdown`), so WP-4M4's shaping limit reuses them instead
  of copying them. Shaping has no limit yet, so only Phase 3 calls it today.
  - **A neutral word (owner, 2026-12-10).** The shared check calls its count
    limit `count` (`REASON_COUNT`) and takes plain numbers, not Phase 3's
    settings block. `session_cap.evaluate` translates `count` back to
    `trials` and returns its own `CapStatus` (`trials_left`), so every name
    `phase3_controller.py` uses, and the word a bundle saves (`trials` /
    `time`), stay as they were. The owner chose this over having each caller
    pass its own word.
  - **A limit may have one side (owner, 2026-12-10).** A blank (None)
    maximum count or maximum minutes means no limit of that kind; with both
    blank the limit never fires. The countdown then shows that side without
    a maximum (`limit: 87 · 22:10/45:00`, `limit: 87/150 · 22:10`). Phase 3
    always sets both sides, so its banner reads as before
    (`cap: 87/120 · 22:10/45:00`; the label is now the caller's).
  - **The summary's clock text is the shared one (owner OK, a related item
    beyond the plan).** `session_summary._mmss` calls `session_limit.mmss`
    and still shows `--` for a saved value that is not a number. Its copy of
    the water-target sentence is not shared yet:
    [FW-0106](../future-work.md#fw-0106-one-water-target-sentence-for-the-summary-and-the-cap-banner).
  - Nothing a session does or saves changes. Tests:
    `host/tests/test_session_limit.py` (including a check that
    `session_cap.evaluate` gives the same answer as the old formula over a
    grid of counts and times), and `test_session_cap.py` and the cap test in
    `test_session_phase3_wiring.py`, unchanged.
- **2026-12-10 - WP-4G8: one read of the calibration at arm.**
  `read_arm_inputs` now takes the skipped-row count from the same read that
  loads the curve (`reward_volume.reload_calibration` returns it), instead of
  opening the file a second time; the Rules tab shows the count. See
  [ADR-0266](0266-rules-warns-about-skipped-calibration-rows.md).
