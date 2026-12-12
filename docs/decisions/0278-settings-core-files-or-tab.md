# ADR 0278: One core gives every Phase 3 setting and its source for "Files" or "Tab"; probe on/off becomes a preset key

- **Status:** Accepted
- **Date:** 2026-12-11
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/phase3/settings_source.py` (new),
  `host/tmaze/core/phase3/phase3_config.py` (`PROBE_ENABLED_KEY` in
  `PRESET_KEYS`, `config_rows`, the probe row in `settings_rows`),
  `host/tmaze/core/phase3/cued_presets.py` (the probe key's type),
  `host/phase3.json` (`sequence.probe_blocks.enabled` false),
  `host/phase3_presets.json` (probe on in all four presets)
- **Supersedes / Superseded by:** extends ADR-0274's list of the keys a preset
  may hold (owner: not a package of its own). Its other decisions stand.

## Context

The Phase 3 tab is getting a "Settings from: Files / Tab" switch (WP-4M8,
owner, 2026-12-11), a clean either/or:

- **Files** (the default): `host/phase3.json`, the rat's cued preset laid over
  it, and the rat's roster reward and side. Only the seed and the "Probe this
  session" tick stay editable.
- **Tab**: a complete set of boxes on the tab. The preset and the roster's
  reward and side are not used.

Before the switch can be put on screen (WP-4M8c) the rig needs one tested place
that answers "for this rat, in this position, what is every setting and where
did each value come from?", in the form the bundle's
`config/session_settings_used.json` records (ADR-0277). Today that assembly
lives inside the screen code (`settings_used()` in `phase3_controller.py`) and
knows only "Files". "Tab" values also need their own Arm checks, because the
preset checker (ADR-0274) does not apply to them.

The owner also decided that whether the probe runs by default should follow the
rat: probe on/off becomes a key a preset may hold, `phase3.json` gets probe off,
and the four shipped presets (`600`, `601`, `template_tones`,
`template_am_noise`) get probe on. The "Probe this session" tick still decides
every session (ADR-0276); these values are only its default.

## Decision

A new *pure core* (plain code with no screen; see
[glossary: pure core](../glossary.md#core-pure-core--shell-thin-shell)) `host/tmaze/core/phase3/settings_source.py`:

- `files_settings(config, *, probe_on, preset_name, preset, pulse_ms,
  pulse_source, roster_high_tone_is_left, reward_ul, daily_water_ml)` gives the
  "Files" settings and rows. The values are `phase3.json` with the preset laid
  over it, the roster reward (sized by the caller through the reward
  calibration, which reads a file) and side, and the tick. Sources:
  `preset:<name>`, `animals.json`, `tab` for the probe tick, otherwise
  `phase3.json`. The boxes the tab holds today are recorded `phase3.json`,
  because in "Files" they are locked to the file (WP-4M8c). Bundles keep
  ADR-0277's `tab` labels until WP-4M8c wires the core in.
- `tab_settings(config, *, tab_values, probe_on, reward_ul)` gives the "Tab"
  settings and rows from a complete set of boxes (`TAB_BOX_KEYS`: what the tab
  holds today plus the boxes WP-4M8c adds and the side buttons). A missing or
  extra box raises an error. Owner decisions (2026-12-11):
  - a setting the tab has a box for is `tab`; a setting with no box (reward
    port, minimum reward gap, schedule length, block size, run limits, the
    bias-block "signal" choices, water share at chance) says `phase3.json`.
    This amends the contract wording "in 'Tab' every row is `tab`";
  - a "Tab" record has no `animals.reward_ul` / `animals.daily_water_ml` rows,
    since the roster was not used;
  - a microlitre reward typed on the tab is recorded as `reward.reward_ul`
    (`tab`; null when the ms box was chosen), beside `reward.pulse_ms`.
- `tab_arm_problem(used, *, tone_gains, firmware_proto, reward_width, port,
  liquid)` gives the plain refusal Arm shows for "Tab" values, or "":
  - a value the rig cannot use (the `phase3.json` checks, which include noise
    rates within 1-128 Hz and the fast rate above the slow one);
  - a tone pitch with no volume calibration, when the sound is tones;
  - AM noise when the board reports a protocol below 11 **or has not reported
    yet** (owner). "Files" keeps today's gate, which allows the tick and keeps
    the cue off until the board reports 11+ (ADR-0222);
  - a session limit, when on, beyond the schedule length;
  - a microlitre reward that is not above 0, or that has no measured curve
    (the shared `cannot_size_text`, ADR-0270).

Also:

- `sequence.probe_blocks.enabled` (`PROBE_ENABLED_KEY`) joins `PRESET_KEYS`,
  typed true/false in the preset checker.
- **The probe row is always `tab`**, in both positions and in `settings_rows`,
  even when the rat's preset sets probe on/off. Without this, a preset holding
  the key would label the row `preset:<name>` although the tick decided.
- `phase3_config.config_rows(used, source_of)` is the row walker both
  positions share; `settings_rows` keeps its output unchanged.
- `host/phase3.json` probe off; the four presets probe on, with their notes
  saying the value is the tick's default.

## Alternatives considered

- **Build the core into the Phase 3 tab in this package.** Rejected: the boxes
  are not locked in "Files" until WP-4M8c, so recording them as `phase3.json`
  now would be untrue. This package is the core plus tests only (owner's split).
- **"Every row is `tab`" in "Tab", as first written.** Rejected by the owner:
  the reward port or the schedule length has no box, so the label would be
  untrue.
- **Keep the roster rows in a "Tab" record, for information.** Rejected by the
  owner: the roster was not used, and the rat's cells are in `animals.json`'s
  own history.
- **Keep AM noise as a gate block in "Tab" (as "Files" does).** Rejected by
  the owner: in "Tab" the operator chose every value by hand, and a refusal at
  the tick says at once that this board cannot play the chosen sound.
- **Let a preset's probe value decide the probe.** Rejected: ADR-0276's tick
  decides every session; the preset only sets where the tick starts.

## Consequences

- Nothing a rat gets changes in this package. Today the tick overrides
  `phase3.json`'s and the preset's probe value wherever it is read, so the new
  values only take effect as the tick's default, from WP-4M8c. Until then the
  tick still starts unticked for every rat.
- A bundle's `config/phase3.json` (the file as loaded, ADR-0277) now holds
  `probe_blocks.enabled: false`, so its fingerprint in `config_snapshot.json`
  differs from a bundle made before. Gate 4-I's comparison expects this.
- A Cohort 1 rat (no preset) gets exactly today's values under "Files"
  (`tests/test_settings_source.py` against the golden fixture
  `tests/fixtures/phase3_no_preset_golden.json`).
- "Files" and "Tab" treat a board that has not reported its protocol
  differently; the runbook describes it with the switch (WP-4M8c).
- Related, not done here: a rat without a preset whose `phase3.json` plays an
  uncalibrated tone is still only warned, while preset and "Tab" sessions are
  refused. It is package WP-4M10 in the handover plan (not scheduled).

## Evidence / links

- Plans: the smaller Phase 4 plan's WP-4M8 entry (owner decisions of
  2026-12-11 for WP-4M8 and WP-4M8b); the master plan's amended "Bundle config
  overrides" and "Cued presets" contracts.
- ADR-0222 (AM noise and its firmware gate), ADR-0270 (volume without a
  measured curve), ADR-0274 (cued presets), ADR-0276 (the probe tick),
  ADR-0277 (`session_settings_used.json`).
- Tests: `tests/test_settings_source.py`, `tests/test_cued_presets.py`,
  `tests/test_phase3_config.py`, `tests/test_phase3_presets_wiring.py`.
