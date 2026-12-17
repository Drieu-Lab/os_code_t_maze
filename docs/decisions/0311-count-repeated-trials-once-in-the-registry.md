# ADR 0311: Count trials repeated by a continued recording once in the registry

- **Status:** Accepted
- **Date:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/session/session_registry.py`,
  `docs/records-schema.md`, `docs/future-work.md` (FW-0102, FW-0116)
  (WP-DC11a)
- **Supersedes / Superseded by:** — . Builds on
  [ADR-0198](0198-cap-anchor-survives-recording-restart.md) (a recording
  continued mid-task carries its trial file) and
  [ADR-0081](0081-session-registry-analysis-entry-point.md) (one registry
  row per bundle).

## Context

Before Start became the only activation (DC06), stopping and starting the
recording while the cued task kept running gave the new bundle a trial file
that repeated the earlier bundle's rows, and its summary counted them again.
The registry copies each summary, and the Records Manager's daily table adds
the day's rows, so those trials and their water were counted twice.

A read-only scan of the live recordings and the `Z:\Ravi` archive
(2026-12-17, 289 bundles) found three such days:

| Later recording | Repeats from | Repeated rows | Registry before → after |
| --- | --- | --- | --- |
| `600_20260923_141558` | `600_20260923_135823` | 23 | 79 → 65 correct, 5.527 → 4.548 mL |
| `602_20260911_142833` | `602_20260911_135549` | 55 | 61 → 43 correct, 5.504 → 3.88 mL |
| `602_20261119_151028` | `602_20261119_144414` | 5 | 3 → 0 correct, 0.21 → 0 mL |

The same scan found no session ID in two roots, no animal disagreeing with
its folder ID, and no Restart outside the two ignored test runs. The
registry still preferred the summary's animal over the folder name when
`animal_state.json` was missing, so a conflicting summary could relabel a
session (finding DC05b-SERIAL-ID).

## Decision

- **Each trial row counts once.** Within one animal and day, ordered by the
  date and time in the session ID, a played row (same `trial` number and
  `trial_start_iso`) counts in the earliest recording whose summary provably
  counted it: scored (`choice_time_iso`, else `trial_end_iso`) by that
  recording's end (manifest `t_end`, else `start_iso` + `duration_s`), with
  the rows scored by then matching the summary's `completed` trials and task
  `pulses`. The pre-DC06 rig kept writing the table into a stopped
  recording's file until the next Start, so a file can hold rows its summary
  never saw; those count in the later recording. A recording without a cued
  summary counted nothing and is not a source.
- **Unverifiable earlier counting is flagged, not guessed.** When an earlier
  recording holds the row but its end is unknown or its file disagrees with
  its summary, the later row keeps the row, reads `unverified:<earlier id>`
  and its `task_reward_ml` is blank.
- **A later recording reports its own results.** Its own rows are those its
  summary counted, less those credited to an earlier recording (all rows
  less those credited, when its own counting can't be shown). `completed`,
  `correct`, `incorrect` and the rates are recomputed with `phase3_stats`
  over them; `trials_total` stays the planned length. If its own file
  disagrees with its summary, it also reads `unverified:<its own id>` and
  its water is withheld. `task_reward_ml` is the
  summary's water times the share of its task pulses (rewards plus top-ups)
  that were not repeated. When pulses of several widths or inconsistent
  counts make that share meaningless, `task_reward_ml` is blank.
- **Registry schema 7 → 8** adds `history_flag` after `test`:
  `repeats:<earlier id>:<rows>` and `unverified:<earlier id>` (`;`-joined)
  and `;water_unknown` when the water was withheld. Blank means the row is
  the summary as recorded. Excursion and compliance columns stay as recorded.
- **A pre-Start row found in no earlier recording stays counted.** Its water
  was delivered, though no video or serial log covers it.
- **The animal comes from what Start wrote:** `animal_state.json`, then the
  manifest, then the folder name; the summary only when none names one.
- **Nothing is written to bundles.** Ignored and test bundles are not
  sources.
- **Restart runs are not summed** (owner, 2026-12-17): no real session has
  one. FW-0102 is closed as not needed.

## Alternatives considered

- **Keep the summary's numbers and flag only, for DC11b to subtract.**
  Rejected by the owner: the daily table would stay wrong until then.
- **Subtract a nominal volume per repeated pulse.** Rejected: stored totals
  are rounded (209.9 µL for three 70 µL pulses), so the result went below
  zero; the share keeps the summary's own figures.
- **Compare copies across roots and flag disagreeing identity fields**
  (companion DC11a scope). Deferred by the owner as FW-0116: nothing in the
  live records needs it today.

## Consequences

- Readers that pin registry schema 7 need updating; columns are read by
  name, and the analysis repository must accept 8.
- A day's sum of `task_reward_ml` now counts each delivery once for the
  three days above. Summaries and bundle audits still describe each
  recording as recorded.
- A same-ID copy in another root still wins silently, and a disagreeing
  animal is not flagged (FW-0116; DC05b-SERIAL-ID stays open for it).
- Today the daily table reads a blank `task_reward_ml` as 0. No live row is
  blank; DC11b must show it as unknown (design §7: an unreadable session is
  not zero).
- The live rig keeps the pre-DC06 behaviour until Gate 4-I, so new continued
  recordings remain possible until then; the rule above covers them.

## Evidence / links

- `host/tests/test_session_registry.py` (`TestRepeatedTrials`,
  `TestAnimalSource`).
- Live read-only check, 2026-12-17: in-memory build over both roots with the
  live ignore list; 287 rows, three flagged as above, none `unverified`, no
  animal changed; each earlier file held exactly the trials and pulses its
  summary counted; recomputing two later summaries' full trial tables
  reproduced their stored counts and accuracy.
- Independent review `a00ddbf0-87ff-4e84-8b4e-8de37951ddac` (BLOCKED: rows
  written to a stopped recording's file were counted nowhere), corrected by
  the summary-counted rule. Correction review
  `db6c5e73-3fa0-47d2-a611-77f058243b4d` (NO BLOCKERS; P1: a three-recording
  chain counted a row written after the middle Stop twice), corrected by
  limiting own rows to those the summary counted; its P2 (a later file that
  disagrees with its own summary) by flagging that recording `unverified`.
  Second correction review `c6675551-bb4a-4711-804e-14d260e07457` (NO
  BLOCKERS); the live check above was repeated on the final code with the
  same result.
- Design: `docs/system-design.md` §§7, 8, 10.
