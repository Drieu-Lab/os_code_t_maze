# ADR 0242: animals.json v5 (cohort / active) and a roster writer that keeps fields it does not know

- **Status:** Accepted. Part 1 implemented (WP-1D0); part 2 decided, to be
  implemented by WP-1D without a new ADR.
- **Date:** 2026-12-05
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/records/animals.py` (`KNOWN_FIELDS`,
  `normalize_records`, `carry_unknown_fields`, `_read_meta`),
  `host/tmaze/ui/records_manager.py` (`_roster_add`), `docs/records-schema.md`.
  Part 2 also: `core/records/dashboard.py`, the Records Manager Roster/Daily
  tabs, `phase3_controller.py`, `session_controller.py`, and the resources
  repo's `records/animal/animals.json`.
- **Supersedes / Superseded by:** — (extends ADR-0075, ADR-0161, ADR-0186,
  ADR-0191)

## Context

`animals.json` (resources repo) is the single list of rats (ADR-0075). Cohort 2
will be added next to Cohort 1 (`600/601/602`). Once Cohort 1 stops being
weighed, every daily check will flag those three rats as "not logged today",
and the real Cohort 2 alarms get lost among them (review finding `[B-07]`).
Deleting Cohort 1 from the file is not an option: old sessions and
`dlc_offline` still look them up.

The fix needs new per-animal fields. But the Roster save (`write_records`)
rebuilt every animal from the six fields the code knew (`id`, `aliases`,
`date_of_birth`, `high_tone_is_left`, `daily_water_ml`, `reward_ul`) and
stamped its own schema version. The Roster tab's Add/update button did the
same for the one rat being edited. So any copy of the code older than the new
fields would silently delete them the first time someone saved the roster.
That older copy is a real risk: the live rig runs older code until each
switchover gate, and after a rollback.

## Decision

**Part 1 (WP-1D0, lands at Gate 1a, before any v5 data exists).** This is
[forward compatibility](../glossary.md#forward-compatible): older code keeps
what newer code wrote.

- `KNOWN_FIELDS` lists the per-animal keys this code understands.
  `normalize_records` still coerces those exactly as before, and copies every
  other key through unchanged, after the known ones and in their original
  order. Unknown keys are not validated.
- `carry_unknown_fields(existing, edited)` copies the unknown keys of a rat's
  current entry onto the entry rebuilt from the Roster form, so editing one
  rat keeps the fields the form cannot show. `_roster_add` uses it.
- `_read_meta` stamps `ANIMALS_SCHEMA_VERSION` (still 4) unless the file
  already has a higher integer `schema_version`, which is kept. A file whose
  v5 fields survive a save must not be relabelled v4.

**Part 2 (WP-1D, lands at Gate 1b).** Schema v5 keeps every v4 key and adds
optional per-animal fields:

- `cohort: str` (default `""`) and `active: bool` (default `true`).
- Reserved for the ephys block: `implanted: bool` (default `false`) and
  `tracker_profile: str | null` (default `null`).
- Rats with `active: false` stay in `AnimalRegistry` (old joins,
  `dlc_offline`) but are left out of the daily "not logged today" alarms and
  the default Daily dropdowns, with a "Show retired" toggle.
- Cohort 1 is `cohort: "cohort1"`, `active: true` until it retires, then
  flipped to `false` in the Roster tab.
- The data file is upgraded to v5 only at Gate 1b, after the merge, in the
  same sitting. Never before: until Gate 1a the live rig runs code without
  part 1, which would delete the new fields.

## Alternatives considered

- **Upgrade the file and the code together in one gate.** A rollback after
  that gate would put back code that deletes the v5 fields on its first save.
  Landing the pass-through one gate earlier makes the rollback safe.
- **Refuse to save a file with a newer `schema_version`.** Safer in theory,
  but it would block the operator from editing the roster after a rollback,
  which is exactly when a quick fix may be needed. Keeping the fields does the
  same job without blocking anyone.
- **Fix only the core writer (the plan's first scope).** The Roster tab's
  Add/update button rebuilds the edited rat from its form boxes, so that rat
  would still lose its unknown fields. The owner chose to include the button.
- **Keep stamping the current version.** The fields would survive, but a v5
  file saved by v4 code would claim to be v4. The owner chose the version floor.

## Consequences

- Any later schema can add per-animal fields without a coordinated upgrade of
  every copy of the code, as long as the copies have part 1.
- A typo in a hand-added field name is no longer silently dropped; it stays in
  the file until someone removes it. Unknown fields are never checked.
- The records change log (`records_changes.csv`) does not list unknown fields.
  They are carried through unchanged, so there is nothing to log. WP-1D adds
  `cohort` / `active` to the logged fields; the cue mapping is not logged
  today either (FW-0091).
- A file labelled with a newer version is never lowered, so after a rollback
  the label still says which code last understood it fully.

## Evidence / links

- Handover review `[B-07]`; plan WP-1D0 and WP-1D, and its Locked Cross-WP
  Contract for `animals.json` v5.
- Tests: `host/tests/test_animals.py` (`TestUnknownKeyPassthrough`).
