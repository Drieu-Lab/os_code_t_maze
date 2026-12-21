"""
session_registry.py - the cross-session index / analysis entry point (pure core).

Each Phase 3 recording is a self-describing bundle (manifest + summary +
animal_state + session_meta + notes), but answering "how did rat 600 do across
the last two weeks, and which sessions had a non-stem-dissuasion intervention?"
still means opening dozens of folders by hand. This core folds every bundle under
the recordings root into ONE tidy table - ``session_registry.csv`` - so sessions
become queryable/filterable in a spreadsheet or pandas: one row per session with
its husbandry context, behaviour, the four water channels, and per-tag
intervention tallies.

Design (docs/decisions/0081):

- **Full, idempotent rebuild.** Re-scan all bundles every run (never append), so
  re-running never double-counts. The thin ``build_session_registry.py`` shell
  resolves the recordings root + the note-tag vocabulary and writes the files;
  this core does the reading/joining/formatting and is headlessly testable.

- **Prefer the bundle's frozen state over re-joining by date.** Read the
  husbandry scalars straight from ``config/animal_state.json`` (ADR-0077); only
  fall back to a ``(animal, date)`` join against the daily table (ADR-0076) for
  older bundles that lack it. This retires the fragile date half of the key for
  new sessions and is robust to later edits of ``daily_log.csv``.

- **Four water channels, not one.** Surface ``task_reward_ml`` (auto rewards, from
  the summary's ``estimated_water``), ``manual_reward_ml`` (operator GUI-button
  reward dispenses, from the summary's ``manual_water``; ADR-0084, supersedes
  0078), the supplemental top-up from the daily table (legacy free-text
  ``supp_water`` plus its v3/v4 numeric split ``supp_water_ml`` /
  ``supp_access_min``; docs/decisions/0160) and the restriction span
  ``water_on``/``water_off`` as SEPARATE, provenance-labelled columns so the
  "accounted several ways" water reconciles in one row. Task and operator reward
  are disjoint, so those two add up; the rest are distinct figures.

- **Stable tag output.** Because the note-tag vocabulary (``note_tags.json``,
  ADR-0074) is user-editable, "one wide column per tag" would make the schema
  non-stationary across rebuilds. So the churn-proof form is the tidy long file
  ``session_registry_tags.csv`` (``session_id, tag, count``); the wide ``tag_*``
  columns in ``session_registry.csv`` are derived from the *current* vocabulary at
  build time (a convenience view over the tidy truth).

- **Cue sets, not cue columns** (v7, docs/decisions/0283). The ``cue_set``
  column holds a word generated from the cues' values (``am_noise_32_2``); the
  lookup table ``session_registry_cue_sets.csv`` describes each word once, so
  a new cue type adds rows there, not columns here.

- **Degrades gracefully.** A bundle missing ``animal_state.json`` or an unmatched
  daily-table row leaves those columns blank rather than failing; the daily-table
  join is skipped entirely when the table is absent.

The behaviour columns are NOT recomputed here: accuracy / per-cue / side bias come
from the summary's ``cued_task`` block (``phase3_stats``, ADR-0052) and the
excursion/compliance columns from its ``locomotion`` block (``behavior_stats``,
ADR-0032, mapped per ADR-0080). This module only selects, joins, labels, and
serialises what the bundles already hold.

Schema v2 (docs/decisions/0157) makes a build SELF-DESCRIBING and REFUSABLE:

- **Provenance header.** Besides ``# schema_version``, the CSV opens with
  ``# built_at=``, ``# code_commit=``, ``# roots=`` (JSON list) and one
  ``# <input>_sha=`` line per joined input (daily log, tag vocabulary, ignore
  list), so anyone holding the file can tell which folders were scanned and
  which inputs shaped it (:class:`BuildMeta`).
- **Root-relative ``bundle`` + a ``root`` column.** A history split across
  drives (docs/decisions/0113) is recorded as (which root, which folder under
  it) rather than one absolute path; :func:`bundle_path` re-joins them (and
  still understands a v1 absolute ``bundle``).
- **Shrink check.** :func:`shrink_check` compares the previous build's session
  ids with the new ones so a build that would LOSE sessions (a drive not
  mounted, a mistyped root) can be refused instead of silently accepted.

Pure stdlib (``json`` / ``csv`` / ``glob`` / ``os``), no Tk/serial; the file
reads are all best-effort. See docs/records-schema.md for the column reference.

Headless tests: python -m unittest test_session_registry.
"""

from __future__ import annotations

import csv
import datetime as _dt
import glob
import io
import json
import os
import stat
from pathlib import Path
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from tmaze.core.cue_command import STIM_AM_NOISE, STIM_TONE
from tmaze.core.phase3.trial_sequence import HIGH, LOW
from tmaze.core.records import parse_commented_csv
from tmaze.core.records.rig_log import RigLog
from tmaze.core.session import (recording_layout, session_meta, session_notes,
                                settings_evidence, settings_used)

# Bump when the registry CSV column set / semantics change so an offline reader
# can branch on it (written as a leading `# schema_version=N` comment line, the
# same convention as daily_log.csv; docs/decisions/0076/0081).
# v2 (docs/decisions/0157): provenance header lines; `bundle` is root-relative
# and a `root` column is appended.
# v3 (docs/decisions/0160): `supp_water_ml` + `supp_access_min` inserted after
# the legacy free-text `supp_water` (the daily table's v4 split cells).
# v4 (docs/decisions/0188): `sync_method` + `sync_residual_ms` appended (each
# session's video<->firmware clock-fit status, from the LED-fit pipeline).
# v5 (docs/decisions/0235): `rig_notes_n`, `rig_bugs_n`, `rig_note_ids` - the
# rig-wide notes whose period overlaps the session, inserted before `bundle`.
# v6 (docs/decisions/0244): the session labels `session_mode`, `epoch`,
# `session_group`, `test`, inserted after the rig-note columns; bundles labelled
# `test` are left out of the registry.
# v7 (docs/decisions/0283): `high_tone_hz` / `low_tone_hz` replaced by
# `cue_set`, a word generated from the cues' values and described in the
# companion lookup table session_registry_cue_sets.csv.
# v8 (docs/decisions/0311): `history_flag` inserted after `test`. A recording
# continued mid-task counts only the trials and task water it did not share
# with an earlier recording of the same animal and day.
# v9 (docs/decisions/0312): `delivered_liquids`, `unknown_deliveries`,
# `uncertain_deliveries` after `history_flag`, read from the recording's
# delivery ledger, so the daily water calculation can say what it does not know.
# v10 (docs/decisions/0313): `earned_in_window` after the delivery columns - the
# summary's progression line (earned rewards in the saved benchmark window, the
# time observed and the saved benchmark; no verdict, ADR-0310). Blank = the
# procedure has no benchmark or the recording predates it.
SCHEMA_VERSION = 10

