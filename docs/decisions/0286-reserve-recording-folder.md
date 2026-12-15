# ADR 0286: Reserve a new recording folder before opening any writer

- **Status:** Accepted
- **Date:** 2026-12-14
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `ui/session_controller.py`, `core/session/session_start.py`, all saved session modes
- **Supersedes / Superseded by:** — (refines [0049](0049-per-session-recording-folder-tree.md))

## Context

Two Starts for the same animal in the same clock second produce the same
ID. Even after a fresh arm ([0285](0285-start-after-stop-needs-a-fresh-arm.md)),
the second Start could reuse the first [bundle](../glossary.md#session-bundle).
In a temporary recording at `28296fa`, the second Stop overwrote the
first summary: one correct choice became zero. The old folder setup
also ignored errors, so Start could report success with no usable destination.

## Decision

Session control tries to create the session folder exclusively in the
selected experimental or bench location. The filesystem grants the name
to only one Start. An existing destination is never opened, even if empty
or missing a manifest. Create the required subfolders before setting the
session identity, resetting the timer or opening any recording writer.

On failure refuse Start and show the path. For a name collision with no
possible activity, check the animal ID and retry after the clock advances;
for other errors check storage.
Leave any partially created tree alone. Only a new Start may try again.

## Alternatives considered

- Check for the folder first, then allow reuse: another Start can create
  it between the two steps.
- Add a suffix: changes the ID convention used to identify the animal,
  date and time, and does not by itself guarantee exclusive creation.
- Reuse apparently incomplete folders: missing files are not proof that
  the remaining data are disposable.

## Consequences

The ID, successful bundle layout, reader behavior and archive copy rules
stay unchanged. This protects the chosen destination; it does not scan
other drives or guarantee later writes. A failed attempt can leave empty
directories. Until task activation moves to Start (DC06), a refused recording
does not disarm an already armed task. Place the animal only after successful
Start. In simulation a correct trip after refusal carried into the retry;
the warning and runbook cover possible unrecorded activity before any retry.

This is not a globally unique ID. In review, two different experimental
roots admitted the same ID with different histories; the registry treated
them as one archive copy. DC11's historical checks must distinguish this
case from identical copies and flag ambiguous evidence rather than silently
choosing a history. No registry or archive behavior changes here.

## Evidence / links

- [System design §§3, 8, 10](../system-design.md), WP-DC01, R3.
- `host/tests/test_session_day.py`: forced repeat after re-arm, byte
  comparison, retry, partial and empty destinations, storage failures,
  independent bench and experimental roots and an archive copy.
- `host/tests/test_session_start.py`: distinguish a collision from a
  blocked storage location. [Recovery instructions](../operator-runbook.md).
