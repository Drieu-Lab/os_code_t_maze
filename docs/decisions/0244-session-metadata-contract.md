# ADR 0244: Label every session with its mode, epoch, day group, test flag and ephys slot, in one format change

- **Status:** Accepted
- **Date:** 2026-12-06
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/session/session_meta.py` (`SessionTags`,
  `new_session_tags`, `resolve_tags`, `session_group_for`; schema 1 -> 2),
  `host/tmaze/core/session/session_log.py` (manifest 4 -> 5, labels and unknown
  keys round-trip), `host/tmaze/core/session/session_registry.py` (5 -> 6,
  `bundle_tags`, test bundles left out),
  `host/tmaze/core/session/bundle_audit.py` + `bundle_audit_inputs.py`,
  `host/tmaze/core/records/records_audit.py`, `host/tmaze/tools/dlc_offline.py`,
  `host/tmaze/tools/sync_fit.py` (`batch_skip_reason`),
  `host/tmaze/ui/session_controller.py` (one call at Start),
  `host/tools/make_golden_bundle.py`, `docs/records-schema.md`, `host/tests/`.
- **Supersedes / Superseded by:** — . Builds on ADR-0048 (the manifest),
  ADR-0079 (session metadata), ADR-0081 (session registry), ADR-0097 (the
  ignore list), ADR-0159 (the churn check), ADR-0188 (the sync check), ADR-0189
  (the post-Stop manifest edit contract), ADR-0204 (bundle audit) and ADR-0242
  (keep keys the code does not know, for the roster).
- **Refs:** handover review findings [A-04, B-01], [A-13], [A-20], [A-23];
  work package WP-1G-1.

## Context

Every saved session folder (a *bundle*) was assumed to be a Phase 3 cued-task
session with a real rat. Three kinds of session coming soon break that:

1. **Rules Shaping** (Cohort 2's Phase 1/2) - no Phase 3 trial file; rewards
   are fired by the Rules engine.
2. **Passive** sessions in the sleep box before and after the task on an ephys
   day - no task at all, no maze events.
3. **Bench / test** runs - real hardware, sometimes a real rat id, but not
   data.

With no way to tell them apart, the tools misfire: the bundle checker warns
that a Rules or Passive bundle has no trial file, and counts every Rules
reward as an unexplained pulse; the records check calls a pre-sleep session
followed two minutes later by the task session a "restart" (`churn_window`)
and flags a sleep session's failed clock fit; offline DeepLabCut would queue
hours of sleep-box video for the maze model; test bundles go into the session
registry unless someone hand-edits `host/session_ignore.json`. Ephys sessions
will also need to name their Open Ephys recording.

The user interface for these modes comes in later packages (WP-1G-2 Rules,
WP-1G-3 Passive, WP-2A the Bench/Test toggle, WP-3E the ephys fields). Each
would otherwise bump the file formats again.

## Decision

**Reserve all five labels now, in one format change** (the plan's locked
"Session metadata" contract):

| Label | Values | Written by today's rig |
| --- | --- | --- |
| `session_mode` | `phase3` / `rules` / `passive` | `phase3` |
| `epoch` | `pre_sleep` / `task` / `post_sleep` / `combined` / null | `task` |
| `session_group` | `<animal>_<YYYYMMDD>`, derived from the session id, never typed | e.g. `600_20261210` |
| `test` | true / false | false |
| `ephys` | null, or `{system, recording_id, sync_channel, probe_type}` | null |

- Written into **both** `config/session_meta.json` (schema 1 -> 2) and the
  manifest `session_<id>.json` (schema 4 -> 5), from one `SessionTags` value
  made at Start (`session_meta.new_session_tags`).
- **A missing label means the Cohort 1 meaning:** phase3, task, no group, not a
  test, no ephys. One reader, `session_meta.resolve_tags(manifest, meta)`, is
  used everywhere: the manifest's value when the key is present, else
  `session_meta.json`'s, else that meaning. A key that is present is taken as
  written (an explicit null epoch stays null; an unknown mode is kept so it can
  be reported).
- **A new Phase 3 session writes `epoch: "task"`** (owner decision), so old
  and new Phase 3 bundles say the same thing.
- **Old manifests are never changed by a re-save.** The manifest renders the
  labels only from v5, so when `sync_fit` re-saves a v4 Cohort 1 manifest its
  keys stay exactly as they were. And from this change on it keeps top-level
  keys it does not know (in `extra`) and writes them back, so this code and
  later code will not erase fields a future manifest version adds (the same
  failure ADR-0242 fixed for the roster; owner approved). Code from before
  this change does not have that protection: after a rollback to before
  Gate 1b, its `sync_fit` would drop the labels from a v5 manifest when it
  re-saves it. Nothing is lost in that case, because `session_meta.json` keeps
  the same labels and `resolve_tags` falls back to it.
- **Session registry v6:** columns `session_mode`, `epoch`, `session_group`,
  `test` after the rig-note columns (resolved values, so a Cohort 1 row reads
  phase3 / task / blank group). **Bundles labelled `test` are left out**, like
  the ignore list.
- **Bundle checker:** the task file a bundle must list depends on its mode -
  `phase3_task` for Phase 3 (and for an unknown mode, which also gets a
  warning), `rules_task` for Rules, none for Passive. A Rules session's reward
  pulses are checked against the summary's `estimated_water.pulses` plus the
  hand-given ones; with no such count the check is "not checked", not failed.
  The stream name `rules_task` and the `estimated_water` count are the contract
  WP-1G-2 must write to (owner decision).
- **Records check:** `no_summary` and `unfitted_sync` skip Passive sessions
  (no behaviour; the LED clock fit needs maze events). `churn_window` does not
  flag two consecutive sessions with the same non-blank `session_group` and
  **different** epochs. Same group and same epoch - two Phase 3 sessions minutes
  apart - is still a restart, since every new Phase 3 session now has a group.
- **Offline tools:** `dlc_offline` leaves test and Passive bundles out of its
  queue. `sync_fit --all` skips them too, and now also skips ids on
  `host/session_ignore.json` (the registry and `dlc_offline` already did;
  owner approved); each skip is listed with its reason. Fitting one named
  bundle is never skipped.

## Alternatives considered

- **One label per package (mode in WP-1G-2, epoch in WP-1G-3, ...)** - three
  format bumps in a few weeks, and Cohort 2's first bundles would differ from
  its later ones. Rejected by the plan.
- **Labels in `session_meta.json` only** - the manifest is the bundle's root
  index and the file `bundle_audit` and `sync_fit` already read; putting them
  in both costs nothing and lets either file answer.
- **Exempt every same-group pair from the churn check** - would hide real
  Phase 3 restarts, since every new session gets a group.
- **Write `epoch: null` for Phase 3** - old bundles (missing = task) and new
  ones would disagree for the same kind of session.
- **Derive `session_group` inside the manifest when it is built** - would also
  fabricate a group for old manifests read back by `sync_fit`; the group is set
  explicitly at Start instead.

## Consequences

- No visible change for the operator and none for the rats: today every session
  is labelled phase3 / task / not a test. The buttons that set other values come
  in WP-1G-2, WP-1G-3, WP-2A and WP-3E.
- Every new bundle is self-describing about what kind of session it is; every
  Cohort 1 bundle reads unchanged. The golden fixture stays a v4 manifest
  (`make_golden_bundle` pins it) and proves the missing-key meaning.
- `dlc_offline` and `sync_fit --all` now open the manifest and
  `session_meta.json` of each bundle they consider (two small files).
- A test-labelled bundle placed in the main recordings folder (not
  `bench_tests/`) would still be counted as "not yet indexed" by the Records
  Manager's staleness hint; WP-2A handles that (noted in its plan text).
- Passive sleep sessions still cannot be clock-aligned; that needs the
  hardware sync pulse (WP-3A2).
- Revisit if a mode or epoch value is added (Phase 5 adds `spikeglx` to
  `ephys.system`), or if the labels need to be edited after Stop (they are part
  of the immutable session identity under ADR-0189).

## Evidence / links

- Tests: `host/tests/test_session_meta.py` (`TestSessionTags`),
  `test_session_log.py` (`TestSessionLabels`), `test_session_registry.py`
  (`TestSessionLabels`), `test_bundle_audit.py` (`TestSessionModes`, golden
  fixture), `test_records_audit.py` (`TestSessionModeLabels`),
  `test_dlc_offline.py` (`TestSessionLabels`), `test_sync_fit.py`
  (`test_run_all_skips_ignored_test_and_passive_bundles`),
  `test_session_phase3_wiring.py`
  (`test_start_writes_session_labels_to_manifest_and_meta`).
- Review: `C:\Users\Celine\Documents\tmaze_handover_review\review_master.md`
  items 4, 22, 30, 33.