# The fixed (non-tag) columns of session_registry.csv, in output order. The
# per-tag wide columns (tag_<name>) are appended from the current vocabulary at
# render time. Rates/fractions stay 0..1 (a reader converts to % for humans);
# see docs/records-schema.md.
REGISTRY_COLUMNS: Tuple[str, ...] = (
    "session_id", "animal", "date", "start_iso", "duration_s",
    # husbandry (preferred from the bundle's animal_state, else a daily join)
    "husbandry_source", "weight_g", "baseline_g", "pct_baseline",
    "hours_since_water",
    # provenance-labelled water channels (never summed). `supp_water` is the
    # legacy free-text cell; `supp_water_ml` / `supp_access_min` are its v4
    # numeric split (docs/decisions/0160).
    "task_reward_ml", "manual_reward_ml", "supp_water", "supp_water_ml",
    "supp_access_min", "water_on", "water_off",
    # cued-task behaviour (from the summary's phase3_stats block)
    "trials_total", "completed", "correct", "incorrect",
    "accuracy_cum", "high_accuracy", "low_accuracy",
    "side_bias_left", "side_bias_right", "reward_rate", "seed",
    # the cues played (v7; docs/decisions/0283): a word such as `am_noise_32_2`,
    # described in session_registry_cue_sets.csv; HIGH (the fast rate under
    # AM noise) is left when high_tone_is_left is True.
    "cue_set", "high_tone_is_left",
    # excursions / compliance (locomotion block; ADR-0080 mapping)
    "total_excursions", "stem_choices", "nonstem_choices", "stem_compliance",
    # sticky session metadata (ADR-0079)
    "trainer", "stage", "stage_source", "reward_type",
    # cross-stream clock sync (v4; docs/decisions/0188). `sync_method` is
    # `led-fit` (a usable video<->firmware fit was produced), `failed` (fiducials
    # seen but no usable fit - actionable, flagged by records_check), or `host-t0`
    # (never fit / no LED fiducials in frame). `sync_residual_ms` is the fit's
    # residual spread (MAD, ms) when `led-fit`, else blank.
    "sync_method", "sync_residual_ms",
    # rig-wide notes in effect during the session (v5; docs/decisions/0235):
    # how many, how many were bugs (a bug in effect was not yet fixed - resolving
    # ends its period), and their ids joined by ";". Blank when the build had no
    # rig log.
    "rig_notes_n", "rig_bugs_n", "rig_note_ids",
    # session labels (v6; docs/decisions/0244), resolved: a bundle without them
    # reads phase3 / task / blank group. `test` is always False here - test
    # bundles are left out.
    "session_mode", "epoch", "session_group", "test",
    # why this row differs from its own summary (v8; docs/decisions/0311):
    # `repeats:<earlier id>:<n>` per earlier recording whose trials it repeated,
    # `unverified:<earlier id>` when that recording's counting can't be shown,
    # `;water_unknown` when the water is withheld. Blank = as recorded.
    "history_flag",
    # delivery evidence (v9; docs/decisions/0312), from task/deliveries_<id>.csv:
    # `delivered_liquids` = supported volume per liquid in mL
    # (`sucrose_10pct:0.140;water:0.070`), `unknown_deliveries` = sent valve
    # commands with no volume estimate (uncalibrated valve, R1/R3), and
    # `uncertain_deliveries` = writes that failed part-way (valve may have
    # opened). Blank = the bundle has no ledger (older recording); the summary's
    # manual counts then fill `unknown_deliveries`.
    "delivered_liquids", "unknown_deliveries", "uncertain_deliveries",
    # progression evidence (v10; docs/decisions/0313): what the session's own
    # summary says about the earned rewards in its saved benchmark window, as
    # one line. Never a verdict and never pooled across sessions.
    "earned_in_window",
    # why the delivery ledger on disk may be missing deliveries (v10;
    # docs/decisions/0313): `ledger_missing` (a recording made with the ledger
    # has none), `ledger_unreadable`, `ledger_unreadable_rows`,
    # `ledger_unfinished`, `ledger_write_failed` (a write failed during the
    # session), `ledger_behind_summary` (the summary counts more hand presses
    # than the ledger holds). Blank = nothing known to be missing.
    "delivery_check",
    # the prepared plan's frozen procedure name and this session's own changes
    # (edited settings; "probe off"), or "none" (v10; docs/decisions/0313).
    # Blank = no prepared plan (older recordings, Free).
    "procedure", "session_edits",
    # provenance: the bundle folder RELATIVE to its recordings root (v2; was an
    # absolute path in v1) + the root it was found under
    "bundle", "root",
)

# sync_method values (docs/decisions/0188).
SYNC_LED_FIT = "led-fit"
SYNC_FAILED = "failed"
SYNC_HOST_T0 = "host-t0"

TAGS_COLUMNS: Tuple[str, ...] = ("session_id", "tag", "count")

# The cue-set lookup table (docs/decisions/0283): one row per cue set, cue and
# parameter. Cue labels are the trial file's choice_cue values.
CUE_SET_COLUMNS: Tuple[str, ...] = ("cue_set", "cue", "stimulus", "parameter",
                                    "value")
# Each stimulus's parameter per cue, from the summary's `tones` block.
_CUE_PARAMETERS = {
    STIM_TONE: ("tone_hz", "high_tone_hz", "low_tone_hz"),
    STIM_AM_NOISE: ("rate_hz", "am_fast_hz", "am_slow_hz"),
}


