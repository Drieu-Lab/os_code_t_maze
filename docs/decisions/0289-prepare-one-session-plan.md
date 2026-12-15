# ADR 0289: Prepare one experimental session from a named procedure

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `core/session/session_plan.py`, settings and calibration readers, dev task settings, bundle audit
- **Supersedes / Superseded by:** For prepared plans, replaces reward precedence in [0191](0191-per-animal-reward-volume-from-daily-water.md), [0279](0279-phase3-tab-settings-switch.md) and [0281](0281-rules-tab-settings-switch.md). Extends [0288](0288-require-evidence-for-session-settings.md).

## Context

Selecting B before the screen updated let B inherit A's tones, side and
93-trial limit. A shaping edit changed B's simulated command from 300 to
275 ms. Changing the declared liquid after Arm left a 365 ms command but
changed the estimate. Editing a limit could hide the daily target.

## Decision

Preparation reads current files, resolves the animal's identity and accepts
only explicit differences for that animal, task and phase. Use the existing
named cued presets (blank means the base procedure) and an explicit shaping
profile, never cohort or automatic progression. Keep the exact procedure
and calibration bytes, a [fingerprint](../glossary.md#file-stamp) of the
roster, the selected values, sources, inactive fields and differences.
Consumers get copies. Re-preparing can detect a changed input even when the
rounded valve time happens to match.

The owner confirmed **70 µL of 10% sucrose at the center port** for standard
cued sessions on 2026-12-15. This is an explicit prescription, not a conversion
from the old 365 ms. The measured curve gives 365 ms with existing rounding.
Shaping already names 70 µL per rule. Compare a legacy roster volume against
the usual procedure before applying session differences. Refuse conflicts and
pulse-only procedures. The daily target belongs to accounting only.

Require an explicit liquid at the selected port and measured rows for that
pair. Do not interpret blank labels, approximate concentrations, invalid
gains, seed rows or a stale cached calibration as measurements. Apply tone
checks to the final pitches, including edits and animals without presets.
Opposite choices need distinct pitches even after frequency correction.
AM noise uses its own level, not the inactive tone pitches.

Use the animal ID returned by preparation to identify edits. Refuse edits
keyed to a typed alias: it may now refer to another animal. Require whole
intervention counts so a recorded count cannot differ from the task's.
In shaping, the editor's "none" clears the entire anti-bias block. Require
`null` or omission for no cap in the file: the engine interprets a nonempty
block with an unrecognized mode as a random cap.

## Alternatives considered

- **Refresh the screen before Arm.** Still makes the answer depend on the
  controls and leaves two interpretations of an edit.
- **Replace the settings writer now.** The old record says Files or Tab;
  it cannot truthfully describe the new sources. Compare first, then update
  readers before switching writers.
- **Fill missing rows when reporting.** A sparse procedure can use the
  task's known defaults at preparation; a damaged recording cannot.

## Consequences

WP-DC04 supplies the calculation for comparison. DC05 owns visible edits,
their disposal (including switching away and back), sequence preview and
the recording transition. DC06 rechecks before activation; DC09 handles
delivery. Old Arm and Files / Tab are still present. The explicit dev
default now also precedes daily sizing in the old Files path for animals
without an explicit volume. No roster conversion or deployment.

The current Phase 3 loader now completes partial sequence blocks for new
sessions only. The checker compares shaping profile, limits and enabled
rewards with independent manifest entries, preserving sparse older rows,
flat profiles and intentionally unlimited sessions. No historical rewrite.

## Evidence / links

- [System design §§5, 7, 8, 10](../system-design.md)
- [Protocol comparisons and refusals](../../host/tests/test_session_plan.py)
- [Start, Stop and the next session](../../host/tests/test_session_day.py)
- [Historical controls and contradictory records](../../host/tests/test_historical_settings.py)
