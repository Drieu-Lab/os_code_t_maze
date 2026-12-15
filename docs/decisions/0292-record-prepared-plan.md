# ADR 0292: Preserve the prepared experiment separately from trial history

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `core/session/` preparation, preview, settings evidence, snapshot and bundle audit
- **Supersedes / Superseded by:** —; extends [0289](0289-prepare-one-session-plan.md) and [0291](0291-preview-one-session.md)

## Context

The Files/Tab record cannot name the new sources or preserve a benchmark
independently of the session limit. A calibration copy can fail, fall back
to a newer disk file and still match the snapshot's fingerprint. And a
probe can shift later trials: the final table no longer shows the preview.

## Decision

Use [settings v3](../records-schema.md#session_settings_usedjson-v3-prepared-training-plans)
for prepared training plans. Build it from one preview. Keep the procedure
key, session differences, effective rows, guidance, applied levels and
initial schedule. Preserve only the selected animal's inputs and a roster
fingerprint. Keep the original procedure and calibration bytes, fingerprint
them in the plan and require matching indexed copies. A failed frozen write
is missing; it must not fall back to a fresh disk read.

Check consistency by passing the saved inputs through the same preparation
and preview logic, without opening current files. Return only recorded rows,
never calculated replacements. Compare the manifest, trial header and
available summary independently. Do not compare adaptive choices with the
original schedule. This checks consistency, not delivery or authenticity.

## Alternatives considered

- **Relax v2 checks** — would accept ambiguous new records and change what
  historical evidence means. Keep v1/v2, identifiable older copies and
  Free's empty v2 list on their own paths.
- **Keep only the random seed or final trials** — neither preserves what
  the operator saw independently of the generator and subsequent choices.

## Consequences

DC05b adds readers and an opt-in snapshot path only. DC05c/d must connect
the prepared files and matching manifest and trial metadata, and treat
any missing prepared file as failure. DC06 rechecks at Start. DC10P owns
performance comparisons. Changes to preparation defaults, calibration or
the generator must preserve v3 verification for existing recordings or
introduce a new version with a retained old reader.

## Evidence / links

- [System design](../system-design.md), [pilot procedures](0290-pilot-procedures.md).
- [Recording tests](../../host/tests/test_plan_record.py): failed writes,
  substituted inputs, changed guidance, inactive flags, mismatched seeds
  and an early probe that changes the trial table.
