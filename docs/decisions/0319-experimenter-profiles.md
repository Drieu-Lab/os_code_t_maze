# ADR 0319: Launch each experimenter with their own folders and rats

- **Status:** Accepted
- **Date:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/paths.py` (experimenter profiles, `registry_output_dir`),
  `host/tmaze/core/records/animals.py` (roster schema v7, `experimenter`),
  `host/tmaze/core/session/session_start.py` (`experimenter_refusal`,
  `no_profile_question`), `host/tmaze/ui/session_controller.py`,
  `host/tmaze/ui/records_manager.py`, `host/tmaze/ui/experiment_control.py`,
  `host/tmaze/tools/build_session_registry.py`, `host/tmaze/tools/records_check.py`,
  `host/tmaze/core/records/daily_water.py` (`correction_session_missing`),
  `host/tmaze/core/records/today_water.py`, `host/start_rig.bat`, `host/start_records.bat` (new), `host/dev_preflight.ps1`
- **Supersedes / Superseded by:** — (extends 0088, 0113, 0156, 0313 and the roster
  schema line 0075 → 0161 → 0186 → 0191 → 0242); partly superseded by
  [0335](0335-tracking-startup-per-experimenter.md) (a profile may also hold
  a `tracking_startup` block)

## Context

A second experimenter is joining the rig PC. Each person keeps their recordings
in their own folders, and the rig has one folder resolver (`paths.py`,
ADR-0313) fed by one shared set of settings: the saved write folder in
`host/rig_prefs.json` and the scan and archive folders in
`host/recordings_roots.json`. With two people, whoever launched last decides
where the next session is written and what the Records Manager scans.

The welfare risk is the important part. A rat started under the wrong person's
folders writes its session where its owner's tools don't look, so that day's
earned water is missing from the owner's daily water figure and the rat could
get the wrong supplement.

"Profile" already means a Rules shaping profile and a tracker profile, so this
concept is always written **experimenter profile**.

## Decision

1. **Experimenter profile file.** `host/experimenter_profiles/<INITIALS>.json`
   holds folder paths only:
   `{"recordings_base": "...", "scan_primary": "...", "archives": ["..."]}`.
   `recordings_base` is required, `scan_primary` is optional (default: the
   write folder's `phase3_recordings`), `archives` is a list. Every folder must
   be a full path. The name must be letters and digits and should match the
   person's initials in `host/operators.json` (case-insensitive).
2. **Launch.** `start_rig.bat --profile GY [PORT]` and
   `start_records.bat --profile GY` set `TMAZE_EXPERIMENTER_PROFILE` before
   Python starts. An environment variable is needed because the camera's
   default folder is read when the module is imported. Each launcher clears
   the variable first, so a leftover value never applies a profile nobody asked
   for. Before any window opens, `paths.experimenter_profile_problem()` refuses
   a missing or unreadable file, a name that isn't in `operators.json`, or (in
   the dev worktree) any folder outside the scratch folder.
3. **Folders under a profile.** The profile's `recordings_base` is the write
   folder, ahead of the saved GUI choice and `TMAZE_RECORDINGS_DIR`. Its
   `scan_primary` and `archives` replace the shared config's.
   `TMAZE_RECORDINGS_ARCHIVES` still wins, which keeps dev isolation (ADR-0259).
   A named profile that can't be used raises `ExperimenterProfileError` from
   the resolver itself. It never falls back to the shared folders, and in the
   dev worktree it refuses folders outside scratch even for tools started
   without a launcher. Each profile scans only its own folders. The session
   registry is written per profile, to `host/data/phase3_recordings/<INITIALS>/`,
   because a shared file would lose the other person's sessions on every
   rebuild.
4. **Rat ownership.** `animals.json` schema v7 adds a per-rat `experimenter`
   (initials, blank = unassigned), edited in the Records Manager's Roster tab
   and logged in `records_changes.csv` like every roster field. Older readers
   keep it through unknown-field passthrough (ADR-0242), so a rollback can't
   delete it.
5. **Start under a profile (session control owns this, design §10).** Every
   real-rat Start, Free recording included, is refused for a rat that isn't on
   the roster, has no experimenter (the message says to assign one in the Roster
   tab), or belongs to someone else (the message names the owner and says to use
   their shortcut, so the session lands in the folders that count that rat's day
   water). Dummy `000` and Bench runs are exempt. The check reads the saved
   roster at Start and again after every Start dialog, so an assignment saved
   from the Records Manager while the rig is open is honoured, and a change
   during a dialog sends the operator back to review the selection.
   In the Records Manager, saving a daily row or marking a span for another
   experimenter's rat is refused, and a rat no longer this profile's gets no
   remaining-supplement estimate; both are checked against the roster file as
   saved at that moment, so a window that declined Reload after a
   reassignment cannot act on the old owner list. The workbook builders read the profile's
   registry, and the integrity scan covers the same folders as the registry
   (scan, write and archives).
6. **No profile.** Today's behaviour (saved folders, shared registry) with a
   visible "No profile" label in both window titles and the Records Manager's
   folder bar. Starting a rat that has an experimenter asks for confirmation
   (default No), because its session may land outside its owner's folders.
7. **Records Manager under a profile.** The Daily, water, Dashboard and
   Sessions views show only that experimenter's rats. The Roster tab shows every
   rat so rats can be assigned. The folder controls (Browse…, Archives…, and the
   Session panel's storage dialog in the rig) are locked; the folders are changed
   by editing the profile file.
8. **A rat moving to another experimenter.** Change its experimenter in the
   Roster tab and add the old owner's recordings folder to the new owner's
   `archives`, so its history and water figures stay complete (runbook).
   Profiles never scan each other's folders, so an identity correction that
   gives a rat a session this profile cannot see makes that day's water
   evidence incomplete (`correction_session_missing`): the known amounts are
   shown and the remaining-supplement estimate is withheld until the folder
   is added (owner decision 2026-12-17).

## Alternatives considered

- **Warn instead of refuse on a wrong-profile Start** — rejected by the owner:
  a warning that is clicked through still loses that day's water from the
  owner's figure.
- **Ownership in each profile file (a list of rat ids)** — rejected: ownership
  is a records fact, so it belongs with the roster, where it is edited and
  change-logged. Profile files stay folder-only.
- **Each profile also scans the other profiles' folders** — rejected by the
  owner: each person sees only their own sessions.
- **A `--profile` argument parsed by each Python program** — rejected: the
  camera's default folder is fixed at import, before the arguments are read,
  and the broker, Lick Tuner and Experiment Control would each need it.
- **Fall back to the shared folders when the profile file is broken** —
  rejected: it is exactly the silent wrong-folder case this decision prevents.

## Consequences

- Two people can share the PC without their recordings, scans or registries
  mixing. Each needs a profile file and desktop shortcuts (setup guide).
- Every rat must have an experimenter before it can be run under a profile.
  Operators who keep their own records instead of using the Records Manager
  must still keep `animals.json`'s `experimenter` correct, since the rig reads
  it at Start.
- The derived-data folder (`host/derivatives_root.json`) stays shared between
  profiles; nothing found so far requires splitting it.
- A no-profile launch can still write a profiled rat's session to the shared
  folders after the confirmation. Unprofiled use should end once both people
  have shortcuts.
- *Added 2026-12-18 (WP-DC14d):* each person's pair of shortcuts is made by
  `host/make_desktop_shortcuts.ps1 -Profile <initials>` (from the live branch,
  commit c40ba9b, given `-Profile` when merged into dev). Both shortcuts run
  `start_rig.bat` / `start_records.bat`, so the profile and dev checks above
  apply to them.

## Evidence / links

- Owner decisions 2026-12-17 (plan row D14H, to-do `wp-h1-experimenter-profiles`).
- Tests: `host/tests/test_experimenter_profiles.py`, `test_animals.py`
  (`TestSchemaV7`), `test_session_start.py` (`TestExperimenterRefusal`,
  `TestNoProfileQuestion`), `test_records_manager_roster.py`
  (`TestExperimenterProfileViews`), `test_session_free_wiring.py` (profile Start).
