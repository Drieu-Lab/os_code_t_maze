# ADR 0249: Store manifest stream paths relative to the bundle folder

- **Status:** Accepted
- **Date:** 2026-12-06
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/session/session_log.py` (new `bundle_relative`,
  `SCHEMA_VERSION` 5 -> 6), `host/tmaze/ui/session_controller.py`
  (`_set_stream_path`, `_resolve_paths`, `_CAMERA_COMPANIONS`),
  `host/tmaze/core/session/bundle_audit.py` (`rebase_stream`),
  `host/tmaze/core/session/bundle_audit_inputs.py` (`_streams`)
- **Supersedes / Superseded by:** — (implements FW-0049; refines ADR-0048's
  manifest)

## Context

The session manifest `session_<id>.json` lists every file of the session under
`streams`. Up to schema 5 the rig wrote each one as a full path on the rig PC
(`C:\Users\Celine\Documents\t-maze_recordings\...\<id>\task\phase3_<id>.csv`).
A bundle copied to the `Z:` archive or another computer still names the old
place, so every reader had to repair the paths ([path
rebasing](../glossary.md#path-rebasing)). The `sync/` entries that `sync_fit`
adds were already relative, and so was the golden test fixture. With
`drieu_lab_analysis` disconnected, the new experimenter's analysis starts from
this index, usually on a moved copy.

Three files the camera writes for every recording were not listed at all:
`video/<id>_camera_stats.json` (frame counts and drops, written when the camera
closes), `video/<id>_dlc_head.csv` (DeepLabCut-Live head points, ADR-0224) and
`video/<id>_background.png` (empty-rig image, ADR-0020).

Two reader problems in the bundle audit showed up while checking this (review
`[A-17]`, plan WP-3C1):

- `bundle_audit_inputs._streams()` used the full path from an old manifest
  whenever that file still existed. Auditing a *copy* on the rig PC therefore
  checked the original folder's files and could report a damaged copy as clean.
- `bundle_audit.rebase_stream()` used `os.path.isabs`, which does not treat
  `C:\...` as a full path on macOS or Linux, so an old bundle audited there
  would be misread.

## Decision

- **Relative, forward-slash paths.** The rig stores each stream inside the
  session folder relative to it, with `/` separators: `task/phase3_<id>.csv`,
  `config`, `video/<id>.mp4`. One pure function does the conversion,
  `session_log.bundle_relative(path, session_dir)`. A path that is *not* inside
  the folder is stored unchanged, so the audit still reports a stream that
  points outside its bundle.
- **Schema 6.** The manifest `schema_version` goes from 5 to 6, so a reader can
  tell that from this version on the paths need no rebasing. The keys are the
  same as in schema 5; `sync_fit` keeps re-saving older manifests at their own
  version.
- **Three more streams:** `camera_stats`, `dlc_head` and `camera_background`,
  named after the video (`<video base>_camera_stats.json` and so on). The first
  two match the names `examples/load_bundle_minimal.py` already uses. Each is
  listed **only once the file exists**, so the manifest never names a file that
  isn't there (the audit reports listed-but-missing files as errors). The
  session panel's path poll picks up the background and DLC head files soon
  after Start. The stats file is written only when the camera closes, after
  Stop, and by then the camera no longer reports its recording path; so the
  final path check at Stop finds the companions from the `camera_video` entry
  already in the manifest.
- **The audit reads the copy first.** For an old full path, the file at the
  rebased place inside the audited folder wins; the original path is used only
  for a file that is outside the bundle, so it can be flagged. A file missing
  from the copy is reported as missing.
- **A Windows drive path is a full path on any OS** in `rebase_stream`, the same
  rule as the example loaders.

## Alternatives considered

- **Keep the full path and add a relative one beside it** (FW-0049's first
  sketch). Two values that can disagree, and the full one is wrong as soon as
  the bundle moves.
- **Keep schema 5.** Readers handle both kinds of path anyway, but nothing in
  the file would say which kind a reader should expect; the bump is cheap.
- **Always list the three camera files.** A DLC head file exists only when the
  DLC-Live preview is on, and a background only when the tracker has one, so
  this would produce false "missing" audit errors.
- **Rewrite old Cohort 1 manifests to relative paths.** Not done: bundles are
  not edited after Stop except through the post-Stop edit contract (ADR-0189),
  and every reader already rebases.

## Consequences

- A schema-6 bundle can be moved or copied anywhere and still resolves from its
  manifest alone. Old bundles keep their full paths; the readers rebase them.
- If the camera's close wait at Stop runs out (5 s, ADR-0240), the stats file
  may not exist yet when the manifest is finalised and is then not listed.
  Readers still find it by its usual name.
- `session_controller` compares the converted value before rewriting, so the
  path poll does not rewrite the manifest when nothing changed.
- Still open from `[A-17]`: the unwrapped frame index (WP-3C2), clock-fit segment
  bounds and `apply_clock_fit()` (WP-3C3), and a complete `format.json` (WP-3C4).

## Evidence / links

- Dev scratch bundle `000_20261205_143607`: full `C:\...` paths in `streams`;
  `video/` holds the three unlisted files.
- Handover review `[A-17]`; plan WP-3C1; `docs/future-work.md` FW-0049.
- Tests: `host/tests/test_session_log.py` (`TestBundleRelative`),
  `host/tests/test_bundle_audit.py` (`test_a_drive_path_is_absolute_on_any_os`,
  `TestMovedBundle`), `host/tests/test_session_rules_wiring.py`
  (`test_moved_bundle_lists_relative_paths_and_audits_cleanly`),
  `host/tests/test_session_phase3_wiring.py`
  (`test_phase3_manifest_paths_are_relative_to_the_bundle`). The fake cameras
  in both wiring tests stop reporting their path at Stop, like `CameraView`.
- First review of WP-3C1 found the stats file was never listed on the real rig
  (the fakes had kept reporting their path after Stop); fixed before commit.
