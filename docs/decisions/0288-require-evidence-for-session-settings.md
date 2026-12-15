# ADR 0288: Require evidence before reporting the settings a session used

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `settings_used`, `settings_evidence`, Phase 3 Stop, the earlier-session note and the bundle audit
- **Supersedes / Superseded by:** Supersedes the fallback on a failed settings write in [0277](0277-session-settings-used-record.md).

## Context

Removing one file from a copy of a simulated recording changed the reported
limit from 93 trials / 40 minutes to 120 / 60. Removing the loaded file too
gave 120 / 45. Neither was what ran. Stop also accepted another session's
record, including its probe setting. This matters for water estimates when
an individual pulse width was not logged.

## Decision

Use one reader for Stop, the next session's probe note and the bundle
checker. It checks the settings record against the folder ID, task, supported
format and required rows. Check the file against its fingerprint in the
snapshot index when available. A valid fingerprint alone cannot establish
that the contents belong to this session. Keep the distinction between
early, sparse Rules records and complete ones, and between a Free Recording's
explicit empty list and no record.

Stop always knows it needs the record. Offline, even a failed index entry
for that record, a Free Recording, or a summary from version 14 onward
rules out the old format: [0284](0284-free-recording-session-mode.md)
postdates the introduction of both tasks' records. Never try another source
when the record is broken. Otherwise accept a historical Phase 3 copy only
with the resolved pulse, original field and matching source convention of
[0223](0223-bundle-phase3-copy-records-pulse-used.md). Check the manifest
first: even before Stop, a Tab cue mapping, an explicitly unused preset
or a newer reward source identifies a modern session. For both formats,
reject conflicts with the manifest's limit, cue side, reward width or
reward source. Early v1 Files records could label the Pulse box `tab`.

Start can load an old archive verbatim. A changed probe tick or preset
can leave all those manifest values unchanged. For a recording, require
the same session's pre-v13 summary as well as the old copy before falling
back. Summary v13 spans both writers: `90eec02` introduced the settings
record without changing v13; `91aaf8d` still used v13 for settings v2.
Without the record, ambiguous v13 and interrupted sessions stay unknown.
A standalone old configuration can still be read on its own. Report only
values in the copy. Validation never supplies missing values to the summary.

## Alternatives considered

- **Use the bundle version or `rewritten: true`.** Neither changed when
  Phase 3 switched from a rebuilt copy to the file as loaded.
- **Require the new record everywhere.** That would reject genuine older
  copies and unarmed historical shaping sessions.

## Consequences

Stop can still report trials and water supported by logged pulses. Unknown
settings leave `task_params` empty and the next note says “probe unknown”.
The audit distinguishes broken or required-but-missing evidence (error)
from unidentified history (not checked). No change to Arm, the files
written at Start or their versions. No recordings are rewritten. Revisit
the reader when the recorded fields or versions change.

## Evidence / links

- [Reading an incomplete record](../system-design.md#reading-an-incomplete-record)
- [Historical formats and inputs for DC11a](../../host/tests/test_historical_settings.py)
- [Simulated session day](../../host/tests/test_session_day.py): lost record
  in a moved copy; foreign record at Stop and next Start (WP-DC03, R6).
