# ADR 0253: Save model stores the tracker settings in force at Save, and keeps the registration settings for reference

- **Status:** Accepted
- **Date:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/vision/tracker.py` (`RatModel.built_params`,
  `registration_params`, `save`/`load` with `built_params_json`,
  `RatTracker.save_model` / `save_blocker_model` / `_copy_for_save`,
  `changed_shaping_fields`), `host/tmaze/ui/tracker_view.py` (`_save_model`
  message); saved `.npz` model files (one new optional key)
- **Supersedes / Superseded by:** Partly supersedes ADR-0027 (which settings a
  saved model restores: those at Save, not those at registration)

## Context

ADR-0027 stores the tracker settings in the saved model and puts them back on
Load, so a model comes back with the tuning it was used with. But it stored the
settings captured when the rat was **registered**. Changing a setting later and
pressing **Save model** wrote the old registration values again.

The owner hit this on 2026-12-07: they lowered the threshold of a saved model
from 19 to 10, saved over the file, and on Load the threshold was 19 again.
Every setting on the Tracking tab behaves the same way (threshold, blur, the
score weights, the size tolerance and so on).

Session bundles were not affected: `config/runtime_params.json` records the live
settings each session ran with, and the offline re-tracker applies those on top
of the model's.

## Decision

- **Save stores the current settings.** `RatTracker.save_model` (and
  `save_blocker_model`) take a copy of the model, under the tracker's lock (the
  tracking thread updates the live model under the same lock, so the copy is
  never half-updated), set its stored settings (`acq_params`) to the tracker's
  current settings, and save the copy. The live model is not changed. Load
  restores the same fields as before (`MODEL_REAPPLY_FIELDS`, ADR-0027).
- **The registration settings are kept** in a new optional key,
  `built_params_json` (`RatModel.built_params`). They are the settings the
  model's size, shape and colour statistics were measured under. Saving a
  reloaded model again keeps the original registration values. Files saved
  before this change have no such key; their stored settings *are* the
  registration settings (`registration_params()` returns them).
- **The save message names the measurement settings that changed.** When one
  of `MODEL_SHAPING_FIELDS` (`proc_max_w`, `thresh`, `blur`, `morph`,
  `min_area`, `max_area`, `cluster_gap`) differs from registration, Save shows
  which ones (e.g. `thresh: 19 -> 10`) and says that if tracking gets worse,
  the rat should be registered again. Otherwise Save stays silent as before.
- The blocker model is saved the same way. Its Load still restores nothing
  (ADR-0034), so for the blocker the stored settings are a record only.

## Alternatives considered

- **Keep registration settings, warn on Save.** Does what ADR-0027 says, but
  not what the operator expects from a Save button, and the bug would stay.
- **Save only the non-measurement settings (score weights, tolerances) as
  current, and keep the measurement settings from registration.** Keeps the
  stored statistics exactly valid, but the operator's threshold change would
  still be lost on Load, which is the reported bug. The owner chose to store
  all current settings.
- **Refuse to save when a measurement setting changed** and require a new
  registration. Too strict: a small threshold change usually tracks fine.

## Consequences

- Load brings back exactly the settings the operator saw when they saved.
- A model saved after a measurement setting changed is restored with settings
  its statistics were not measured under. ADR-0027 warned against this; the
  save message now tells the operator, and the registration values stay in the
  file to compare against.
- Model files gain one optional key. Older rig code ignores it and reads
  `acq_params` as before, so a file saved now opens there too (with the
  current-at-save settings).

## Evidence / links

- Owner report in the WP-3C4 chat (2026-12-07), model
  `animal_ratmodel_test_to_track_head.npz`.
- Tests: `host/tests/test_tracker_model.py` (`TestSaveStoresCurrentSettings`,
  `TestChangedShapingFields`), `test_tracker_view_options.py`
  (`test_save_model_names_shaping_changes_since_registration`).
