# ADR 0235: A rig-wide notes log in the resources repo, linked to sessions by period

- **Status:** Accepted
- **Date:** 2026-12-03
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/records/rig_log.py` (new), `host/tests/test_rig_log.py` (new), `docs/glossary.md`; later steps: `host/tmaze/ui/records_manager.py`, `host/tmaze/ui/session_controller.py`, `host/tmaze/core/session/session_registry.py`
- **Supersedes / Superseded by:** —

## Context

Every kind of note the rig keeps belongs to one session or one rat: the session note timeline in each bundle ([ADR-0074](0074-timestamped-note-entries.md)), per-session annotations ([ADR-0085](0085-records-manager-gui-reversible-surfaces.md)), and the `notes` cell of the daily husbandry table. Notes about the rig or the lab environment that cut across rats and sessions - "left solenoid dripping this week", "new bedding from today", a bug to fix - had nowhere to go except the developers' `docs/notes/` inbox, which operators never see.

Such notes are often written after the fact: a problem noticed at the end of the day, or found days later ("the cue speaker has been loose since Monday"). So the moment a note is typed is a poor guide to which sessions it concerns.

## Decision

Add one rig-wide log, `records/rig/rig_log.jsonl` in the resources repo, read and written by the pure core `tmaze.core.records.rig_log`.

- **One log for bugs and rig/environment notes.** Each note has a `category` from an editable list (`host/rig_log_categories.json`, seeded with `bug`, `rig_hardware`, `environment`, `procedure`, `observation`) and a `status` (`open` / `resolved`). Operators and developers both use it. A note whose category was later removed still loads with its stored name.
- **Linked to sessions by period, not typing time.** A note has `effective_from` (defaults to when it was written, can be backdated) and an optional `effective_to`; it applies to a session when that period overlaps the session and its `animals` list is empty (all rats) or names the session's rat. A date with no time counts as the whole day. Offset-aware and older naive stamps are compared in the host's local time.
- **Resolving ends the period.** Marking a note resolved sets `effective_to` to the resolve time unless an end was already set, so sessions after a fix are no longer linked. Reopening clears that end only if resolving set it (`end_from_resolve`).
- **Recording folders are not changed.** Notes reach analysis through the session registry, which joins them by period on every rebuild, so late and backdated notes still land on the right sessions. The bundle `format_version` is unchanged.
- **File format and safety.** JSON Lines with a first `{"schema_version": 1}` line; readable ids from the creation time (`rn-20261203-055812`). The file is rewritten whole and atomically on each save, like the session notes file, because notes can be edited and deleted. The save path refuses an unreadable or newer-schema file and checks the modification time seen at read ([ADR-0155](0155-records-history-tracked-csvs-and-change-log.md)).

## Alternatives considered

- **Put rig notes in each session's notes file with a scope field.** A note made between sessions has nowhere to go, a note spanning many sessions would be copied into each, and resolving a bug would mean editing finished bundles.
- **Copy the applicable notes into each bundle at Start or Stop.** Notes are often typed after the session, so a copy would usually be empty or out of date; it also needs a format bump in both repos. The registry join covers the need.
- **A CSV like `daily_log.csv`.** Easier to open in Excel, but free text with commas and line breaks and a list of animals fit JSON better, and the session notes already use JSON Lines.
- **Separate logs for bugs and environment notes.** The lab preferred one place to write and search; the category tells them apart.
- **A banner of open issues at Session Start.** Rejected by the lab as too intrusive; open issues show in the Rig log view.

## Consequences

- Operators get a place for rig-wide observations, and bugs found on the rig can be tracked to resolution next to the data they affected.
- The registry (a later step) gains per-session rig-note columns; analyses can exclude or flag sessions during a known problem.
- A note's period is only as good as what the operator enters; a wrongly backdated note links the wrong sessions until it is edited. Edits are logged in the records change log.
- Later steps: the Records Manager "Rig log" tab, a quick "Rig note..." button in Experiment Control, the registry join, and promoting rig-log entries into the analysis repo's `phase3_timeline.json` as sources.

## Evidence / links

- Design discussion with the user, 2026-10-28 to 2026-12-03.
- `host/tests/test_rig_log.py`.
