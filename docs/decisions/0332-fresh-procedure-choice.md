# ADR 0332: Choose the procedure afresh for every session

- **Status:** Accepted (Ravi, 2026-12-19)
- **Date:** 2026-12-19
- **Author / Agent:** Agent (Cursor) on behalf of Ravi; decisions by Ravi
- **Affects:** Task tab (`task_view.py`, `phase3_controller.py`, `rules_view.py`),
  `core/session/session_plan.py` (`Selection`, `resolve_assignment`), Start
  checks in `session_controller.py`, both Rig view layouts
- **Supersedes / Superseded by:** Partly supersedes
  [ADR-0294](0294-prepared-cued-session.md) (blank follows the roster; an
  explicit key stays selected for a repeat) and the roster lookup at Arm in
  [ADR-0274](0274-per-rat-cued-presets.md). Roster ownership, cue mapping,
  daily targets and the preset file format are unchanged.

## Context

Today the rig picks a procedure for the operator in three ways. The Task
tab opens on Phase 3 Cued and keeps the last controller. A blank cued
procedure means the rat's roster `task_preset`, or `phase3.json` when the
cell is blank, and an explicit key stays selected for a repeat run on the
same rat ([ADR-0294](0294-prepared-cued-session.md)). Shaping starts from
`rules.json`'s `active_profile` and keeps it across animals and sessions.

In the 2026-12-19 design review Ravi preferred a fresh choice: the operator
arrives with a plan, so the rig should not supply one
([GUI brief](../design/gui-design.md), Task). A carried-over choice can run
the wrong procedure without anyone deciding it, most easily on a repeat
run or after a change of animal.

## Decision

1. **Nothing is selected at first.** One list holds every choice, grouped
   by training stage: the shaping procedures, the cued procedures
   (including **Standard cued (`phase3.json`)**, the procedure a blank
   roster cell means today) and **Free recording**. The task type follows
   from the entry chosen; there is no separate Controller choice to keep.
2. **Clear on animal change and on Stop**, including a repeat with the same
   animal, together with one-run edits and the dummy `000` side. An alias
   moved to another rat in the roster is a change of animal too. Clearing
   never waits for the old controller: if a cue is still to be silenced,
   its panel stays in view but nothing is chosen. Keep the choice while
   switching tabs within the same preparation.
3. **Neither the roster nor the last session selects, and the Task tab
   does not show the roster's assignment** (Ravi, 2026-12-19): no tag in
   the list and no hint beside it. The operator works entirely from their
   own plan. A cell naming an unknown procedure no longer refuses Start,
   because the operator's choice, not the cell, decides the session. The
   roster still supplies the animal's cue mapping and daily water target,
   which the preview shows once a procedure is chosen.
4. **A different procedure is allowed without notice** (Ravi, 2026-12-19).
   A session's choice is never written back to the roster.
5. **Start needs a choice.** *Start session* stays disabled with nothing
   chosen, and Start checks again: an empty selection is refused in plain
   words ("Choose a procedure on the Task tab"), even if the screen has not
   refreshed. Preparation no longer fills a blank cued selection from the
   roster; Standard cued is passed as its own explicit choice.
6. **Records do not change.** The bundle already records the procedure that
   ran (`session_settings_used.json` v3 `procedure`, `phase3.json` with an
   empty `phase` for Standard cued, as today), so no schema version changes
   and old bundles read the same.

## Alternatives considered

- **Keep ADR-0294's blank-follows-roster.** Rejected by Ravi: the operator
  arrives with a plan, and a silent default hides whether one was chosen.
- **Tag the roster's cued assignment inside the list, or show it as a
  hint beside the list.** Offered on 2026-12-19. Ravi first chose the tag,
  then changed to hiding it the same evening. The tag would also have
  misled for rats in shaping: the roster names only a cued assignment, so
  a blank cell would have tagged Standard cued.
- **Warn or confirm when the choice differs from the roster.** Offered;
  Ravi chose no notice, since moving a rat on is the operator's decision.
- **Keep the choice for a repeat on the same animal.** Rejected: the brief
  asks for a fresh choice after every Stop, with no one-run edits left over.

## Consequences

- One extra click per session; a forgotten choice blocks Start instead of
  running a default.
- The roster's `task_preset` no longer affects a session. It stays in the
  file, the Records Manager's Roster tab and the shared-edit check of
  affected animals (ADR-0294), but nothing on the Task tab reads it. Whether
  to retire the column is a separate decision.
- Records Manager and `records_check` still validate roster cells; an
  unknown preset name is reported there rather than at Start.
- The operator runbook's Task steps change; the plan-record, preview and
  session-wiring tests that relied on the roster fallback change with it.
- Revisit if operators repeatedly start the wrong procedure.

## Evidence / links

- Owner decisions: [GUI brief](../design/gui-design.md) Task section and the
  2026-12-19 chat answers recorded there.
- [System design §§3, 5](../system-design.md).
- Code: `ui/task_view.py` (the **Procedure** list, `procedure_problem`,
  `clear_procedure`), `adopt_procedure_choice` / `choose_procedure` in
  `ui/phase3_controller.py` and `ui/rules_view.py`, the Start gate in
  `ui/session_controller.py` (`_update_start_ready`, `session_ended`),
  `session_start.no_procedure_refusal`, and `session_plan.resolve_assignment`
  without the roster fallback.
- Tests: `TaskSelectorTest` and `RigWindowWiringTest` in
  `test_session_rules_wiring.py` (list, shared labels, clearing on animal
  change, alias move, lost controller choice and Stop, clearing while a cue
  is unsilenced, Start disabled and refused); `TaskTabChoiceTest` in
  `test_phase3_presets_wiring.py`; `test_the_roster_never_selects_the_procedure`
  in `test_session_plan.py`. Tests of assigned procedures choose them through
  `tests/assigned_choice.py`.