# --------------------------------------------------------------- build meta
@dataclass
class BuildMeta:
    """What a registry build was made FROM, written as ``# key=value`` header
    lines (after ``# schema_version``) so the CSV describes itself
    (docs/decisions/0157).

    ``built_at`` is local ISO time; ``code_commit`` the code repo's short sha
    (or ``unknown``); ``roots`` the folders scanned, in scan order; ``inputs``
    maps an input name (``daily_log`` / ``note_tags`` / ``session_ignore``) to a
    short content hash, or ``absent`` when that file was not found. The shell
    gathers these; this class only formats/parses them.
    """
    built_at: str = ""
    code_commit: str = "unknown"
    roots: List[str] = field(default_factory=list)
    inputs: Dict[str, str] = field(default_factory=dict)

    def comment_lines(self) -> List[str]:
        lines = [f"# built_at={self.built_at}",
                 f"# code_commit={self.code_commit or 'unknown'}",
                 "# roots=" + json.dumps(list(self.roots))]
        for name in sorted(self.inputs):
            lines.append(f"# {name}_sha={self.inputs[name] or 'absent'}")
        return lines

    @classmethod
    def from_comments(cls, comments: Iterable[str]) -> "BuildMeta":
        """Parse the ``# key=value`` lines back (unknown keys ignored; a missing
        or malformed ``roots`` reads as [])."""
        meta = cls()
        for raw in comments:
            body = raw.lstrip("#").strip()
            if "=" not in body:
                continue
            key, val = body.split("=", 1)
            key, val = key.strip(), val.strip()
            if key == "built_at":
                meta.built_at = val
            elif key == "code_commit":
                meta.code_commit = val or "unknown"
            elif key == "roots":
                try:
                    parsed = json.loads(val)
                except ValueError:
                    parsed = []
                meta.roots = [str(r) for r in parsed] if isinstance(
                    parsed, list) else []
            elif key.endswith("_sha"):
                meta.inputs[key[:-4]] = val
        return meta


# --------------------------------------------------------------- shrink check
@dataclass
class ShrinkReport:
    """Result of :func:`shrink_check`: which session ids the new build would
    DROP relative to the previous one (``vanished``) and which it adds."""
    vanished: List[str] = field(default_factory=list)
    added: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True when nothing vanishes (growth or no change is always fine)."""
        return not self.vanished


def shrink_check(previous_ids: Iterable[str],
                 new_ids: Iterable[str]) -> ShrinkReport:
    """Compare two builds' session-id sets. A registry is a FULL rebuild, so a
    session missing from the new scan means its folder is gone or unreachable
    (an unmounted archive drive, a mistyped root) - almost never intended. The
    caller decides whether to refuse (docs/decisions/0157)."""
    prev = {s.strip() for s in previous_ids if s and s.strip()}
    new = {s.strip() for s in new_ids if s and s.strip()}
    return ShrinkReport(vanished=sorted(prev - new), added=sorted(new - prev))


def unindexed_sessions(scanned_ids: Iterable[str], registry_ids: Iterable[str],
                       ignore: Optional[Iterable[str]] = None) -> List[str]:
    """Session ids present on disk (``scanned_ids``) but absent from the
    registry (``registry_ids``), excluding the ignore-list - i.e. the bundles
    a rebuild would ADD. Feeds the Records Manager's "N bundles not yet
    indexed" staleness hint (docs/decisions/0158)."""
    have = {s.strip() for s in registry_ids if s and s.strip()}
    skip = {s.strip() for s in (ignore or ()) if s and s.strip()}
    return sorted({s.strip() for s in scanned_ids if s and s.strip()}
                  - have - skip)


def registry_ids(text: str) -> List[str]:
    """The ``session_id`` column of a rendered registry CSV (any schema
    version), in file order; [] for empty/malformed text."""
    try:
        parsed = parse_commented_csv(text)
    except ValueError:
        return []
    return [r.get("session_id", "") for r in parsed.rows if r.get("session_id")]


def registry_meta(text: str) -> Tuple[Optional[int], BuildMeta]:
    """(schema_version, BuildMeta) from a registry CSV's header comments."""
    try:
        parsed = parse_commented_csv(text)
    except ValueError:
        return None, BuildMeta()
    return parsed.schema_version, BuildMeta.from_comments(parsed.comments)


