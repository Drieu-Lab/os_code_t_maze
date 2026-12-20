# ADR 0341: Serialize records saves on the rig PC

- **Status:** Accepted
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `tmaze.core.records` (`write_guard`, `daily_log`, `animals`, `session_annotations`, `identity_corrections`, `rig_log`, `records_changelog`), Records Manager and Excel builder calls
- **Supersedes / Superseded by:** —

## Context

Two saves could both pass the modification-time check in ADR-0155 before
either replaced the file. In a synthetic Daily test at `8f94b9b`, a notes
save paused after that check, a weight save succeeded, then the notes save
also succeeded and left the weight blank. A shared `.tmp` name could also
let one save replace or remove another's output. The next session and daily
reports would read the surviving file, with no indication of a lost edit.

## Decision

The records core owns safe publication of records. Reporting still computes
totals; preparation and session control still read the saved inputs. The
screen requests a save and handles refusal; it does not decide which of two
overlapping edits wins.

- `records_write(path)` reserves the containing folder, not the destination
  file that will be replaced. On Windows the first process to create a
  machine-wide named mutex for the normalized folder holds its handle; on
  POSIX take a nonblocking `flock` on the directory. Closing the handle or
  process releases the reservation. No lock file is created. Another writer
  gets `RecordsFileError`; the owning thread can enter again. Thus the final
  saved-roster check and Daily write can share one reservation. Keep prompts
  and editing outside it. The rig log has its own folder.
- Hold that reservation from the unchanged check through atomic replacement.
  Read roster metadata and the existing identity decisions inside it. Write
  to a uniquely created temporary file beside the target, close before
  replacement, and remove that temporary file on failure. Keep the rig log's
  disk flush. If the clock repeats or moves back, advance the new file's
  modification time one microsecond past the old one (representable on NTFS)
  and refuse if the filesystem cannot distinguish the versions. Check again
  immediately before replacement.
- Records Manager passes the expected time explicitly. The Excel builders
  reconstruct rows and omit that argument. For these single-read, single-save
  calls remember the time **before** the strict CSV read by thread and path.
  Display reads never update it. A successful implicit save advances it under
  the lock. The annotations builder skips the strict read when the file is
  absent: without a prior observation its implicit write is create-only.
  The Daily builder always calls the strict reader, including for seed.
  Direct Daily writes without a prior read still support one-off replacements.
  An explicit `NO_MTIME_CHECK` skips the comparison, never the lock.
- The change log stays append-only. Protect the first-header check and the
  whole batch through close. As the source has already been saved, retry
  **only lock acquisition** every 10 ms for up to about 250 ms: allow a short
  overlapping save without a long UI wait. On failure preserve the existing
  `OSError` contract for “saved, but change log not written.”

## Alternatives considered

- **Unique temporary files alone** prevent collisions, not stale replacements.
- **Lock just the destination or just one Python process** misses replacement
  of the locked file, another window, or a roster change during a Daily save.
- **Hold the lock from opening a form or workbook** blocks others for as long
  as a person is editing. A lock file also needs a safe recovery policy.

## Consequences

No schema, storage location, field policy or closed bundle changes. Reload
and reconcile a refused edit. Separate record and history writes are not a
transaction: history can arrive out of order or fail after a successful save.
A killed process can leave an unused temporary file but no persistent lock.
Host configuration (tags, categories, audit acknowledgements) is outside
the resources records protocol.

This protects cooperating writers on one PC, not another computer, Git,
older code or hand edits that bypass the lock or restore timestamps. Callers
holding multiple drafts must pass the stamp belonging to each draft. The
builder bridge protects the CSV read-to-save interval, **not** workbook age:
an old sheet can already disagree with the CSV before import. Check and
reconcile it first; `--seed` remains an intentional replacement. If the
builders change to multiple reads or threads they must pass explicit stamps.

## Evidence / links

- [Design §§8–10](../system-design.md#8-data-integrity-and-reproducibility),
  [records history](0155-records-history-tracked-csvs-and-change-log.md),
  [shared Excel writers](0162-builders-import-tmaze.md).
- [Save guard](../../host/tmaze/core/records/write_guard.py) and
  [synthetic regression tests](../../host/tests/test_records_write_guard.py):
  overlapping saves, stale retries, builder call patterns, shared folder,
  process exit without cleanup, failed replacement and change-log batches.