# --------------------------------------------------------------- file reads
def _read_json(path: Optional[str]) -> Optional[Dict[str, Any]]:
    """Parse a JSON object best-effort; None if absent/malformed/not an object."""
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            obj = json.load(fh)
    except (OSError, ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def _read_text(path: Optional[str]) -> str:
    """Read a text file best-effort; "" if absent/unreadable."""
    if not path:
        return ""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def _find_one(bundle_dir: str, subdir: str, pattern: str) -> Optional[str]:
    """The first path matching ``bundle_dir/subdir/pattern`` (sorted), or None."""
    matches = sorted(glob.glob(os.path.join(bundle_dir, subdir, pattern)))
    return matches[0] if matches else None


# --------------------------------------------------------------- discovery
START_FAILED = recording_layout.START_FAILED


def is_bundle(path: str) -> bool:
    """A manifest without an unfinished Start marker (ADRs 0049, 0297)."""
    if not os.path.isdir(path):
        return False
    name = os.path.basename(os.path.normpath(path))
    return (os.path.isfile(os.path.join(path, f"session_{name}.json"))
            and not recording_layout.start_not_confirmed_in(path))


def scan(root: str) -> List[str]:
    """Every session bundle directly under ``root`` (sorted by session_id).

    Best-effort: a missing/unreadable root yields []. Non-bundle entries (stray
    files, the registry CSVs themselves) are skipped by :func:`is_bundle`."""
    try:
        return scan_checked(root)
    except OSError:
        return []


def scan_checked(root: str) -> List[str]:
    """Like :func:`scan`, but raise if the root cannot be listed. Keep damaged
    bundles discoverable for audits; this inventory does not certify readability."""
    paths = (os.path.join(root, entry) for entry in sorted(os.listdir(root)))
    return [path for path in paths if is_bundle(path)]


def scan_with_problems(root: str, *, date: Optional[str] = None
                       ) -> Tuple[List[str], List[Tuple[str, str]]]:
    """``(readable bundles, problems)`` under ``root``, optionally for one ISO date:
    ``(session_id, why)`` for every folder named like a session that could not
    be read as one (unreachable, or no readable manifest). A failed Start and
    anything not named like a session are left out without a problem. Raises
    ``OSError`` when ``root`` cannot be listed (ADRs 0313, 0350)."""
    bundles: List[str] = []
    problems: List[Tuple[str, str]] = []
    for entry in sorted(os.listdir(root)):
        # A Stop-time day account must not open every manifest on the archive.
        entry_date = _animal_date_from_id(entry)[1]
        if date is not None and entry_date != date:
            continue
        path = os.path.join(root, entry)
        if is_bundle(path):
            manifest = f"session_{entry}.json"
            if _read_json(os.path.join(path, manifest)) is None:
                problems.append((entry, f"{manifest} cannot be read as a JSON object"))
            else:
                bundles.append(path)
            continue
        if entry_date is None:
            continue
        why = _unreadable_session(path, entry)
        if why:
            problems.append((entry, why))
    return bundles, problems


def _unreadable_session(path: str, session_id: str) -> str:
    """Why a folder named like a session is not one, or "" when it is
    deliberately not a session (a stray file, a failed Start)."""
    try:
        if not stat.S_ISDIR(os.stat(path).st_mode):
            return ""
        names = os.listdir(path)
    except OSError as exc:
        return f"folder could not be opened ({type(exc).__name__})"
    if recording_layout.start_not_confirmed_in(path):
        return ""
    manifest = f"session_{session_id}.json"
    if manifest not in names:
        return f"{manifest} is missing"
    return f"{manifest} could not be opened"


def scan_roots_with_root(roots: Iterable[str], *, readable_only: bool = False
                         ) -> List[Tuple[str, str]]:
    """Every session bundle across several recordings roots as ``(root,
    bundle_dir)`` pairs, de-duplicated by session_id (the bundle folder name)
    with the FIRST eligible root winning. Reports use ``readable_only``
    to match the day account: reject unreadable manifests before claiming
    an ID. Raw inventory for audits still sees damaged folders (ADR-0350).

    A recordings history split across drives (the rig's disk plus one or more
    archive locations; docs/decisions/0113) is scanned as one. A session that
    momentarily exists in two roots - e.g. mid-copy while being archived - is
    counted once, keeping the copy in the earliest-listed root so an incomplete
    destination copy can't shadow the source. Order within a root is preserved
    (sorted by session_id); across roots, the first root's bundles come first."""
    out: List[Tuple[str, str]] = []
    seen: set = set()
    for root in roots:
        try:
            bundles = scan_with_problems(root)[0] if readable_only else scan_checked(root)
        except OSError:
            continue  # Best effort across roots, as in scan().
        for bundle in bundles:
            sid = _session_id_of(bundle)
            if sid in seen:
                continue
            seen.add(sid)
            out.append((root, bundle))
    return out


def scan_roots(roots: Iterable[str]) -> List[str]:
    """:func:`scan_roots_with_root` without the root: just the bundle paths."""
    return [b for _root, b in scan_roots_with_root(roots)]


def bundle_path(row: Dict[str, Any]) -> str:
    """The bundle folder's full path from a registry row: ``root`` joined with
    the root-relative ``bundle`` (v2), or ``bundle`` as-is when it is already
    absolute / no ``root`` is present (v1 files). "" when the row has none."""
    bundle = str(row.get("bundle") or "").strip()
    root = str(row.get("root") or "").strip()
    if not bundle:
        return ""
    if root and not os.path.isabs(bundle):
        return os.path.normpath(os.path.join(root, bundle))
    return bundle


def changed_copies(rows: Iterable[Dict[str, Any]], selected: Dict[str, str]) -> set[str]:
    """An ID alone cannot vouch for totals from a different recording copy."""
    changed = set()
    for row in rows:
        sid = str(row.get("session_id") or "").strip()
        saved = bundle_path(row)
        if sid in selected and saved and (
                os.path.normcase(os.path.abspath(saved)) !=
                os.path.normcase(os.path.abspath(selected[sid]))):
            changed.add(sid)
    return changed


# --------------------------------------------------------------- one bundle
def _session_id_of(bundle_dir: str) -> str:
    return os.path.basename(os.path.normpath(bundle_dir))


def _animal_date_from_id(session_id: str) -> Tuple[Optional[str], Optional[str]]:
    """Parse ``<animal>_<YYYYMMDD>_<HHMMSS>`` into (animal, ISO date), or
    (None, None) if it doesn't match (the animal may itself contain ``_``)."""
    parts = session_id.rsplit("_", 2)
    if len(parts) == 3 and len(parts[1]) == 8 and parts[1].isdigit():
        ymd = parts[1]
        return parts[0], f"{ymd[0:4]}-{ymd[4:6]}-{ymd[6:8]}"
    return None, None


def _ml_from_ul(ul: Any) -> Optional[float]:
    """Microliters -> milliliters (rounded), or None when absent."""
    try:
        return round(float(ul) / 1000.0, 3)
    except (TypeError, ValueError):
        return None


def bundle_row(bundle_dir: str, daily: Optional[Any] = None,
               root: Optional[str] = None) -> Tuple[Dict[str, Any], Dict[str, int]]:
    """Fold one bundle into (base-column dict, per-tag count dict).

    ``daily`` is an optional ``daily_log.DailyLog`` used only as the fallback join
    for older bundles without ``animal_state.json`` (and always for the
    post-session ``supp_water``). ``root`` is the recordings root the bundle was
    found under: when given, ``bundle`` is written RELATIVE to it and ``root``
    holds its absolute path (v2); without it ``bundle`` is the absolute path and
    ``root`` blank. Every read is best-effort; missing inputs leave the
    corresponding columns blank."""
    session_id = _session_id_of(bundle_dir)
    summary = _read_json(_find_one(bundle_dir, "summary",
                                   "session_summary_*.json")) or {}
    astate = _read_json(os.path.join(bundle_dir, "config", "animal_state.json"))
    meta = _read_json(os.path.join(bundle_dir, "config",
                                   "session_meta.json")) or {}
    notes_text = _read_text(_find_one(bundle_dir, "summary", "notes_*.jsonl"))
    manifest = _read_json(os.path.join(bundle_dir, f"session_{session_id}.json")) or {}

    id_animal, id_date = _animal_date_from_id(session_id)
    # What Start wrote comes first; a summary never relabels a session (0311).
    animal = ((astate or {}).get("animal") or manifest.get("animal") or id_animal
              or summary.get("animal") or "")
    date = (astate or {}).get("date") or id_date or ""

    row_daily = None
    if daily is not None and animal and date:
        try:
            row_daily = daily.for_date(animal, date)
        except Exception:
            row_daily = None

    row: Dict[str, Any] = {c: None for c in REGISTRY_COLUMNS}
    row["session_id"] = session_id
    row["animal"] = animal
    row["date"] = date
    if root:
        row["root"] = os.path.abspath(root)
        row["bundle"] = os.path.relpath(os.path.abspath(bundle_dir), row["root"])
    else:
        row["root"] = None
        row["bundle"] = os.path.abspath(bundle_dir)

    t0 = summary.get("t0") or {}
    row["start_iso"] = t0.get("iso")
    row["duration_s"] = summary.get("duration_s")

    _fill_husbandry(row, astate, row_daily)

    # Four water channels (never summed).
    est = summary.get("estimated_water") or {}
    man = summary.get("manual_water") or {}
    row["task_reward_ml"] = _ml_from_ul(est.get("ul"))
    row["manual_reward_ml"] = _ml_from_ul(man.get("ul"))
    row["supp_water"] = (row_daily or {}).get("supp_water") or None
    row["supp_water_ml"] = (row_daily or {}).get("supp_water_ml") or None
    row["supp_access_min"] = (row_daily or {}).get("supp_access_min") or None

    _fill_cued(row, summary)
    _fill_locomotion(row, summary.get("locomotion") or {})
    _fill_sync(row, bundle_dir)

    row["trainer"] = meta.get("trainer")
    row["stage"] = meta.get("stage")
    row["stage_source"] = meta.get("stage_source")
    row["reward_type"] = meta.get("reward_type")

    tags = bundle_tags(bundle_dir, meta=meta)
    row["session_mode"] = tags.session_mode
    # Never publish a conflicting liquid as fact. A damaged prepared
    # recording stays in the registry; the audit explains the blank (0293).
    folder = Path(bundle_dir)
    record = _read_json(str(folder / "config" / settings_used.FILE_NAME))
    if isinstance(record, dict) and record.get("schema_version") == settings_used.PLAN_VERSION:
        try:
            evidence = settings_evidence.read_evidence(
                folder, tags.session_mode, settings_evidence.read_snapshot(folder))
            row["reward_type"] = evidence.effective["protocol"]["reward_liquid"]
        except (ValueError, OSError, KeyError, TypeError):
            row["reward_type"] = None
    row["epoch"] = tags.epoch
    row["session_group"] = tags.session_group
    row["test"] = tags.test
    _fill_deliveries(row, bundle_dir, summary, notes_text)
    row["earned_in_window"] = _progression_line(summary)
    row["procedure"], row["session_edits"] = _plan_lines(record)

    return row, _tally_tags(notes_text)


def _plan_lines(record: Any) -> Tuple[Optional[str], Optional[str]]:
    """``(procedure, session_edits)`` from a prepared plan record
    (docs/decisions/0292, 0313): the frozen procedure name, and what the
    operator changed for this session only - each edited setting, and the
    probe switched off - or "none". Both None when the recording has no
    prepared plan (older, or Free)."""
    if not (isinstance(record, dict)
            and record.get("schema_version") == settings_used.PLAN_VERSION):
        return None, None
    procedure = str(record.get("procedure") or "").strip() or None
    edits = record.get("edits")
    if not isinstance(edits, dict):
        return procedure, "unreadable edits in the settings record"
    parts = [f"{k}={v}" for k, v in sorted(edits.items())]
    schedule = record.get("initial_schedule")
    if isinstance(schedule, dict) and schedule.get("probe_enabled") is False:
        parts.append("probe off")
    return procedure, "; ".join(parts) or "none"


def _progression_line(summary: Dict[str, Any]) -> Optional[str]:
    """The summary's progression line (docs/decisions/0310), or None when the
    summary has none or it cannot be read. Read from the saved block, never
    recomputed from the ledger."""
    from tmaze.core.reward import progression
    block = summary.get("progression")
    if not isinstance(block, dict):
        return None
    try:
        return progression.text(block) or None
    except (KeyError, TypeError, ValueError):
        return "unreadable progression block"


def _fill_deliveries(row: Dict[str, Any], bundle_dir: str,
                     summary: Dict[str, Any], notes_text: str = "") -> None:
    """The delivery-evidence columns (docs/decisions/0312). A bundle without a
    readable ledger leaves liquids/uncertain blank; its unknown count then
    comes from the summary's manual presses with no volume (summary v16).
    ``delivery_check`` (docs/decisions/0313) says when the ledger on disk
    cannot be trusted to hold every delivery; a ledger that exists but cannot
    be read is flagged, never read as empty."""
    from tmaze.core.reward import delivery_check, reward_accounting
    path = _find_one(bundle_dir, "task", "deliveries_*.csv")
    rows, problem = delivery_check.read_ledger(path)
    account = reward_accounting.account(rows) if rows is not None else None
    row["delivery_check"] = ";".join(delivery_check.problems(
        summary, path, rows, problem, notes_text)) or None
    if account is not None:
        by_liquid: Dict[str, float] = {}
        for source in (account.task, account.manual):
            for (_port, liquid), ul in source.supported_ul_by_liquid.items():
                by_liquid[liquid] = by_liquid.get(liquid, 0.0) + ul
        row["delivered_liquids"] = ";".join(
            f"{k}:{v / 1000.0:.3f}" for k, v in sorted(by_liquid.items())) or None
        both = account.combined
        row["unknown_deliveries"] = both.unknown_volume
        row["uncertain_deliveries"] = both.uncertain
        return
    man = summary.get("manual_water") or {}
    counts = [man.get(k) for k in ("unknown_pulses", "other_valve_pulses")]
    counts = [n for n in counts if isinstance(n, int) and not isinstance(n, bool)]
    if counts:
        row["unknown_deliveries"] = sum(counts)


def bundle_tags(bundle_dir: str,
                meta: Optional[Dict[str, Any]] = None) -> session_meta.SessionTags:
    """The session labels of one bundle (docs/decisions/0244), from its manifest
    and ``config/session_meta.json`` (pass ``meta`` when already read). Missing
    or unreadable files give the Cohort 1 meaning (phase3, task, not a test)."""
    sid = _session_id_of(bundle_dir)
    manifest = _read_json(os.path.join(bundle_dir, f"session_{sid}.json"))
    if meta is None:
        meta = _read_json(os.path.join(bundle_dir, "config", "session_meta.json"))
    return session_meta.resolve_tags(manifest, meta)


def _fill_husbandry(row: Dict[str, Any], astate: Optional[Dict[str, Any]],
                    row_daily: Optional[Dict[str, str]]) -> None:
    """Prefer the bundle's frozen animal_state; else the daily-table join; else
    leave blank. ``supp_water`` is filled separately (it is post-session)."""
    if astate:
        row["husbandry_source"] = astate.get("source") or "bundle"
        row["weight_g"] = astate.get("pre_session_weight_g")
        row["baseline_g"] = astate.get("baseline_g")
        row["pct_baseline"] = astate.get("pct_baseline")
        row["hours_since_water"] = astate.get("hours_since_water")
        # Water span: the frozen value, backfilled from the daily row if the
        # bundle didn't capture it (start_dialog/manual sources).
        row["water_on"] = astate.get("last_water_on") or (
            (row_daily or {}).get("water_on") or None)
        row["water_off"] = astate.get("last_water_off") or (
            (row_daily or {}).get("water_off") or None)
    elif row_daily:
        row["husbandry_source"] = "daily_table_join"
        row["weight_g"] = row_daily.get("weight_g") or None
        row["baseline_g"] = row_daily.get("baseline_g") or None
        row["pct_baseline"] = row_daily.get("pct_baseline") or None
        row["water_on"] = row_daily.get("water_on") or None
        row["water_off"] = row_daily.get("water_off") or None
    else:
        row["husbandry_source"] = "none"


def _cue_value_text(value: float) -> str:
    """A cue value as written in a cue-set word: 32.0 -> "32", 2.5 -> "2.5"."""
    return f"{value:g}"


def cue_set_of(tones: Dict[str, Any]
               ) -> Optional[Tuple[str, List[Tuple[str, str, str, float]]]]:
    """The cue set a session played, from its summary's ``tones`` block:
    ``(word, [(cue, stimulus, parameter, value), ...])``, the word built from
    the values (``tone_8000_4000``, ``am_noise_32_2``) so the same sounds always get
    the same word (docs/decisions/0283). A summary without ``cue_stimulus``
    predates AM noise and played tones. None when no cue was recorded (a
    shaping session) or a value is missing or not a number."""
    if not tones:
        return None
    stimulus = tones.get("cue_stimulus") or STIM_TONE
    if stimulus not in _CUE_PARAMETERS:
        return None
    parameter, high_key, low_key = _CUE_PARAMETERS[stimulus]
    try:
        high = float(tones[high_key])
        low = float(tones[low_key])
    except (KeyError, TypeError, ValueError):
        return None
    word = "_".join([stimulus, _cue_value_text(high), _cue_value_text(low)])
    return word, [(HIGH, stimulus, parameter, high),
                  (LOW, stimulus, parameter, low)]


def cue_set_rows(rows: List[Dict[str, Any]]
                 ) -> List[Tuple[str, str, str, str, float]]:
    """The lookup table's rows: each cue set the registry ``rows`` use, once,
    sorted by word, its cues in order."""
    sets: Dict[str, List[Tuple[str, str, str, float]]] = {}
    for row in rows:
        word = row.get("cue_set")
        if word and word not in sets:
            sets[word] = row.get("_cue_set") or []
    return [(word, *cue) for word in sorted(sets) for cue in sets[word]]


def _fill_cued(row: Dict[str, Any], summary: Dict[str, Any]) -> None:
    """Cued-task columns from the summary's phase3_stats block (verbatim)."""
    cued = summary.get("cued_task")
    row["seed"] = summary.get("seed")
    tones = summary.get("tones") or {}
    cue_set = cue_set_of(tones)
    if cue_set is not None:
        row["cue_set"], row["_cue_set"] = cue_set
    row["high_tone_is_left"] = tones.get("high_tone_is_left")
    if not cued:
        return
    row["trials_total"] = cued.get("total")
    row["completed"] = cued.get("completed")
    row["correct"] = cued.get("correct")
    row["incorrect"] = cued.get("incorrect")
    row["accuracy_cum"] = cued.get("accuracy_cum")
    row["high_accuracy"] = cued.get("high_accuracy")
    row["low_accuracy"] = cued.get("low_accuracy")
    row["reward_rate"] = cued.get("reward_rate")
    lr = cued.get("lr_bias")
    if isinstance(lr, (list, tuple)) and len(lr) == 2:
        row["side_bias_left"], row["side_bias_right"] = lr[0], lr[1]


def _fill_locomotion(row: Dict[str, Any], loco: Dict[str, Any]) -> None:
    """Excursion/compliance columns from the locomotion block (ADR-0080 mapping:
    total_choices -> total_excursions, compliance_cum -> stem_compliance)."""
    row["total_excursions"] = loco.get("total_choices")
    row["stem_choices"] = loco.get("stem_choices")
    row["nonstem_choices"] = loco.get("nonstem_choices")
    row["stem_compliance"] = loco.get("compliance_cum")


def _fill_sync(row: Dict[str, Any], bundle_dir: str) -> None:
    """Cross-stream clock-sync columns from the bundle's LED clock-fit artifact
    (``sync/clock_fit_<id>.json``; docs/decisions/0188). Derived from the fit's
    OWN numbers (not the manifest's ``fiducial.method``, which older bundles
    flipped to led-fit even on a failed fit): a present fit with the OK verdict is
    ``led-fit`` (residual = its MAD in ms); a present-but-unusable fit is
    ``failed``; no clock-fit file at all is ``host-t0``. All reads best-effort."""
    row["sync_method"] = SYNC_HOST_T0
    fit_doc = _read_json(_find_one(bundle_dir, "sync", "clock_fit_*.json"))
    if not fit_doc:
        return
    fit = fit_doc.get("fit")
    if isinstance(fit, dict) and fit_doc.get("verdict") == "ok":
        row["sync_method"] = SYNC_LED_FIT
        resid = fit.get("residual_ms")
        if isinstance(resid, dict):
            row["sync_residual_ms"] = resid.get("mad_ms")
    else:
        row["sync_method"] = SYNC_FAILED


def _session_end_iso(row: Dict[str, Any]) -> Optional[str]:
    """``start_iso`` + ``duration_s`` as an ISO string, or None if either is
    missing or unreadable."""
    start, dur = row.get("start_iso"), row.get("duration_s")
    if not start or dur in (None, ""):
        return None
    try:
        t = _dt.datetime.fromisoformat(str(start))
        return (t + _dt.timedelta(seconds=float(dur))).isoformat()
    except (TypeError, ValueError):
        return None


def _fill_rig_notes(row: Dict[str, Any], rig_notes: RigLog) -> None:
    """The rig-wide notes whose period overlaps this session and that cover its
    rat (docs/decisions/0235). A session without a start time gets zero."""
    start = row.get("start_iso")
    hits = (rig_notes.for_session(str(start), _session_end_iso(row),
                                  row.get("animal") or None)
            if start else [])
    row["rig_notes_n"] = len(hits)
    row["rig_bugs_n"] = sum(1 for n in hits if n.is_bug())
    row["rig_note_ids"] = ";".join(n.id for n in hits)


def _tally_tags(notes_text: str) -> Dict[str, int]:
    """Per-tag totals for a session's notes JSONL (sums each tagged entry's
    ``count`` so a counter tag reads as its running total; ADR-0074)."""
    counts: Dict[str, int] = {}
    log = session_notes.parse_jsonl(notes_text or "")
    for e in log.entries():
        if e.tag:
            counts[e.tag] = counts.get(e.tag, 0) + int(e.count or 1)
    return counts


# --------------------------------------------------------------- build all
def build(root: Union[str, Iterable[str]], daily: Optional[Any] = None,
          ignore: Optional[Any] = None,
          rig_notes: Optional[RigLog] = None) -> Tuple[
        List[Dict[str, Any]], List[Tuple[str, str, int]]]:
    """Full idempotent rebuild: every bundle under ``root`` -> (registry rows,
    tidy tag rows). Each registry row carries its per-tag counts under the
    private ``_tags`` key so the renderer can project the current vocabulary into
    wide columns; the tidy rows are the churn-proof source of truth.

    ``root`` is either one recordings root or a sequence of them (primary +
    archives; docs/decisions/0113). Multiple roots are merged and de-duplicated
    by session_id using the first readable manifest in root order (ADR-0350).

    ``ignore`` is an optional collection of session ids to SKIP (non-real
    sessions kept on disk; the ``session_ignore`` core, ADR-0097): those bundles
    produce no registry row and no tag rows, so the whole downstream pipeline
    (View sheets, Records Manager list) drops them without deleting anything.
    Bundles labelled ``test`` (docs/decisions/0244) are skipped the same way.

    ``rig_notes`` is the rig-wide notes log (``rig_log``, docs/decisions/0235);
    when given, each row's ``rig_*`` columns list the notes in effect during
    that session, else they stay blank."""
    roots = [root] if isinstance(root, str) else list(root)
    skip = set(ignore or ())
    rows: List[Dict[str, Any]] = []
    tag_rows: List[Tuple[str, str, int]] = []
    for found_root, bundle in scan_roots_with_root(roots, readable_only=True):
        if _session_id_of(bundle) in skip:
            continue
        row, counts = bundle_row(bundle, daily=daily, root=found_root)
        if row.get("test") is True:
            continue
        if rig_notes is not None:
            _fill_rig_notes(row, rig_notes)
        row["_tags"] = counts
        rows.append(row)
        for tag in sorted(counts):
            tag_rows.append((row["session_id"], tag, counts[tag]))
    _count_repeats_once(rows)
    return rows, tag_rows


# --------------------------------------------------------------- repeated trials
def _trial_key(record: Dict[str, Any]) -> Optional[Tuple[str, str]]:
    """(trial number, start stamp) of a played row; None when either is blank."""
    n = str(record.get("trial") or "").strip()
    start = str(record.get("trial_start_iso") or "").strip()
    if not n or not start or not str(record.get("outcome") or "").strip():
        return None
    return n, start


def _trial_text(row: Dict[str, Any]) -> str:
    sid = row["session_id"]
    return _read_text(os.path.join(bundle_path(row), "task", f"phase3_{sid}.csv"))


def _own_ul(water: Dict[str, Any], repeated_pulses: int) -> Optional[float]:
    """The summary's task water less ``repeated_pulses``, as the kept share of
    its pulses (the stored total is rounded, so subtracting a nominal per-pulse
    volume can go below zero). None when pulses of several widths make the
    share meaningless or the counts disagree."""
    try:
        ul = float(water["ul"])
        if repeated_pulses == 0:
            return ul
        pulses = int(water["pulses"])
    except (TypeError, ValueError, KeyError):
        return None
    if len(water.get("by_ms") or {}) > 1 or pulses <= 0 or repeated_pulses > pulses:
        return None
    return ul * (pulses - repeated_pulses) / pulses


def _instant(iso: Any) -> Optional[_dt.datetime]:
    """A stamp as local wall time; both naive and offset stamps are local."""
    try:
        return _dt.datetime.fromisoformat(str(iso).strip()).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def _pulses_of(records: Iterable[dict]) -> int:
    return sum((1 if str(r.get("rewarded") or "").strip() == "1" else 0)
               + (_int_cell(r.get("topups")) or 0) for r in records)


def _summary_of(row: Dict[str, Any]) -> Dict[str, Any]:
    return _read_json(_find_one(bundle_path(row), "summary",
                                "session_summary_*.json")) or {}


def _counted_by_summary(row: Dict[str, Any], records: List[dict],
                        keys: List[Optional[Tuple[str, str]]]
                        ) -> Optional[set]:
    """Keys of the rows this recording's summary counted: those scored by its
    end. Empty when it has no cued summary (it counted nothing). None when
    that cannot be shown: no end time, or the rows scored by then disagree
    with the summary's completed trials or task pulses. The old rig kept
    writing the table into a stopped recording's file until the next Start,
    so its file can hold rows its summary never saw."""
    summary = _summary_of(row)
    cued = summary.get("cued_task")
    if not isinstance(cued, dict):
        return set()
    manifest = _read_json(os.path.join(bundle_path(row),
                                       f"session_{row['session_id']}.json")) or {}
    end = (_instant((manifest.get("t_end") or {}).get("iso"))
           or _instant(_session_end_iso(row)))
    if end is None:
        return None
    by_end = []
    for r, k in zip(records, keys):
        scored = _instant(r.get("choice_time_iso") or r.get("trial_end_iso"))
        if k is not None and scored is not None and scored <= end:
            by_end.append((r, k))
    scored_live = sum(1 for r, _k in by_end
                      if str(r.get("superseded") or "").strip() != "1"
                      and str(r.get("outcome") or "").strip() in ("CORRECT", "INCORRECT"))
    pulses = (summary.get("estimated_water") or {}).get("pulses")
    if scored_live != _int_cell(cued.get("completed")) or (
            pulses is not None and _pulses_of(r for r, _k in by_end) != _int_cell(pulses)):
        return None
    return {k for _r, k in by_end}


def _count_repeats_once(rows: List[Dict[str, Any]]) -> None:
    """A recording continued mid-task carries the earlier recording's trial
    rows (ADR-0198) and its summary counts them again. Within one animal and
    day, a trial row counts in the earliest recording whose summary provably
    counted it; later rows report their own counts and water and say so in
    ``history_flag``. A row held by an earlier recording whose counting can't
    be shown stays counted and is flagged ``unverified``, its water withheld.
    A pre-Start row found in no earlier recording stays counted: its water was
    delivered (docs/decisions/0311)."""
    days: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for row in rows:
        if row.get("animal") and row.get("date"):
            days.setdefault((str(row["animal"]), str(row["date"])), []).append(row)
    for day in days.values():
        credited: Dict[Tuple[str, str], str] = {}
        doubtful_holder: Dict[Tuple[str, str], str] = {}
        for row in sorted(day, key=lambda r: r["session_id"].rsplit("_", 2)[-2:]):
            text = _trial_text(row)
            if not text:
                continue
            try:
                records = parse_commented_csv(text).rows
            except ValueError:
                continue
            keys = [_trial_key(r) for r in records]
            repeated = {k: credited[k] for k in keys if k in credited}
            doubtful = sorted({doubtful_holder[k] for k in keys
                               if k not in credited and k in doubtful_holder})
            counted = _counted_by_summary(row, records, keys)
            for k in keys:
                if k is None or k in credited:
                    continue
                if counted is None:
                    doubtful_holder.setdefault(k, row["session_id"])
                elif k in counted:
                    credited[k] = row["session_id"]
            if repeated and counted is None:
                doubtful.append(row["session_id"])
            if repeated or doubtful:
                _own_counts(row, text, [r for r, k in zip(records, keys)
                                        if k in repeated], repeated, doubtful, counted)


def _own_counts(row: Dict[str, Any], text: str, repeated_records: List[dict],
                repeated: Dict[Tuple[str, str], str], doubtful: List[str],
                counted: Optional[set]) -> None:
    """Rewrite the row's cued and task-water cells to the rows it alone
    counted: its summary's rows (when known) less those credited earlier."""
    from tmaze.core.phase3 import phase3_log_reader, phase3_stats  # imports this module

    summary = _summary_of(row)
    by_source: Dict[str, int] = {}
    for sid in repeated.values():
        by_source[sid] = by_source.get(sid, 0) + 1
    flags = [f"repeats:{sid}:{n}" for sid, n in sorted(by_source.items())]
    flags += [f"unverified:{sid}" for sid in doubtful]

    def own_row(r) -> bool:
        key = (str(r.trial), str(r.trial_start_iso or ""))
        if key in repeated:
            return False
        return counted is None or not r.outcome or key in counted

    snapshot, _cfg = phase3_log_reader.parse_csv_text(text)
    own = tuple(r for r in snapshot.rows if own_row(r))
    stats = phase3_stats.compute(replace(snapshot, rows=own, current_index=len(own),
                                         total=len(own)))
    cued = {k: v for k, v in vars(stats).items() if k != "total"}
    _fill_cued(row, {"cued_task": dict(cued, total=row.get("trials_total")),
                     "seed": row.get("seed"), "tones": summary.get("tones") or {}})

    ul = None if doubtful else _own_ul(summary.get("estimated_water") or {},
                                       _pulses_of(repeated_records))
    if ul is None:
        row["task_reward_ml"] = None
        flags.append("water_unknown")
    else:
        row["task_reward_ml"] = _ml_from_ul(ul)
    row["history_flag"] = ";".join(flags)


def _int_cell(v: Any) -> Optional[int]:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------- rendering
def _fmt(v: Any) -> Any:
    """CSV cell value: None -> "" (blank), everything else as-is."""
    return "" if v is None else v


def render_registry_csv(rows: List[Dict[str, Any]],
                        tag_names: Optional[Sequence[str]] = None,
                        meta: Optional[BuildMeta] = None) -> str:
    """Render ``session_registry.csv`` text: a ``# schema_version`` comment line,
    the provenance ``# key=value`` lines from ``meta`` (when given), the fixed
    columns + one ``tag_<name>`` column per current-vocabulary tag (0 when the
    session has none), then one row per session."""
    names = list(tag_names or [])
    tag_cols = [f"tag_{n}" for n in names]
    buf = io.StringIO()
    buf.write(f"# schema_version={SCHEMA_VERSION}\n")
    if meta is not None:
        for line in meta.comment_lines():
            buf.write(line + "\n")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(list(REGISTRY_COLUMNS) + tag_cols)
    for row in rows:
        counts = row.get("_tags") or {}
        base = [_fmt(row.get(c)) for c in REGISTRY_COLUMNS]
        wide = [int(counts.get(n, 0)) for n in names]
        writer.writerow(base + wide)
    return buf.getvalue()


def render_tags_csv(tag_rows: List[Tuple[str, str, int]]) -> str:
    """Render the tidy long ``session_registry_tags.csv`` (``session_id, tag,
    count``) behind a ``# schema_version`` comment line."""
    buf = io.StringIO()
    buf.write(f"# schema_version={SCHEMA_VERSION}\n")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(list(TAGS_COLUMNS))
    for session_id, tag, count in tag_rows:
        writer.writerow([session_id, tag, int(count)])
    return buf.getvalue()


def render_cue_sets_csv(cue_rows: List[Tuple[str, str, str, str, float]]
                        ) -> str:
    """Render the lookup table ``session_registry_cue_sets.csv`` (``cue_set,
    cue, stimulus, parameter, value``) behind a ``# schema_version`` comment
    line (docs/decisions/0283)."""
    buf = io.StringIO()
    buf.write(f"# schema_version={SCHEMA_VERSION}\n")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(list(CUE_SET_COLUMNS))
    for word, cue, stimulus, parameter, value in cue_rows:
        writer.writerow([word, cue, stimulus, parameter,
                         _cue_value_text(value)])
    return buf.getvalue()
