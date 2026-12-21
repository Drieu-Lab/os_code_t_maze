"""
records_manager.py - desktop GUI for the animal/session records (thin shell).

One window to keep the lab's *records* without hand-editing CSVs or workbooks:

- **Daily entry** - add/edit a daily husbandry row (weight, baseline, auto
  % baseline with a below-threshold flag, water on/off, supplemental water, notes). Saving
  upserts the row into ``daily_log.csv`` (the source of truth) by
  ``(animal_id, date)`` - it never rewrites the whole file, so a row another
  surface added survives.
- **Sessions** - browse the recorded sessions (from ``session_registry.csv``),
  read each one's metrics + rendered summary, and type the qualitative "common
  procedures" + notes for it; saving upserts ``session_annotations.csv`` by
  ``session_id`` (ADR-0089).
- **Roster** - add/remove rats and edit their aliases, date of birth
  (ADR-0161), per-animal cue->side mapping (``high_tone_is_left``, a
  tri-state left/right/default; ADR-0186), and water budget (an explicit
  ``reward_ul`` that pins the reward magnitude, plus ``daily_water_ml`` - the
  target the Stop summary measures earned water against and the rig derives
  the reward from when no explicit uL is set; ADR-0191); saving validates and
  writes ``animals.json`` (the identity source of truth).
- **Dashboard** - a read-only welfare view: a compact per-rat status strip
  (% baseline today + below-threshold flag + grams-to-threshold deficit; a
  not-logged/not-weighed alarm; water intake by source) above a single combined
  14-day % baseline trend chart that overlays every rat (per-rat show/hide
  toggles, one shared threshold line). The threshold is
  ``dashboard.BELOW_THRESHOLD`` (80%, RA26A102; ADR-0207).
  The optional water-mL overlay draws only when exactly one rat is soloed. Signals
  come from the pure ``dashboard`` core.

Two one-click actions tie the CSV sources of truth to the human-readable
artifacts, both non-destructive (the plan's reversible dual-surface model,
ADR-0085):

- **Generate files** - rebuild the session registry (in-process) then the two
  workbooks (``daily_log.xlsx`` regenerated as a CSV mirror, ``session_training_log.xlsx``)
  by running the resources-repo builders.
- **Import from Excel** - fold hand-edits made directly in the workbooks back into
  the CSVs (``build_daily_log.py --export``, ``build_session_training_log.py
  --import-annotations``), so the Excel files stay a working fallback for
  remote/no-GUI record-keeping.
- **Operator + change log** (ADR-0155) - the toolbar's Operator dropdown (from
  the tracked ``host/operators.json``) must be set before any save/import, and
  every write appends who-changed-which-cell lines to the append-only
  ``records/animal/records_changes.csv`` beside the records files.

This module is the SHELL: all data logic is in the pure cores
(``tmaze.core.records.daily_log / session_annotations / animals / dashboard``);
here we only render Tk widgets, run the builders (subprocess / in-process), and
degrade gracefully when the sibling resources repo isn't present.

Run (conda env drieu_t_maze):
    python -m tmaze.ui.records_manager
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from tmaze.core.records import (
    RecordsFileError,
    animals,
    dashboard,
    daily_log,
    daily_water,
    file_mtime,
    identity_corrections,
    operators,
    read_commented_csv,
    records_audit,
    records_audit_ack,
    records_changelog,
    records_edits,
    records_git,
    session_annotations,
    session_ignore,
    today_water,
)
from tmaze.core.records.write_guard import records_write
from tmaze.core.phase3 import cued_presets
from tmaze.core.session import session_detail, session_registry
from tmaze import paths
from tmaze.paths import (
    archives_env_override,
    host_dir,
    phase3_recordings_archives,
    phase3_recordings_root,
    phase3_recordings_roots,
    read_recordings_roots_config,
    recordings_roots_config_path,
    scan_primary_root,
    write_recordings_roots_config,
)
from tmaze.tools import build_session_registry
from tmaze.ui.records_daily_tab import (FIELD_LABELS, METHOD_CHOICES, NOT_REREAD,
                                        SCHEDULE_CHOICES, DailyEntryMixin)
from tmaze.ui.records_data_tab import DataManagementTab
from tmaze.ui.rig_log_tab import RigLogTab

_BUILDER_TIMEOUT_S = 180

# Fitting every un-fit bundle's video<->firmware clocks (sync_fit --all) decodes
# LEDs out of each session's video, so a whole-history pass can be minutes; give
# it a generous ceiling before we call the subprocess hung (docs/decisions/0188).
_FIT_ALL_TIMEOUT_S = 3600
_DLC_STATUS_MS = 5 * 60 * 1000
# The progress line only reads the newest log tails on Z:, so it can run often.
_DLC_PROGRESS_MS = 10 * 1000

# How often the UI thread checks the background-result queue (ms). 100 ms is
# imperceptible to the operator but keeps the poll loop cheap (docs/decisions/0163).
_ASYNC_POLL_MS = 100

# How often to check whether the records files changed on disk under us (ms). A
# few seconds is responsive enough to catch an Excel build / hand edit without
# stat-ing the files busily.
_FILE_WATCH_MS = 4000

# A small starter vocabulary of common per-session procedures for the Sessions
# annotation checklist (Phase B). Ticking one adds it as a line in the free-text
# "Common procedures" box; the operator can still type anything else. This is a
# stub the lab can refine (e.g. to match the ACUC protocol's procedure names).
_COMMON_PROCEDURES = (
    "Water restriction",
    "Weighed",
    "Handling / habituation",
    "Behavior training",
    "Recording",
    "Surgery / implant",
    "Health check",
    "Supplemental water",
)

# Small GUI-pref file (machine-local, so git-ignored): the chosen operator, the
# Sessions-tab column set, the dashboard span, the Excel sync checksums. The
# recordings folders used to live here too; since docs/decisions/0156 they are
# PROJECT config in the tracked host/recordings_roots.json (read through
# tmaze.paths), and any old pref keys are migrated there once at startup.
_PREFS_PATH = os.path.join(str(host_dir()), "records_manager.json")
_LEGACY_ROOT_PREF_KEYS = ("recordings_root", "recordings_archives")
_EDITABLE_SHEETS = {"daily_log.xlsx": "Entry", "session_training_log.xlsx": "Annotations"}


def _workbook_digest(path: str) -> Optional[str]:
    """None means absent, not unreadable. A timestamp alone can miss edits."""
    try:
        with open(path, "rb") as book:
            return hashlib.file_digest(book, "sha256").hexdigest()
    except FileNotFoundError:
        return None

# Stable per-rat colours for the combined dashboard trend (matplotlib tab10);
# assigned by the rat's position in the roster so a given rat keeps its colour.
_RAT_PALETTE = ("#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
                "#8c564b", "#e377c2", "#17becf", "#bcbd22", "#7f7f7f")

# Dashboard trend window bounds: a sane default span and a cap so a mistyped
# (or huge) From/To range can't try to draw thousands of days at once.
_DASH_DEFAULT_SPAN_DAYS = 14
_DASH_MAX_SPAN_DAYS = 180

# Sentinel in the "Mark span" dialog's regime/method dropdowns meaning "don't
# touch this field over the span" (so a bulk regime mark doesn't clear methods).
# Defined in the core so span_edits and the dialog agree on it.
_SPAN_LEAVE = records_edits.SPAN_LEAVE


def _today_iso() -> str:
    return dt.date.today().isoformat()


def _span_value_text(field_name: str, value: str) -> str:
    """A daily cell as the date-range review shows it: the schedule and
    method by their form labels, a blank time as "cleared"."""
    value = str(value or "").strip()
    if field_name == "water_regime":
        return _choice_label(SCHEDULE_CHOICES, daily_log.normalize_regime(value))
    if field_name == "water_method":
        token = daily_log.normalize_method(value)
        return _choice_label(METHOD_CHOICES, token) if token or not value else value
    return value or "cleared"


def _choice_label(choices, token: str) -> str:
    return next((label for label, v in choices if v == token), token)


class _EditConflict(RecordsFileError):
    """Another editor changed what this edit changes: retrying cannot help,
    so the write is refused without offering to re-apply it."""


def _tracking_words(text: str) -> str:
    """A DLC status line in the window's words ("Offline tracking")."""
    text = str(text or "")
    for prefix in ("DLC: ", "DLC "):
        if text.startswith(prefix):
            return "Offline tracking: " + text[len(prefix):]
    return text if text.startswith("Offline tracking") else (
        "Offline tracking: " + text if text else text)


def _is_iso_date(value: str) -> bool:
    """True if ``value`` is a real ``YYYY-MM-DD`` date (the record key format).

    Guards against mis-keyed rows / silent dashboard misses from typos like
    ``2026-8-1`` or ``08/11/2026`` (#14)."""
    return daily_log.is_iso_date(value)


def _read_csv_skip_comments(path: str) -> List[Dict[str, str]]:
    """Rows of a `# schema_version`-prefixed CSV as dicts; [] if absent/unreadable.

    Uses the shared records reader so only the LEADING ``#`` lines count as
    comments (a ``#`` inside a quoted cell is data; ADR-0155)."""
    try:
        return read_commented_csv(path).rows
    except (OSError, ValueError):
        return []


# The Generate / Import chain model lives in the tested core now
# (tmaze.core.records.records_edits); these aliases keep the shell's call sites
# unchanged.
_StepResult = records_edits.StepResult
_ChainOutcome = records_edits.GenerateResult

# Human labels for the tri-state per-animal cue->side mapping (animals.json v3,
# ADR-0186). "(default)" == unset (None); named cued procedures need a side.
_CUE_DEFAULT = "(default)"
_CUE_HIGH_LEFT = "high -> left"
_CUE_HIGH_RIGHT = "high -> right"


def _cue_label(value) -> str:
    """Tri-state ``high_tone_is_left`` (True/False/None) -> its dropdown label."""
    if value is True:
        return _CUE_HIGH_LEFT
    if value is False:
        return _CUE_HIGH_RIGHT
    return _CUE_DEFAULT


def _cue_value(label: str):
    """A dropdown label -> the tri-state stored in animals.json (None = unset)."""
    if label == _CUE_HIGH_LEFT:
        return True
    if label == _CUE_HIGH_RIGHT:
        return False
    return None


def _preset_choices(names, current: str = "") -> List[str]:
    """The Roster form's cued-preset drop-down (docs/decisions/0275): blank
    (no preset) first, then the names in the presets file, then the rat's own
    cell when the file lacks it, so a save never drops it unseen."""
    choices = [""] + sorted(names)
    if current and current not in choices:
        choices.append(current)
    return choices


def _preset_note(name: str, names, problem: str = "") -> str:
    """The grey line under the drop-down: what the rat's cell means to the
    rig at Arm."""
    if not name:
        return "Blank: phase3.json unless a Procedure is selected."
    if problem:
        return f"phase3_presets.json cannot be used: {problem}"
    if name not in names:
        return "not in phase3_presets.json: Phase 3 will refuse to arm"
    return ("Usual procedure: laid over phase3.json when Procedure is blank. "
            "Set the cue mapping above.")


def _num_label(value) -> str:
    """An optional number (``daily_water_ml`` / ``reward_ul``, animals.json v4,
    ADR-0191) -> its cell text: "" for unset, else a short decimal."""
    if value is None or value == "":
        return ""
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def _num_value(text: str):
    """A Roster entry field -> the value staged for animals.json: blank -> None
    (unset); otherwise the raw text, which ``animals.validate_records`` checks
    (a non-number or a value <= 0 is refused at Add)."""
    text = (text or "").strip()
    return None if not text else text


class RecordsManager(DailyEntryMixin):
    """The records-manager window: a notebook of tabs over the record cores.
    The Daily entry tab lives in :mod:`tmaze.ui.records_daily_tab`."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("T-maze Records Manager")
        # Restore the last window size/position; fall back to a sensible default
        # (QoL - remembered geometry). A stored value like "1000x680+40+40" is
        # width x height + x + y.
        geom = str(self._load_prefs().get("geometry", "")).strip()
        self.root.geometry(geom or "1000x680")

        # Resolved on-disk locations (all best-effort; the cores tolerate absence).
        self.daily_path = daily_log.default_daily_log_path()
        self.annot_path = session_annotations.default_annotations_path()
        self.animals_path = animals.animals_json_path()
        # The append-only per-field change log every save writes to, and the
        # operator list feeding the toolbar dropdown (ADR-0155).
        self.changelog_path = records_changelog.default_changelog_path()
        self.operators = operators.load_operators()
        self.records_dir = os.path.dirname(self.daily_path)
        # The generated daily workbook (hand-editable Entry fallback). Its mtime
        # vs the last sync we performed drives the Import-before-Generate warning
        # + the staleness banner (Phase B).
        self.daily_xlsx_path = os.path.join(self.records_dir, "daily_log.xlsx")
        # Where the rig's session bundles are SCANNED from: the primary folder
        # plus any read-only ARCHIVE roots (older sessions moved off the rig
        # disk; docs/decisions/0113). Both come from the tracked project config
        # host/recordings_roots.json through tmaze.paths, so this GUI, the
        # registry tool and the past-session reader scan the SAME folders
        # (docs/decisions/0156). Browse/Archives edit that file. The registry CSV
        # is READ from a fixed spot regardless (host/data/phase3_recordings;
        # docs/decisions/0088). Under an experimenter profile the folders come
        # from the profile, Browse/Archives are locked and the registry has
        # its own subfolder (docs/decisions/0319).
        self.experimenter = paths.active_experimenter_profile_name()
        # ADR-0340: suggest the profile's registered initials, never another
        # editor's machine preference. Attribution and ownership stay editable.
        self.profile_operator = next(
            (op for op in self.operators if self.experimenter and
             animals.experimenter_key(op) == animals.experimenter_key(self.experimenter)), "")
        if self.experimenter:
            self.root.title("T-maze Records Manager - experimenter profile "
                            f"{self.experimenter}")
        else:
            self.root.title("T-maze Records Manager - No profile")
            self._migrate_roots_prefs()
        self.recordings_root = ""
        self.recordings_archives: List[str] = []
        self._load_roots()
        self.registry_path = os.path.join(
            str(paths.registry_output_dir()),
            build_session_registry.REGISTRY_FILENAME)

        self._busy = False
        # Background builds hand their result back to the UI thread through this
        # queue, which the main thread drains with root.after. Tk is single-
        # threaded, so a worker must never touch widgets directly; posting to a
        # thread-safe queue and polling it on the UI thread is the documented-safe
        # pattern (docs/decisions/0163) - safer than calling root.after from the
        # worker, which Tk does not officially guarantee across threads.
        self._async_queue: "queue.Queue" = queue.Queue()
        # Separate queue for the "Fit pending sessions" run (sync_fit --all): it
        # touches bundle files, NOT the records CSVs, so it reports on its own
        # path rather than the Generate/Import chain's (docs/decisions/0188).
        self._fit_queue: "queue.Queue" = queue.Queue()
        # Sessions tab selection state (session_id of the selected row + the
        # per-Treeview-item registry rows behind it).
        self.current_session_id = ""
        self._session_row_by_item: Dict[str, Dict[str, str]] = {}
        # Daily table: maps each Treeview item to its source row (real rows) or
        # to its missing-entry placeholder, so a double-click loads the row or
        # opens a new entry for the gap.
        self._daily_row_by_iid: Dict[str, Dict[str, str]] = {}
        self._daily_missing_by_iid: Dict[str, Dict[str, str]] = {}
        # Unsaved-edit tracking (#3): the Daily form marks itself dirty on any
        # user edit (suspended during programmatic fills); the annotation editor
        # uses the Text widgets' own modified flag. Reload/Generate/Import/close
        # and switching sessions confirm before discarding.
        self._daily_dirty = False
        self._suspend_dirty = False
        self._suspend_session_select = False
        # Toolbar buttons that must be greyed out while a build runs (QoL -
        # busy-state toolbar); filled in by _build_ui.
        self._toolbar_buttons: List[ttk.Button] = []
        # Retired rats (animals.json active: false; ADR-0242) are left out of
        # the daily views unless the toolbar's "Show retired" box is ticked.
        self.show_retired = bool(self._load_prefs().get("show_retired", False))
        # File times the operator declined to reload. Kept apart from the
        # load-time ``_mtimes`` so a declined prompt is not asked again, while
        # a save still sees the file as changed (docs/decisions/0337).
        self._declined_mtimes: Dict[str, Optional[int]] = {}
        self._load_data()
        self._build_ui()
        self._refresh_all()
        # Guard the window-close button too (unsaved edits / a running build).
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        # Keyboard shortcuts (QoL): Ctrl+S saves the daily row, F5 reloads.
        self.root.bind("<Control-s>", lambda _e: self._on_ctrl_s())
        self.root.bind("<Control-S>", lambda _e: self._on_ctrl_s())
        self.root.bind("<F5>", lambda _e: self._on_reload())
        # Poll for the records files being changed by another surface (the Excel
        # builders, a hand edit) and offer to reload (QoL - file-changed
        # detection; uses the load-time mtimes from _load_data).
        self.root.after(_FILE_WATCH_MS, self._poll_files_changed)

    # ---------------------------------------------------------------- data
    def _load_data(self) -> None:
        """(Re)read every source of truth from disk into memory.

        Also remembers each file's modification time as loaded. Every save
        passes it to the core writer, which refuses to write if the file has
        changed on disk since (another surface saved in between); the GUI then
        offers to reload and re-apply the edit (ADR-0155)."""
        self._mtimes: Dict[str, Optional[int]] = {
            "daily": file_mtime(self.daily_path),
            "annot": file_mtime(self.annot_path),
            "animals": file_mtime(self.animals_path),
        }
        # Everything is read fresh below, so no declined change is outstanding.
        self._declined_mtimes = {}
        self._set_saved_roster(animals.load_records(self.animals_path))
        self.daily_rows = daily_log.load_rows(self.daily_path)
        self.daily = daily_log.DailyLog(self.daily_rows)
        self.annot_rows = session_annotations.load_rows(self.annot_path)
        self.registry_rows = _read_csv_skip_comments(self.registry_path)
        self.registry_meta = self._read_registry_meta()
        self._rescan_on_disk()
        # The Sessions list refreshes on Reload. A water-only scan must
        # not silently hide a session whose review notes are being edited.
        self.ignored_sessions = self._water_ignored

    def _set_saved_roster(self, records: list) -> None:
        """Keep a roster save from also replacing other editors' snapshots."""
        self.roster = records
        # The roster as on disk: the daily views follow it, not the Roster
        # tab's unsaved edits in self.roster.
        self.saved_roster = list(self.roster)
        # No rats -> say why in the banner rather than guess a roster
        # (docs/decisions/0258).
        self.roster_problem = animals.roster_problem(self.animals_path)
        # Under an experimenter profile the daily, water, dashboard and session
        # views list only that person's rats; the Roster tab still lists every
        # rat so rats can be assigned (docs/decisions/0319). None = no filter.
        self.profile_ids = animals.experimenter_ids(self.saved_roster,
                                                    self.experimenter)
        # Every rat (Sessions filter, trace colours) vs the rats the daily views
        # list (Dashboard, Daily form + filter, span dialog).
        self.all_animal_ids = self._for_profile([r["id"] for r in self.roster])
        self.animal_ids = self._for_profile(
            animals.active_ids(self.roster, self.show_retired)
            if self.roster else list(self.all_animal_ids))

    def _rescan_on_disk(self) -> None:
        self._water_ignored, self._ignore_problem = session_ignore.load_ignored_checked()
        self._scan_problems: Dict[str, str] = {}
        selected: Dict[str, str] = {}
        self.on_disk_sessions = self._scan_on_disk(self._scan_problems, selected)
        self.on_disk_scanned_on = _today_iso()
        # A different copy must be indexed before its historical totals can
        # be used. Treat it like a newly discovered session (ADR-0350).
        self._changed_copies = session_registry.changed_copies(self.registry_rows, selected)
        skip = set(self._water_ignored) | self._changed_copies
        self._water_sessions = [
            r for r in self.registry_rows
            if r.get("session_id", "").strip() not in skip]
        # A newly configured empty folder is normal. An empty inventory
        # against an existing session list is not evidence of zero (ADR-0348).
        if self.on_disk_sessions == set() and self._water_sessions:
            self._scan_problems.setdefault(
                "", "no recordings found for the existing session list")

    def _for_profile(self, ids: List[str]) -> List[str]:
        """``ids`` narrowed to the profile's rats (all of them without one)."""
        if self.profile_ids is None:
            return list(ids)
        mine = set(self.profile_ids)
        return [a for a in ids if a in mine]

    def _in_profile(self, animal_id: str) -> bool:
        """Whether a record for ``animal_id`` (any alias) belongs in this
        profile's views and may be saved from them. Always True without a
        profile; an id the saved roster doesn't know is never the profile's."""
        if self.profile_ids is None:
            return True
        canonical = animals.AnimalRegistry(self.saved_roster).normalize(
            str(animal_id or ""))
        return canonical in set(self.profile_ids)

    def _owned_now(self, animal_id: str) -> bool:
        """Like :meth:`_in_profile`, but against the roster file as saved now,
        not as loaded: a rat reassigned from another window while this one
        declined to reload is no longer this profile's (docs/decisions/0319).
        An unreadable roster owns nothing."""
        if self.profile_ids is None:
            return True
        try:
            roster = animals.load_records(self.animals_path)
        except Exception:
            return False
        canonical = animals.AnimalRegistry(roster).normalize(str(animal_id or ""))
        return canonical in set(animals.experimenter_ids(roster, self.experimenter) or ())

    def _read_registry_meta(self) -> session_registry.BuildMeta:
        """The registry's provenance header (v2, ADR-0157); blank for a v1 file
        or when the registry is absent."""
        try:
            with open(self.registry_path, "r", encoding="utf-8",
                      newline="") as fh:
                return session_registry.registry_meta(fh.read())[1]
        except OSError:
            return session_registry.BuildMeta()

    def _scan_on_disk(self, problems: Optional[Dict[str, str]] = None,
                      selected: Optional[Dict[str, str]] = None) -> Optional[Set[str]]:
        """Inventory for the list-behind check. Keep failed listings (all
        dates) and unreadable bundles (one date) separate from missing IDs.
        None means no folder could be listed; an empty set is a real scan.
        As in today_water, a readable copy in any root suffices (ADR-0340)."""
        found = selected if selected is not None else {}
        listed = False
        folder_errors = set()
        unreadable = {}
        for root in phase3_recordings_roots():
            try:
                bundles, bad = session_registry.scan_with_problems(str(root))
            except FileNotFoundError:
                folder_errors.add("recording folder missing")
                continue
            except OSError:
                folder_errors.add("recording folder inaccessible")
                continue
            listed = True
            for bundle in bundles:
                found.setdefault(os.path.basename(bundle), bundle)
            unreadable.update(bad)
        if problems is not None:
            if folder_errors:
                problems[""] = "; ".join(sorted(folder_errors))
            for sid in unreadable.keys() - found.keys() - self._water_ignored:
                date = session_registry._animal_date_from_id(sid)[1]
                if date:
                    problems[date] = f"{sid}: {unreadable[sid]}"
        return set(found) if listed else None

    # ---------------------------------------------------------------- ui
    def _build_ui(self) -> None:
        # Header: whose view this is and who is editing, then the status of
        # the shared records and of any job, visible from every tab
        # (docs/design/records-manager.md, "Proposed workspace").
        head = ttk.Frame(self.root, padding=(10, 6, 10, 0))
        head.pack(side="top", fill="x")
        ttk.Label(head, text="Records Manager",
                  font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Label(head, text=self._profile_label(),
                  font=("Segoe UI", 10, "bold")).pack(side="left", padx=(18, 0))
        # Editing as: WHO is editing. Required before any save/import; every
        # change is logged under this name (ADR-0155). Fed by the tracked
        # host/operators.json; only unprofiled launches use the machine choice.
        ttk.Label(head, text="Editing as").pack(side="left", padx=(18, 4))
        remembered = str(self._load_prefs().get("operator", "")).strip()
        if self.experimenter:
            remembered = self.profile_operator
        self.operator_var = tk.StringVar(
            value=remembered if remembered in self.operators else "")
        self.operator_box = ttk.Combobox(
            head, textvariable=self.operator_var, values=self.operators,
            state="readonly", width=6)
        self.operator_box.pack(side="left")
        self.operator_box.bind(
            "<<ComboboxSelected>>",
            lambda _e: self._save_prefs(operator=self.operator_var.get()))
        if not self.operators:
            ttk.Label(head, text="No initials in host/operators.json",
                      foreground="#9C0006").pack(side="left", padx=(4, 0))
        self.show_retired_var = tk.BooleanVar(value=self.show_retired)
        ttk.Checkbutton(head, text="Show retired animals",
                        variable=self.show_retired_var,
                        command=self._on_toggle_retired).pack(side="right")
        self.scope_label = ttk.Label(
            self.root, foreground="#555", padding=(10, 0), justify="left",
            text=self._scope_text())
        self.scope_label.pack(side="top", fill="x")

        strip = ttk.Frame(self.root, padding=(10, 2, 10, 0))
        strip.pack(side="top", fill="x")
        # Session list freshness, workbook sync and roster problems.
        self.banner_var = tk.StringVar(value="")
        self.banner = ttk.Label(strip, textvariable=self.banner_var,
                                justify="left")
        self.banner.pack(side="top", anchor="w")
        line = ttk.Frame(strip)
        line.pack(side="top", fill="x")
        self.git_var = tk.StringVar(value="")
        self.git_label = ttk.Label(line, textvariable=self.git_var,
                                   foreground="#555")
        self.git_label.pack(side="left")
        # Offline DeepLabCut (docs/decisions/0227): done / to-do counts, or
        # the live progress while a run is going.
        self.dlc_var = tk.StringVar(value="Offline tracking: ...")
        ttk.Label(line, textvariable=self.dlc_var,
                  foreground="#555").pack(side="left", padx=(18, 0))
        self._dlc_counts_text = "Offline tracking: ..."
        self._dlc_progress_text = ""
        self._dlc_states: Optional[Dict[str, str]] = None
        self._dlc_running_sid = ""
        self.root.after(1000, self._refresh_dlc_status)
        self.root.after(1500, self._poll_dlc_progress)
        # Another window or Excel changed a records file and this window has
        # not reloaded: stays up until it does (docs/decisions/0337).
        self.files_var = tk.StringVar(value="")
        self.files_label = ttk.Label(strip, textvariable=self.files_var,
                                     foreground="#9C0006", justify="left")
        # The last action or the running job.
        self.status_var = tk.StringVar(value="Ready.")
        self.status_label = ttk.Label(strip, textvariable=self.status_var,
                                      foreground="#333", justify="left")
        self.status_label.pack(side="top", anchor="w")
        # Shown only while it has something to say (above the status line).
        self.files_var.trace_add("write", lambda *_a: self._place_files_label())
        self._wrapped = [self.scope_label, self.banner, self.files_label,
                         self.status_label]
        self.root.bind("<Configure>", self._rewrap_header, add="+")

        if not os.path.isdir(self.records_dir):
            warn = ttk.Label(
                self.root, foreground="#9C0006", padding=(10, 0),
                text=("Resources repo not found at "
                      f"{self.records_dir} - saves will still write there, but "
                      "updating the reports and importing workbook edits need "
                      "the builders. Set OS_CODE_T_MAZE_RESOURCES if it lives "
                      "elsewhere."))
            warn.pack(side="top", fill="x")
            self._wrapped.append(warn)

        self.nb = ttk.Notebook(self.root)
        self.nb.pack(side="top", fill="both", expand=True, padx=8, pady=6)
        self._build_daily_tab()
        self._build_sessions_tab()
        self._build_roster_tab()
        self._build_dashboard_tab()
        # Rig-wide notes (bugs, rig/environment notes; ADR-0235), in its own
        # module so this file does not grow.
        self.rig_tab = RigLogTab(self.nb, require_operator=self._require_operator,
                                 log_changes=self._log_changes,
                                 set_status=self._set_status)
        self.rec_root_var = tk.StringVar(value=self._recordings_summary())
        # Under an experimenter profile its file owns the folders
        # (docs/decisions/0319), so the controls that edit the shared config
        # are disabled.
        self.data_tab = DataManagementTab(
            self.nb, commands={
                "align": self._on_fit_pending, "generate": self._on_generate,
                "integrity": self._integrity_check, "reload": self._on_reload,
                "import": self._on_import, "commit": self._on_commit_records,
                "pick_recordings": self._on_pick_recordings,
                "archives": self._on_manage_archives,
                "open_workbook": self._open_workbook,
                "open_records": self._open_records_folder,
                "run_dlc": self._on_run_dlc, "stop_dlc": self._on_stop_dlc},
            rec_root_var=self.rec_root_var, roots_locked=bool(self.experimenter),
            profile_text=(f"Set by experimenter profile {self.experimenter}."
                          if self.experimenter else
                          "Shared folders (host/recordings_roots.json)."),
            dlc_var=self.dlc_var, git_var=self.git_var)
        # These are the buttons locked while a build runs (Reload stays live).
        self._toolbar_buttons = self.data_tab.job_buttons()

    def _scope_text(self) -> str:
        """What the profile does and does not narrow, in one line."""
        if self.experimenter:
            who = (f"Daily entry, Sessions and Weight & water list the animals "
                   f"owned by {self.experimenter}; recordings come from the "
                   "profile's folders.")
        else:
            who = ("Daily entry, Sessions and Weight & water list every animal; "
                   "recordings come from the shared folders.")
        return (who + " The animal owner, the session trainer and the person "
                "editing can differ. The roster, rig log and records history "
                "are shared by all experimenters.")

    def _rewrap_header(self, event=None) -> None:
        if event is not None and event.widget is not self.root:
            return
        width = max(400, self.root.winfo_width() - 30)
        for label in self._wrapped:
            label.configure(wraplength=width)

    def _place_files_label(self) -> None:
        shown = bool(self.files_label.winfo_manager())
        if self.files_var.get() and not shown:
            self.files_label.pack(side="top", anchor="w",
                                  before=self.status_label)
        elif not self.files_var.get() and shown:
            self.files_label.pack_forget()

    def _refresh_header_status(self) -> None:
        self._refresh_status_banner()


    # ---- unsaved-edit tracking (#3) --------------------------------------
    @contextlib.contextmanager
    def _suspend_dirty_tracking(self):
        """Programmatic form fills shouldn't count as user edits."""
        prev = self._suspend_dirty
        self._suspend_dirty = True
        try:
            yield
        finally:
            self._suspend_dirty = prev

    def _annotation_dirty(self) -> bool:
        """True if the annotation editor has unsaved text (Text.edit_modified)."""
        try:
            return bool(self.a_proc.edit_modified()
                        or self.a_notes.edit_modified())
        except (AttributeError, tk.TclError):
            return False

    def _roster_pending(self) -> List[str]:
        """Animals whose roster entry differs from the saved roster (added,
        edited or removed in this window and not saved)."""
        saved = {str(r.get("id")): r for r in self.saved_roster}
        mine = {str(r.get("id")): r for r in self.roster}
        return sorted(rid for rid in set(saved) | set(mine)
                      if saved.get(rid) != mine.get(rid))

    def _has_unsaved(self) -> bool:
        return (self._daily_dirty or self._annotation_dirty()
                or bool(self._roster_pending()) or bool(self._roster_form_unapplied())
                or self.rig_tab.has_unsaved())

    def _unsaved_summary(self) -> str:
        """A human list of what's actually unsaved, so a discard/quit prompt can
        name it instead of a vague "you have unsaved changes" (#3)."""
        parts: List[str] = []
        if self._daily_dirty and self._daily_key:
            aid, date = self._daily_key
            parts.append(f"- Daily record {aid} \u00b7 {date}")
        if self._annotation_dirty():
            sid = self.current_session_id or "?"
            parts.append(f"- Review notes for session {sid}")
        pending = self._roster_pending()
        if pending:
            parts.append("- Roster changes not saved: " + ", ".join(pending))
        unapplied = self._roster_form_unapplied()
        if unapplied:
            parts.append("- Roster form: " + unapplied)
        if self.rig_tab.has_unsaved():
            parts.append("- " + self.rig_tab.draft_label())
        return "\n".join(parts)

    def _confirm_discard(self, what: str) -> bool:
        """Ask before an action that would throw away unsaved edits, naming what
        is actually unsaved (routes through _unsaved_summary; QoL)."""
        summary = self._unsaved_summary()
        body = "You have unsaved changes:"
        if summary:
            body += "\n\n" + summary
        return messagebox.askyesno(
            "Discard unsaved changes?",
            f"{body}\n\n{what}.\n\nContinue and discard them?",
            default="no")

    # ---- operator + change log (ADR-0155) --------------------------------
    def _require_operator(self) -> Optional[str]:
        """The chosen operator, or None after telling the user why nothing was
        saved. Every write path calls this first so no edit is ever logged
        anonymously."""
        op = self.operator_var.get().strip()
        if op and op in self.operators:
            return op
        if not self.operators:
            messagebox.showwarning(
                "No operators configured",
                "host/operators.json lists nobody, so edits can't be "
                "attributed. Add your initials to its \"operators\" list "
                "(and commit it), then restart the Records Manager.")
        else:
            messagebox.showwarning(
                "Choose who is editing",
                "Choose your initials in 'Editing as' (top of the window) "
                "before saving, so the change log records who made this edit.")
        return None

    def _log_changes(self, changes: List[records_changelog.Change],
                     operator: str, source: str, file_name: str
                     ) -> Optional[int]:
        """Append ``changes`` to records_changes.csv and return how many lines
        were written, or None when the append failed. A failure must not undo
        the save that already happened, so it is reported, not raised, and
        the caller says "Saved, but change log not written"."""
        try:
            return records_changelog.append(changes, operator, source,
                                            file_name, path=self.changelog_path)
        except OSError as e:
            messagebox.showwarning(
                "Saved, but change log not written",
                f"The edit was saved, but could not be logged to "
                f"{self.changelog_path}:\n{e}\n\nDo not save it again; tell "
                "the records lead so the change can be noted.")
            return None

    @staticmethod
    def _logged_text(n: Optional[int]) -> str:
        if n is None:
            return "change log NOT written"
        return f"{n} change{'s' if n != 1 else ''} logged"

    @staticmethod
    def _roster_as_rows(records: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        """Flatten roster records to string rows for the change-log diff."""
        return [{"id": str(r.get("id", "")),
                 "aliases": "; ".join(str(a) for a in (r.get("aliases") or [])),
                 "date_of_birth": str(r.get("date_of_birth", "") or ""),
                 # Water budget (animals.json v4, ADR-0191); blank = unset.
                 "daily_water_ml": _num_label(r.get("daily_water_ml")),
                 "reward_ul": _num_label(r.get("reward_ul")),
                 # Cohort + retired status (animals.json v5, ADR-0242).
                 "cohort": str(r.get("cohort", "") or ""),
                 "active": "false" if r.get("active") is False else "true",
                 # Cue side (v3; blank = unset) and cued preset (v6),
                 # docs/decisions/0275.
                 "high_tone_is_left": ("" if r.get("high_tone_is_left") is None
                                       else str(bool(r.get("high_tone_is_left"))
                                                ).lower()),
                 "task_preset": str(r.get("task_preset", "") or ""),
                 # The rat's experimenter (v7, docs/decisions/0319).
                 "experimenter": str(r.get("experimenter", "") or "")}
                for r in records]

    # ---- guarded writes (ADR-0155) ---------------------------------------
    def _guarded_write(self, which: str, path: str, write_fn) -> bool:
        """Run ``write_fn(expect_mtime)`` - a read-merge-write against ``path`` -
        with the modification time captured at load. If the core refuses
        because the file changed on disk meanwhile, offer to apply the same
        edit to the file as it is now (``write_fn`` re-reads the file and
        must itself refuse, raising ``_EditConflict``, when what it changes
        was also changed by the other editor; that is reported without a
        retry). A span checks its own write permissions under the records
        lock on every attempt. Nothing else in this window is reloaded,
        so unsaved work elsewhere survives (docs/decisions/0337). Returns True
        if written; every refusal/failure is reported to the operator here."""
        try:
            write_fn(self._mtimes.get(which))
            return True
        except _EditConflict as e:
            messagebox.showerror("Not saved", str(e))
            return False
        except RecordsFileError as e:
            if file_mtime(path) == self._mtimes.get(which):
                messagebox.showerror("Not saved", str(e))  # not staleness
                return False
            if not messagebox.askyesno(
                    "File changed on disk",
                    f"{e}\n\nApply this edit to the file as it is now? Records "
                    "you did not edit keep the other editor's values; if they "
                    "changed the same record, nothing is saved.",
                    default="yes"):
                return False
            try:
                write_fn(file_mtime(path))
                return True
            except RecordsFileError as e2:
                messagebox.showerror("Not saved", str(e2))
                return False
            except (OSError, ValueError) as e2:
                messagebox.showerror("Not saved", str(e2))
                return False
        except (OSError, ValueError) as e:
            messagebox.showerror("Not saved", str(e))
            return False

    def _mark_span(self) -> None:
        """Bulk-mark a date span for one animal: set the water REGIME and/or the
        water METHOD across every day in the range at once, writing one row per
        day (ADR-0100/0104). Each of regime/method can be left unchanged, so the
        same dialog handles "mark this weekend ad-lib" (regime=ad_lib, method
        left) and "this training block was task-earned" (regime left,
        method=task_earned). Optional on/off times land on the boundary days
        (water_on on the first, water_off on the last) - the within-day ad-lib
        window. Existing rows are upserted (weight etc. preserved)."""
        dlg = tk.Toplevel(self.root)
        dlg.title("Set schedule or method for a date range")
        dlg.transient(self.root)
        dlg.grab_set()
        default_animal = ((self._daily_key[0] if self._daily_key else "")
                          or (self.animal_ids[0] if self.animal_ids else ""))
        v_animal = tk.StringVar(value=default_animal)
        v_start = tk.StringVar(value=_today_iso())
        v_start_t = tk.StringVar()
        v_end = tk.StringVar(value=_today_iso())
        v_end_t = tk.StringVar()
        # Schedule defaults to ad lib (the common "mark a weekend" case);
        # method defaults to leave-unchanged so it isn't clobbered unless
        # chosen. Labels map to the stored tokens on Apply.
        schedules = {"Restricted": "restriction", "Ad lib": daily_log.REGIME_AD_LIB}
        methods = {"Task earned": daily_log.METHOD_TASK_EARNED,
                   "Measured tube": daily_log.METHOD_MEASURED_BOTTLE,
                   "Timed access": daily_log.METHOD_TIMED_ACCESS}
        v_regime = tk.StringVar(value="Ad lib")
        v_method = tk.StringVar(value=_SPAN_LEAVE)

        ttk.Label(dlg, wraplength=420, justify="left", foreground="#555", text=(
            "Applies to one animal for every date in the range (up to "
            f"{records_edits.MAX_SPAN_DAYS + 1} days). Leave a setting unchanged "
            "if it does not apply. Other fields of each day are kept.")).grid(
                row=0, column=0, columnspan=2, sticky="w", padx=6, pady=(8, 4))
        r = 1
        ttk.Label(dlg, text="Animal ID").grid(row=r, column=0, sticky="e",
                                              padx=6, pady=3)
        ttk.Combobox(dlg, textvariable=v_animal, values=self.animal_ids,
                     state="readonly", width=16).grid(row=r, column=1,
                                                      sticky="w", padx=6)
        for label, var in (("Start date (YYYY-MM-DD)", v_start),
                           ("Ad-lib access began (optional time)", v_start_t),
                           ("End date (YYYY-MM-DD)", v_end),
                           ("Ad-lib access ended (optional time)", v_end_t)):
            r += 1
            ttk.Label(dlg, text=label).grid(row=r, column=0, sticky="e",
                                            padx=6, pady=3)
            ttk.Entry(dlg, textvariable=var, width=18).grid(
                row=r, column=1, sticky="w", padx=6)
        r += 1
        ttk.Label(dlg, text="Water schedule").grid(row=r, column=0, sticky="e",
                                                   padx=6, pady=3)
        ttk.Combobox(dlg, textvariable=v_regime, state="readonly", width=16,
                     values=[_SPAN_LEAVE, *schedules]).grid(
            row=r, column=1, sticky="w", padx=6)
        r += 1
        ttk.Label(dlg, text="Water method").grid(row=r, column=0, sticky="e",
                                                 padx=6, pady=3)
        ttk.Combobox(dlg, textvariable=v_method, state="readonly", width=16,
                     values=[_SPAN_LEAVE, *methods]).grid(
            row=r, column=1, sticky="w", padx=6)
        result: Dict[str, str] = {}

        def _ok():
            regime, method = v_regime.get(), v_method.get()
            result.update(animal=v_animal.get().strip(),
                          start=v_start.get(),
                          start_t=v_start_t.get().strip(),
                          end=v_end.get(), end_t=v_end_t.get().strip(),
                          regime=schedules.get(regime, regime),
                          method=methods.get(method, method))
            dlg.destroy()

        btns = ttk.Frame(dlg)
        btns.grid(row=r + 1, column=0, columnspan=2, pady=(8, 6))
        ttk.Button(btns, text="Apply", command=_ok).pack(side="left")
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(
            side="left", padx=(6, 0))
        dlg.wait_window()
        if not result:
            return
        self._apply_span(result)

    def _apply_span(self, spec: Dict[str, str]) -> None:
        operator = self._require_operator()
        if operator is None:
            return
        # Hard validation of the request (core: records_edits.validate_span).
        errors = records_edits.validate_span(spec)
        if errors:
            messagebox.showwarning("Can't mark this span",
                                   "Please fix:\n  - " + "\n  - ".join(errors))
            return
        aid = spec["animal"].strip()
        start, end = spec["start"], spec["end"]
        set_regime = spec.get("regime", _SPAN_LEAVE) != _SPAN_LEAVE
        set_method = spec.get("method", _SPAN_LEAVE) != _SPAN_LEAVE
        regime_val = daily_log.normalize_regime(spec.get("regime", ""))
        method_val = daily_log.normalize_method(spec.get("method", ""))
        loaded, loaded_mtime = self.daily, self._mtimes.get("daily")
        roster = self.saved_roster

        def _write(expect_mtime) -> None:
            with self._daily_write(aid, roster) as normalize:
                _merge_span(expect_mtime, normalize)

        def _merge_span(expect_mtime, normalize) -> None:
            # Build the per-day edits from the rows AS READ NOW, not from the
            # in-memory table: a span only touches regime/method/boundary times,
            # so every other cell (weight, notes...) must come from the file's
            # current row or a concurrent edit would be reverted (ADR-0155).
            # The expansion itself is pure (core: records_edits.span_edits).
            existing = daily_log.load_rows_for_write(self.daily_path)
            fresh = daily_log.DailyLog(existing)
            if expect_mtime != loaded_mtime:
                clash = records_edits.span_conflicts(loaded, fresh, spec,
                                                     normalize)
                if clash:
                    raise _EditConflict(
                        "Another editor changed the same settings of "
                        f"{aid} since this window loaded them ("
                        + ", ".join(clash) + "). Nothing was written. Reload "
                        "saved records, check their values, then set the "
                        "date range again if it is still needed.")
            edits = records_edits.span_edits(fresh, spec, normalize)
            merged = daily_log.upsert_rows(existing, edits)
            daily_log.write_rows(merged, self.daily_path,
                                 expect_mtime=expect_mtime)
            changes[:] = records_changelog.diff_rows(
                existing, merged, daily_log.KEY_FIELDS, daily_log.FIELDS)

        try:
            replaced = records_edits.span_replacements(loaded, spec, self._normalizer())
        except ValueError as exc:
            messagebox.showerror("Not saved", str(exc))
            return
        if replaced:
            lines = [f"  {r['day']} \u00b7 {FIELD_LABELS.get(r['field'], r['field'])}: "
                     f"{_span_value_text(r['field'], r['old'])} \u2192 "
                     f"{_span_value_text(r['field'], r['new'])}"
                     for r in replaced[:12]]
            if len(replaced) > 12:
                lines.append(f"  ... and {len(replaced) - 12} more")
            if not messagebox.askyesno(
                    f"Review changes \u00b7 {aid}",
                    f"These saved values for {aid} will be replaced:\n\n"
                    + "\n".join(lines)
                    + "\n\nThis changes the daily records, not the original "
                    "recordings. Apply the date range?", default="no"):
                self._set_status("Date range not applied. The saved records "
                                 "are unchanged.")
                return
        changes: List[records_changelog.Change] = []
        if not self._guarded_write("daily", self.daily_path, _write):
            return
        logged = self._log_changes(changes, operator, "records_manager span",
                                   "daily_log.csv")
        n = (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days + 1
        what = []
        if set_regime:
            what.append("schedule " + ("ad lib" if regime_val else "restricted"))
        if set_method:
            what.append("method " + (method_val.replace("_", " ") or "not recorded"))
        self._after_daily_write()
        # The open record may be one of those days: show its saved values
        # unless the operator has a draft (which keeps its own changes and is
        # merged on Save).
        if self._daily_key and not self._daily_dirty:
            self._open_daily_key(*self._daily_key)
        else:
            self._refresh_daily_table()
        self._set_status(f"Set {n} day(s) for {aid} ({start} \u2192 {end}): "
                         + ", ".join(what) + f" ({self._logged_text(logged)}).")

    # ---- Sessions tab (browse recordings + view logs + annotate) ---------
    def _build_sessions_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text="Sessions")

        # Top: a rat filter + the session list (mirrors the Daily tab's table).
        filt = ttk.Frame(tab)
        filt.pack(side="top", fill="x")
        ttk.Label(filt, text="Filter sessions by animal").pack(side="left")
        self.s_filter = tk.StringVar(value="All")
        self.s_filter_box = ttk.Combobox(
            filt, textvariable=self.s_filter, values=["All"] + self.all_animal_ids,
            state="readonly", width=10)
        self.s_filter_box.pack(side="left", padx=(4, 0))
        self._s_filter_shown = "All"
        self.s_filter_box.bind("<<ComboboxSelected>>",
                               lambda _e: self._on_sessions_filter())
        ttk.Button(filt, text="Track selected sessions\u2026",
                   command=self._on_run_dlc_selected).pack(side="right")
        ttk.Label(filt, text="Ctrl- or Shift-click to select several",
                  foreground="#555").pack(side="right", padx=(0, 6))

        # List above, details below, divided by a draggable sash so a short
        # window shrinks both rather than squeezing the notes box away.
        vsplit = ttk.PanedWindow(tab, orient="vertical")
        vsplit.pack(side="top", fill="both", expand=True, pady=(4, 0))
        listwrap = ttk.Frame(vsplit)
        vsplit.add(listwrap, weight=1)
        cols = session_detail.list_columns() + ["annot", "dlc"]
        heads = {"date": "Date", "time": "Time", "animal": "Animal",
                 "duration": "Duration", "trials": "Trials",
                 "accuracy": "Accuracy (%)",
                 "task_ml": "Task rewards (mL, est.)",
                 "manual_ml": "Manual rewards (mL, est.)", "stage": "Stage",
                 "annot": "Review notes", "dlc": "Offline tracking"}
        widths = {"date": 92, "time": 54, "animal": 60, "duration": 74,
                  "trials": 74, "accuracy": 86, "task_ml": 136,
                  "manual_ml": 150, "stage": 96, "annot": 90, "dlc": 120}
        self.s_tree = ttk.Treeview(listwrap, columns=cols, show="headings",
                                   height=9, selectmode="extended")
        for c in cols:
            self.s_tree.heading(c, text=heads.get(c, c))
            self.s_tree.column(c, width=widths.get(c, 80),
                               anchor="w" if c == "stage" else "center")
        self._grid_tree_with_scrollbars(listwrap, self.s_tree)
        self.s_tree.bind("<<TreeviewSelect>>", self._on_session_select)

        # Bottom: left = read-only session log, right = the annotation editor.
        split = ttk.PanedWindow(vsplit, orient="horizontal")
        vsplit.add(split, weight=3)

        left = ttk.LabelFrame(split, text="Recorded results and live notes "
                                          "\u00b7 read only", padding=6)
        # Which metric lines to show in the block (persisted per machine); the
        # operator picks via "Choose metrics..." (default: all).
        raw_metrics = self._load_prefs().get("sessions_metrics")
        self._metric_ids = (session_detail.default_metric_ids()
                            if raw_metrics is None
                            else self._sanitize_metric_ids(raw_metrics))
        self._current_session_row: Optional[Dict[str, str]] = None
        mrow = ttk.Frame(left)
        mrow.pack(side="top", fill="x")
        ttk.Button(mrow, text="Choose results to display\u2026",
                   command=self._choose_metrics).pack(side="right")
        self._open_bundle_btn = ttk.Button(
            mrow, text="Open recording folder", command=self._open_bundle_folder,
            state="disabled")
        self._open_bundle_btn.pack(side="left")
        # A compact metrics block folded from the registry row (works for every
        # session, even old bundles without a rendered summary).
        self.s_metrics = tk.Text(left, height=8, wrap="none",
                                 background="#f4f4f4", relief="flat")
        self.s_metrics.pack(side="top", fill="x")
        self.s_metrics.configure(state="disabled")
        ttk.Separator(left, orient="horizontal").pack(side="top", fill="x",
                                                       pady=4)
        # The bundle's rendered summary + operator-notes timeline (when present).
        logwrap = ttk.Frame(left)
        logwrap.pack(side="top", fill="both", expand=True)
        self.s_log = tk.Text(logwrap, wrap="word")
        lvsb = ttk.Scrollbar(logwrap, orient="vertical",
                             command=self.s_log.yview)
        self.s_log.configure(yscrollcommand=lvsb.set, state="disabled")
        self.s_log.pack(side="left", fill="both", expand=True)
        lvsb.pack(side="right", fill="y")
        split.add(left, weight=3)

        right = ttk.LabelFrame(split, text="Added during review", padding=6)
        # The actions are packed first, at the bottom, so a short window
        # shrinks the notes box rather than hiding them.
        actions = ttk.Frame(right)
        actions.pack(side="bottom", fill="x", pady=(6, 0))
        ttk.Button(actions, text="Save review notes",
                   command=self._save_annotation).pack(side="left")
        ttk.Button(actions, text="Review animal ID\u2026",
                   command=self._identity_correction_dialog).pack(
            side="left", padx=(8, 0))
        ttk.Label(actions, foreground="#555", wraplength=300, justify="left",
                  text=("Review animal ID: use if the recording may belong to a "
                        "different animal. Not a roster rename.")).pack(
            side="left", padx=(8, 0))
        ttk.Label(right, text="Activities to include in the note").pack(
            side="top", anchor="w")
        ttk.Label(right, foreground="#555", wraplength=420, justify="left",
                  text=("Checking a box adds its name to the box below, which "
                        "you can edit. It does not update the daily record or "
                        "change what ran.")).pack(side="top", anchor="w")
        # Quick-tick checklist (stub vocabulary): ticking adds/removes a line in
        # the free-text box below; the operator can still type anything else.
        checks = ttk.Frame(right)
        checks.pack(side="top", fill="x", pady=(0, 3))
        self.proc_vars: Dict[str, tk.BooleanVar] = {}
        for i, label in enumerate(_COMMON_PROCEDURES):
            var = tk.BooleanVar(value=False)
            self.proc_vars[label] = var
            ttk.Checkbutton(
                checks, text=label, variable=var,
                command=lambda l=label: self._on_proc_toggle(l)).grid(
                row=i // 2, column=i % 2, sticky="w", padx=(0, 10))
        self.a_proc = tk.Text(right, height=2, wrap="word")
        self.a_proc.pack(side="top", fill="x", pady=(0, 6))
        ttk.Label(right, text="Session review notes").pack(side="top", anchor="w")
        notewrap = ttk.Frame(right)
        notewrap.pack(side="top", fill="both", expand=True)
        self.a_notes = tk.Text(notewrap, height=4, wrap="word")
        nvsb = ttk.Scrollbar(notewrap, orient="vertical",
                             command=self.a_notes.yview)
        self.a_notes.configure(yscrollcommand=nvsb.set)
        self.a_notes.pack(side="left", fill="both", expand=True)
        nvsb.pack(side="right", fill="y")
        split.add(right, weight=2)

        self.a_hint = ttk.Label(
            tab, foreground="#555",
            text=("Sessions come from the session list. If recordings are "
                  "missing, use Update session list & reports on the Data "
                  "management tab."))
        self.a_hint.pack(side="bottom", fill="x", before=vsplit)

    def _sync_sessions_filter(self) -> None:
        """Keep the Show-rat filter's options in step with the roster; if the
        selected rat is gone, fall back to All."""
        self.s_filter_box["values"] = ["All"] + self.all_animal_ids
        if self.s_filter.get().strip() not in ("All", *self.all_animal_ids):
            self.s_filter.set("All")

    def _on_sessions_filter(self) -> None:
        """A filter that hides the session whose notes are unsaved asks first;
        declining puts the filter back."""
        sid = self.current_session_id
        if (sid and self._annotation_dirty()
                and not any(str(r.get("session_id", "")).strip() == sid
                            for r in self._session_rows_filtered())):
            if not self._confirm_discard(
                    f"The filter hides session {sid}, whose review notes "
                    "are not saved"):
                self.s_filter.set(self._s_filter_shown)
                return
            self._reset_annotation_modified()
        self._refresh_sessions()

    def _session_rows_filtered(self) -> List[Dict[str, str]]:
        """Registry rows for the list, newest-first, narrowed by the rat filter;
        plus any annotated session absent from the registry (as a minimal
        synthetic row) so old notes stay reachable."""
        ignored = self.ignored_sessions
        reg_ids = {r.get("session_id", "").strip() for r in self.registry_rows
                   if r.get("session_id")}
        rows: List[Dict[str, str]] = [
            r for r in self.registry_rows
            if r.get("session_id", "").strip() not in ignored]
        for r in self.annot_rows:
            sid = r.get("session_id", "").strip()
            if sid and sid not in reg_ids and sid not in ignored:
                rows.append({"session_id": sid, "animal": r.get("animal", ""),
                             "date": r.get("date", "")})
        if self.profile_ids is not None:
            rows = [r for r in rows if self._in_profile(r.get("animal", ""))]
        sel = self.s_filter.get().strip()
        if sel not in ("", "All"):
            rows = [r for r in rows if str(r.get("animal", "")).strip() == sel]
        rows.sort(key=lambda r: (str(r.get("date", "")),
                                 str(r.get("session_id", ""))), reverse=True)
        return rows

    def _refresh_sessions(self) -> None:
        self._sync_sessions_filter()
        self._s_filter_shown = self.s_filter.get()
        prev = self.current_session_id
        self.s_tree.delete(*self.s_tree.get_children())
        self._session_row_by_item = {}
        # "Annot = yes" means the session has *content* (procedures or notes),
        # not merely a row in the CSV - an all-blank row isn't an annotation (#5).
        annotated = {
            r.get("session_id", "").strip() for r in self.annot_rows
            if r.get("session_id")
            and ((r.get("procedures") or "").strip()
                 or (r.get("notes") or "").strip())}
        reselect = None
        for r in self._session_rows_filtered():
            sid = str(r.get("session_id", "")).strip()
            vals = list(session_detail.list_row(r)) + [
                "yes" if sid in annotated else "", self._dlc_label(sid)]
            iid = self.s_tree.insert("", "end", values=vals)
            self._session_row_by_item[iid] = r
            if sid and sid == prev:
                reselect = iid
        children = self.s_tree.get_children()
        self._update_sessions_hint(len(children))
        # Selecting programmatically doesn't reliably raise <<TreeviewSelect>>,
        # so populate the detail panel explicitly. Use _show_session (not the
        # _on_session_select guard) so a programmatic refresh never prompts (#3).
        if reselect:
            self.s_tree.selection_set(reselect)
            self.s_tree.see(reselect)
            self._show_session(self._session_row_by_item.get(reselect, {}))
        elif children:
            self.s_tree.selection_set(children[0])
            self._show_session(self._session_row_by_item.get(children[0], {}))
        else:
            self._clear_session_detail()

    def _update_sessions_hint(self, shown: int) -> None:
        """Explicit empty-state vs a normal count line under the session list."""
        if shown == 0:
            filt = self.s_filter.get().strip()
            if self.registry_rows and filt not in ("", "All"):
                self.a_hint.configure(
                    text=f"No sessions for rat {filt}. Clear the filter, or "
                         "record + Generate.", foreground="#555")
            else:
                self.a_hint.configure(
                    text=("No sessions indexed yet. Scanning: "
                          f"{self._recordings_summary()}. Record sessions there, "
                          "then click 'Generate files'."),
                    foreground="#9C0006")
        else:
            self.a_hint.configure(
                text=(f"{shown} session{'' if shown == 1 else 's'} from "
                      f"session_registry.csv (built {self._registry_built_str()})."),
                foreground="#555")

    def _item_for_session(self, sid: str) -> Optional[str]:
        """The Treeview item id currently showing ``sid`` (or None)."""
        for iid, row in self._session_row_by_item.items():
            if str(row.get("session_id", "")).strip() == sid:
                return iid
        return None

    def _on_session_select(self, _event=None) -> None:
        """User picked a session row: guard an unsaved annotation on the row we're
        leaving, then show the new one (#3)."""
        if self._suspend_session_select:
            return
        sel = self.s_tree.selection()
        if not sel:
            return
        # With several rows highlighted (for Run DLC on selected) the editor
        # follows the row clicked last.
        focus = self.s_tree.focus()
        row = self._session_row_by_item.get(focus if focus in sel else sel[0], {})
        new_sid = str(row.get("session_id", "")).strip()
        if len(sel) > 1 and new_sid == self.current_session_id:
            return
        if (self.current_session_id and new_sid != self.current_session_id
                and self._annotation_dirty()
                and not self._confirm_discard(
                    f"the annotation for {self.current_session_id}")):
            # Put the selection back on the session being edited, without
            # re-triggering this guard.
            prev = self._item_for_session(self.current_session_id)
            if prev:
                self._suspend_session_select = True
                try:
                    self.s_tree.selection_set(prev)
                    self.s_tree.see(prev)
                finally:
                    self._suspend_session_select = False
            return
        self._show_session(row)

    def _sanitize_metric_ids(self, ids: Any) -> List[str]:
        """Keep only known metric ids, in the catalog's display order. A saved
        selection that predates a metric-catalog change stays valid."""
        if not isinstance(ids, list):
            return session_detail.default_metric_ids()
        chosen = set(ids)
        return [mid for mid, _label in session_detail.available_metrics()
                if mid in chosen]

    def _render_metrics(self, row: Optional[Dict[str, str]]) -> None:
        """Draw the metrics block for ``row`` using the current selection."""
        if row and "water" in self._metric_ids:
            daily = None if self._water_daily_problem else self._water_daily
            row = session_detail.with_daily_supplement(row, daily, self._corrections())
        lines = session_detail.metrics_lines(row or {}, self._metric_ids)
        self._set_readonly(self.s_metrics, "\n".join(lines))

    def _choose_metrics(self) -> None:
        """Pick which metric lines the session block shows (persisted)."""
        dlg = tk.Toplevel(self.root)
        dlg.title("Choose session metrics")
        dlg.transient(self.root)
        dlg.grab_set()
        ttk.Label(dlg, text="Show these metrics in the session block:").pack(
            side="top", anchor="w", padx=8, pady=(8, 4))
        body = ttk.Frame(dlg)
        body.pack(side="top", fill="both", expand=True, padx=8)
        current = set(self._metric_ids)
        vars_by_id: Dict[str, tk.BooleanVar] = {}
        for mid, label in session_detail.available_metrics():
            var = tk.BooleanVar(value=(mid in current))
            vars_by_id[mid] = var
            ttk.Checkbutton(body, text=label, variable=var).pack(
                side="top", anchor="w")
        applied = {"ok": False}

        def _ok():
            applied["ok"] = True
            dlg.destroy()

        def _set_all(value: bool):
            for var in vars_by_id.values():
                var.set(value)

        btns = ttk.Frame(dlg)
        btns.pack(side="top", fill="x", padx=8, pady=8)
        ttk.Button(btns, text="Apply", command=_ok).pack(side="left")
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(
            side="left", padx=(6, 0))
        ttk.Button(btns, text="All", command=lambda: _set_all(True)).pack(
            side="right")
        ttk.Button(btns, text="None", command=lambda: _set_all(False)).pack(
            side="right", padx=(0, 6))
        dlg.wait_window()
        if not applied["ok"]:
            return
        self._metric_ids = [mid for mid, _label in session_detail.available_metrics()
                            if vars_by_id[mid].get()]
        self._save_prefs(sessions_metrics=self._metric_ids)
        self._render_metrics(self._current_session_row)

    def _show_session(self, row: Dict[str, str]) -> None:
        """Populate the read-only panels + annotation editor for ``row``. A
        refresh that shows the same session again keeps unsaved notes; their
        save still checks the file (docs/decisions/0337)."""
        sid = str(row.get("session_id", "")).strip()
        keep_notes = sid == self.current_session_id and self._annotation_dirty()
        self.current_session_id = sid
        self._current_session_row = row
        self._render_metrics(row)
        self._update_bundle_button(row)
        # v2 registries store `bundle` relative to its `root` (ADR-0157); the
        # helper re-joins them and still accepts a v1 absolute path.
        text = session_detail.summary_text(
            session_registry.bundle_path(row) or None)
        if not text:
            text = ("No rendered summary for this session.\n\n"
                    "Older bundles (recorded before the summary/ folder was "
                    "written) show only the metrics above. Newer sessions include "
                    "the full behavioral summary and the operator-notes timeline "
                    "here.")
        self._set_readonly(self.s_log, text)
        if not keep_notes:
            self._load_annotation(self.current_session_id)

    @staticmethod
    def _set_readonly(widget: tk.Text, text: str) -> None:
        """Replace a read-only Text widget's contents (toggling state around it)."""
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        widget.configure(state="disabled")

    def _update_bundle_button(self, row: Optional[Dict[str, str]]) -> None:
        """Enable 'Open bundle folder' only when the row points at a folder that
        exists on disk (annotation-only / stale rows have no openable bundle)."""
        path = session_registry.bundle_path(row or {})
        ok = bool(path) and os.path.isdir(path)
        self._open_bundle_btn.configure(state=("normal" if ok else "disabled"))

    def _open_bundle_folder(self) -> None:
        """Open the selected session's bundle folder in the OS file browser."""
        row = self._current_session_row or {}
        path = session_registry.bundle_path(row)
        if not path or not os.path.isdir(path):
            messagebox.showinfo(
                "Open bundle folder",
                "This session has no bundle folder on disk to open.")
            return
        try:
            self._open_in_file_browser(path)
        except OSError as exc:
            messagebox.showerror(
                "Open bundle folder", f"Couldn't open the folder:\n{exc}")

    @staticmethod
    def _open_in_file_browser(path: str) -> None:
        """Reveal ``path`` in the platform's file browser (Explorer/Finder/xdg)."""
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", path], check=False)
        else:
            subprocess.run(["xdg-open", path], check=False)

    # ------------------------------------------------------------- integrity
    def _audit_sections(self) -> "Tuple[List[records_audit.AuditSection], int]":
        """Run the read-only integrity audit over the records currently in
        memory: (sections, number of sessions checked). Findings acknowledged in
        host/records_audit_ack.json are partitioned out (ADR-0105). The
        ghost-annotation section uses the bundle scan from the last data load
        (skipped when the roots were unreachable; ADR-0159)."""
        registry = animals.load_registry(self.animals_path)
        triples = records_audit.session_triples(
            self.registry_rows, self.annot_rows, self.ignored_sessions)
        kept = [r for r in self.registry_rows
                if str(r.get("session_id", "")).strip()
                not in self.ignored_sessions]
        acknowledged = records_audit_ack.load_acked_keys()
        sections = records_audit.build_report(
            triples, self.daily_rows, kept, self.daily, registry, acknowledged,
            annot_rows=self.annot_rows,
            # A partial scan cannot establish that an annotation is orphaned.
            on_disk_ids=None if getattr(self, "_scan_problems", {}) else self.on_disk_sessions,
            ignore=self.ignored_sessions)
        return sections, len(triples)

    def _integrity_check(self) -> None:
        """Show the read-only cross-record integrity report (bug #260810;
        ADR-0097): typo'd animal ids, sessions with no husbandry row, water-time
        cells holding a volume/note, an unknown water_method, start/stop churn,
        restarts, summary-less bundles, weight disagreements and ghost
        annotations (ADR-0159). Uses the records currently in memory and
        changes nothing - the fixes are the operator's."""
        self._show_integrity_dialog()

    def _show_integrity_dialog(self) -> None:
        """Interactive report: active findings grouped by section in a tree the
        operator can select and ACKNOWLEDGE (dismiss). Acknowledging writes the
        finding's stable key to host/records_audit_ack.json so it stays hidden
        next run; "Manage dismissed..." restores. Read-only w.r.t. the records
        themselves - only the acknowledgement store is written (ADR-0105).

        The dialog REFRESHES IN PLACE after an acknowledge/restore (same window,
        same position, tree re-filled) instead of being destroyed and reopened,
        so the operator keeps their place while working down a long list."""
        dlg = tk.Toplevel(self.root)
        dlg.title("Records integrity")
        dlg.transient(self.root)
        header_var = tk.StringVar()
        header = ttk.Label(dlg, textvariable=header_var)
        header.pack(side="top", anchor="w", padx=8, pady=(8, 4))

        wrap = ttk.Frame(dlg)
        wrap.pack(side="top", fill="both", expand=True, padx=8)
        tree = ttk.Treeview(wrap, show="tree", height=22, selectmode="browse")
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.column("#0", width=680, stretch=True)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        # iid -> finding key, so a selected leaf can be acknowledged.
        iid_to_key: Dict[str, str] = {}

        def refresh() -> None:
            """Re-run the audit and re-fill the header + tree in place."""
            sections, n_sessions = self._audit_sections()
            total = records_audit.total_flagged(sections)
            acked_n = records_audit.total_acknowledged(sections)
            text = ("No active problems found." if total == 0
                    else f"{total} item(s) flagged.")
            if acked_n:
                text += f"  ({acked_n} dismissed and hidden.)"
            header_var.set(f"{text}  Checked {n_sessions} session(s). "
                           "Read-only report - the records are not changed.")
            header.configure(foreground=("#2e7d32" if total == 0
                                         else "#9C0006"))
            tree.delete(*tree.get_children(""))
            iid_to_key.clear()
            for s in sections:
                if s.skipped:
                    label = f"{s.title}  -  ({s.note})"
                elif not s.items:
                    extra = (f"  ({s.acknowledged_count} dismissed)"
                             if s.acknowledged_count else "")
                    label = f"{s.title}  -  none{extra}"
                else:
                    extra = (f", {s.acknowledged_count} dismissed"
                             if s.acknowledged_count else "")
                    label = f"{s.title}  ({s.count}{extra})"
                parent = tree.insert("", "end", text=label, open=True)
                for finding in s.findings:
                    leaf = tree.insert(parent, "end", text=finding.text)
                    iid_to_key[leaf] = finding.key
                if s.fix and s.items:
                    tree.insert(parent, "end", text=f"Fix: {s.fix}")

        btns = ttk.Frame(dlg)
        btns.pack(side="bottom", fill="x", padx=8, pady=8)

        def acknowledge_selected() -> None:
            sel = tree.selection()
            key = iid_to_key.get(sel[0]) if sel else None
            if not key:
                messagebox.showinfo(
                    "Acknowledge finding",
                    "Select a single flagged item (not a section heading) to "
                    "dismiss it from future checks.", parent=dlg)
                return
            reason = simpledialog.askstring(
                "Acknowledge finding",
                "Why is this finding OK to dismiss? (optional note)\n\n"
                f"{tree.item(sel[0], 'text')}", parent=dlg)
            if reason is None:      # cancelled
                return
            records_audit_ack.acknowledge(key, reason)
            refresh()

        ttk.Button(btns, text="Acknowledge selected...",
                   command=acknowledge_selected).pack(side="left")
        ttk.Button(btns, text="Manage dismissed...",
                   command=lambda: self._manage_acknowledged(dlg, refresh)).pack(
            side="left", padx=(6, 0))
        ttk.Button(btns, text="Re-check", command=refresh).pack(
            side="left", padx=(6, 0))
        ttk.Button(btns, text="Close", command=dlg.destroy).pack(side="right")
        refresh()

    def _manage_acknowledged(self, parent: tk.Toplevel,
                             on_change: "Callable[[], None]") -> None:
        """List the acknowledged (dismissed) findings and let the operator RESTORE
        one (un-acknowledge it, bringing it back into the active report).
        ``on_change`` refreshes the parent report in place after a restore."""
        acked = records_audit_ack.load_ack()
        dlg = tk.Toplevel(parent)
        dlg.title("Dismissed findings")
        dlg.transient(parent)
        if not acked:
            ttk.Label(dlg, text="No findings have been dismissed.").pack(
                padx=12, pady=12)
            ttk.Button(dlg, text="Close", command=dlg.destroy).pack(pady=(0, 10))
            return
        ttk.Label(
            dlg, text="Dismissed findings hidden from the integrity report. "
            "Restore one to bring it back.").pack(
            side="top", anchor="w", padx=8, pady=(8, 4))
        wrap = ttk.Frame(dlg)
        wrap.pack(side="top", fill="both", expand=True, padx=8)
        cols = ("finding", "reason", "date")
        tree = ttk.Treeview(wrap, columns=cols, show="headings", height=14,
                            selectmode="browse")
        for col, txt, w in (("finding", "Finding (key)", 380),
                            ("reason", "Reason", 220), ("date", "Date", 90)):
            tree.heading(col, text=txt)
            tree.column(col, width=w, stretch=(col != "date"))
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        iid_to_key: Dict[str, str] = {}
        for key in sorted(acked):
            meta = acked[key]
            iid = tree.insert("", "end", values=(
                key, meta.get("reason", ""), meta.get("date", "")))
            iid_to_key[iid] = key

        def restore_selected() -> None:
            sel = tree.selection()
            key = iid_to_key.get(sel[0]) if sel else None
            if not key:
                return
            records_audit_ack.unacknowledge(key)
            tree.delete(sel[0])
            del iid_to_key[sel[0]]
            on_change()                 # the report behind refreshes in place
            if not tree.get_children(""):
                dlg.destroy()

        btns = ttk.Frame(dlg)
        btns.pack(side="bottom", fill="x", padx=8, pady=8)
        ttk.Button(btns, text="Restore selected",
                   command=restore_selected).pack(side="left")
        ttk.Button(btns, text="Close", command=dlg.destroy).pack(side="right")

    def _clear_session_detail(self) -> None:
        self.current_session_id = ""
        self._current_session_row = None
        self._update_bundle_button(None)
        self._set_readonly(self.s_metrics, "")
        self._set_readonly(self.s_log, "Select a session to view its log.")
        self.a_proc.delete("1.0", "end")
        self.a_notes.delete("1.0", "end")
        self._sync_proc_checks()
        self._reset_annotation_modified()

    def _load_annotation(self, sid: str) -> None:
        row = session_annotations.SessionAnnotations(
            self.annot_rows).for_session(sid)
        self.a_proc.delete("1.0", "end")
        self.a_notes.delete("1.0", "end")
        # What this editor was loaded with: a save refuses if another editor
        # has since changed this session's notes (docs/decisions/0337).
        self._annot_loaded = {k: str((row or {}).get(k, "") or "").strip()
                              for k in ("procedures", "notes")}
        if row:
            self.a_proc.insert("1.0", row.get("procedures", ""))
            self.a_notes.insert("1.0", row.get("notes", ""))
        # Reflect the loaded procedures in the checklist (var.set doesn't fire the
        # Checkbutton command, so this doesn't rewrite the text).
        self._sync_proc_checks()
        # A freshly loaded editor is clean; edits after this mark it dirty (#3).
        self._reset_annotation_modified()

    # ---- procedures checklist (Phase B) ----------------------------------
    def _proc_items(self) -> List[str]:
        """The procedures box as a list of non-blank lines (one procedure each)."""
        return [ln.strip()
                for ln in self.a_proc.get("1.0", "end").splitlines()
                if ln.strip()]

    def _set_proc_items(self, items: List[str]) -> None:
        self.a_proc.delete("1.0", "end")
        self.a_proc.insert("1.0", "\n".join(items))

    def _on_proc_toggle(self, label: str) -> None:
        """Ticking a checklist item adds/removes it as a line in the free-text
        procedures box (case-insensitive; the operator's other lines are kept)."""
        items = self._proc_items()
        has = any(i.lower() == label.lower() for i in items)
        if self.proc_vars[label].get() and not has:
            items.append(label)
        elif not self.proc_vars[label].get() and has:
            items = [i for i in items if i.lower() != label.lower()]
        self._set_proc_items(items)

    def _sync_proc_checks(self) -> None:
        """Tick the boxes whose label appears in the procedures text (no rewrite)."""
        present = {i.lower() for i in self._proc_items()}
        for label, var in self.proc_vars.items():
            var.set(label.lower() in present)

    def _reset_annotation_modified(self) -> None:
        for widget in (getattr(self, "a_proc", None), getattr(self, "a_notes", None)):
            try:
                widget.edit_modified(False)
            except (AttributeError, tk.TclError):
                pass

    def _save_annotation(self) -> None:
        sid = self.current_session_id.strip()
        if not sid:
            messagebox.showwarning("No session", "Pick a session first.")
            return
        operator = self._require_operator()
        if operator is None:
            return
        reg = {r.get("session_id", "").strip(): r for r in self.registry_rows}
        meta = reg.get(sid, {})
        # Denormalised animal/date: prefer the registry, but for an orphan
        # session (annotated, not in the registry) fall back to the existing
        # annotation row so a re-save doesn't blank those fields (#1).
        prior = session_annotations.SessionAnnotations(
            self.annot_rows).for_session(sid) or {}
        animal = str(meta.get("animal") or "").strip() or prior.get("animal", "")
        date = str(meta.get("date") or "").strip() or prior.get("date", "")
        edit = {
            "session_id": sid,
            "animal": animal,
            "date": date,
            "procedures": self.a_proc.get("1.0", "end").strip(),
            "notes": self.a_notes.get("1.0", "end").strip(),
        }
        changes: List[records_changelog.Change] = []
        loaded = dict(getattr(self, "_annot_loaded", None) or
                      {"procedures": "", "notes": ""})

        def _write(expect_mtime) -> None:
            # Read-for-write so a present-but-unreadable/mis-headed CSV aborts
            # the save rather than being overwritten with just this row (#12).
            existing = session_annotations.load_rows_for_write(self.annot_path)
            now = session_annotations.SessionAnnotations(
                existing).for_session(sid) or {}
            for k in ("procedures", "notes"):
                theirs = str(now.get(k, "") or "").strip()
                if theirs not in (loaded[k], edit[k]):
                    raise _EditConflict(
                        f"Another editor changed the review notes of session "
                        f"{sid} after you opened them. Nothing was saved; your "
                        "text is still in the editor. Copy it, choose Reload "
                        "saved records, then combine the two.")
            merged = session_annotations.upsert_rows(existing, [edit])
            session_annotations.write_rows(merged, self.annot_path,
                                           expect_mtime=expect_mtime)
            changes[:] = records_changelog.diff_rows(
                existing, merged, (session_annotations.KEY_FIELD,),
                session_annotations.FIELDS)

        if not self._guarded_write("annot", self.annot_path, _write):
            return
        n = self._log_changes(changes, operator, "records_manager",
                              "session_annotations.csv")
        self._set_status(f"Review notes saved \u00b7 {sid} \u00b7 by {operator} "
                         f"({self._logged_text(n)}). The original session and "
                         "its live notes are unchanged.")
        self._reset_annotation_modified()
        self._annot_loaded = {"procedures": edit["procedures"],
                              "notes": edit["notes"]}
        self._mtimes["annot"] = file_mtime(self.annot_path)
        self.annot_rows = session_annotations.load_rows(self.annot_path)
        self._declined_mtimes.pop("annot", None)
        self._refresh_files_warning()
        self._refresh_sessions()
        self._refresh_git_label()

    # ---- Roster tab -------------------------------------------------------
    def _build_roster_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text="Animal roster")

        left = ttk.Frame(tab)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, foreground="#555", wraplength=900, justify="left", text=(
            "The shared lab roster. Add to list and Apply edit to list change "
            "the pending list in this window only; Save roster writes every "
            "pending change for all editors.")).pack(side="top", anchor="w")
        self.r_pending = tk.StringVar(value="")
        ttk.Label(left, textvariable=self.r_pending, foreground="#9a6700",
                  font=("Segoe UI", 9, "bold"), wraplength=900,
                  justify="left").pack(side="top", anchor="w", pady=(2, 2))
        rwrap = ttk.Frame(left)
        rwrap.pack(side="top", fill="both", expand=True)
        self.r_tree = ttk.Treeview(
            rwrap, columns=("id", "aliases", "dob", "age", "cue", "water", "reward",
                            "preset", "cohort", "experimenter", "status"),
            show="headings", height=14)
        for col, text, width, anchor in (
                ("id", "Animal ID", 80, "center"),
                ("aliases", "Aliases", 150, "w"),
                ("dob", "Birth date", 96, "center"),
                ("age", "Age today", 100, "center"),
                ("cue", "High tone \u2192 side", 120, "center"),
                ("water", "Daily target (mL)", 110, "center"),
                ("reward", "Legacy reward (\u00b5L)", 120, "center"),
                ("preset", "Cued procedure", 120, "center"),
                ("cohort", "Cohort", 80, "center"),
                ("experimenter", "Animal owner", 96, "center"),
                ("status", "Status", 120, "center")):
            self.r_tree.heading(col, text=text)
            self.r_tree.column(col, width=width, anchor=anchor)
        self.r_tree.tag_configure("pending", background="#fff4d6")
        self._grid_tree_with_scrollbars(rwrap, self.r_tree)
        self.r_tree.bind("<<TreeviewSelect>>", self._load_selected_roster)

        self.r_form_title = tk.StringVar(value="New animal")
        box = ttk.LabelFrame(tab, padding=8)
        box.configure(labelwidget=ttk.Label(
            box, textvariable=self.r_form_title, font=("Segoe UI", 10, "bold")))
        # Packed ahead of the table so a narrow window narrows the table
        # (which scrolls sideways), not the form.
        box.pack(side="right", fill="y", padx=(8, 0), before=left)
        # The buttons stay in view in a short window; only the fields scroll.
        actions = ttk.Frame(box)
        actions.pack(side="bottom", fill="x", pady=(8, 0))
        right = self._scrolling_area(box, expand=True)
        hint = {"foreground": "#555", "wraplength": 240, "justify": "left"}
        r = 0

        def field(label: str, widget, note: str = "") -> None:
            nonlocal r
            ttk.Label(right, text=label).grid(row=r, column=0, sticky="e",
                                              pady=3, padx=(0, 4))
            widget.grid(row=r, column=1, sticky="w")
            r += 1
            if note:
                ttk.Label(right, text=note, **hint).grid(row=r, column=1,
                                                         sticky="w")
                r += 1

        self.r_id = tk.StringVar()
        field("Animal ID", ttk.Entry(right, textvariable=self.r_id, width=14),
              "The lab-wide ID from the cage card.")
        self.r_aliases = tk.StringVar()
        field("Aliases", ttk.Entry(right, textvariable=self.r_aliases, width=22),
              "Other names in old records, comma-separated.")
        # The rat's experimenter (animals.json v7, docs/decisions/0319): a rig
        # started from an experimenter's shortcut runs only their rats.
        self.r_experimenter = tk.StringVar(value=self.profile_operator)
        field("Animal owner", ttk.Combobox(
            right, textvariable=self.r_experimenter, width=8, state="readonly",
            values=[""] + list(self.operators)),
            "An unassigned or different owner prevents a profiled Start.")
        # Cohort + retired status (animals.json v5, ADR-0242). Unticking Active
        # keeps the rat for old sessions but drops it from the daily checks.
        self.r_cohort = tk.StringVar()
        field("Cohort", ttk.Entry(right, textvariable=self.r_cohort, width=14))
        # Date of birth (animals.json v2, ADR-0161): the one field age is derived
        # from everywhere. Blank = not yet recorded (the audit lists those).
        self.r_dob = tk.StringVar()
        field("Birth date", ttk.Entry(right, textvariable=self.r_dob, width=14),
              "YYYY-MM-DD; blank if unknown.")
        self.r_active = tk.BooleanVar(value=True)
        ttk.Checkbutton(right, text="Active (untick when the animal retires;\n"
                        "its identity and history are kept)",
                        variable=self.r_active).grid(row=r, column=0,
                                                     columnspan=2, sticky="w")
        r += 1
        # The base procedure alone can supply an unset side (docs/decisions/0294).
        self.r_cue = tk.StringVar(value=_CUE_DEFAULT)
        field("High tone / fast noise \u2192 side", ttk.Combobox(
            right, textvariable=self.r_cue, width=16, state="readonly",
            values=[_CUE_DEFAULT, _CUE_HIGH_LEFT, _CUE_HIGH_RIGHT]),
            "Required for a named cued procedure; may be left unset until "
            "decided.")
        self.r_water = tk.StringVar()
        field("Daily target (mL)", ttk.Entry(right, textvariable=self.r_water,
                                             width=14),
              "For water accounting only, not reward sizing. May be blank.")

        # Shared cued assignment and the legacy reward: kept, behind a
        # disclosure, with their values summarised while it is closed.
        self.r_more_btn = ttk.Button(right, text="Additional settings \u25b8",
                                     command=self._toggle_roster_more)
        self.r_more_btn.grid(row=r, column=0, columnspan=2, sticky="w",
                             pady=(6, 0))
        r += 1
        self.r_more_summary = ttk.Label(right, **hint)
        self.r_more_summary.grid(row=r, column=0, columnspan=2, sticky="w")
        r += 1
        self.r_more = ttk.Frame(right)
        self.r_more.grid(row=r, column=0, columnspan=2, sticky="we")
        self.r_more.grid_remove()
        r += 1
        self.r_reward = tk.StringVar()
        ttk.Label(self.r_more, text="Legacy reward (\u00b5L)").grid(
            row=0, column=0, sticky="e", pady=3, padx=(0, 4))
        ttk.Entry(self.r_more, textvariable=self.r_reward, width=14).grid(
            row=0, column=1, sticky="w")
        ttk.Label(self.r_more, text="Legacy; leave blank or match the usual "
                  "procedure.", **hint).grid(row=1, column=1, sticky="w")
        # Assign a stable procedure key, not its display label.
        ttk.Label(self.r_more, text="Cued procedure").grid(
            row=2, column=0, sticky="e", pady=3, padx=(0, 4))
        self.r_preset = tk.StringVar(value="")
        self.r_preset_box = ttk.Combobox(
            self.r_more, textvariable=self.r_preset, width=18, state="readonly",
            values=_preset_choices([]))
        self.r_preset_box.grid(row=2, column=1, sticky="w")
        self.r_preset_note = tk.StringVar(value="")
        ttk.Label(self.r_more, textvariable=self.r_preset_note,
                  **hint).grid(row=3, column=1, sticky="w")
        ttk.Label(self.r_more, text=(
            "Changes shared roster edits only, not the procedure already "
            "chosen for today."), **hint).grid(row=4, column=0, columnspan=2,
                                               sticky="w")
        self.r_preset.trace_add("write", lambda *_a: self._refresh_preset_box())
        for var in (self.r_reward, self.r_preset):
            var.trace_add("write", lambda *_a: self._refresh_roster_more())

        # The animal loaded into the form: what Apply edit and Change animal
        # ID act on. Empty = the form describes a new animal.
        self._roster_selected_id = ""
        self.r_id.trace_add("write", lambda *_a: self._refresh_roster_mode())
        actions.columnconfigure((0, 1), weight=1, uniform="roster_btn")
        self.r_apply_btn = ttk.Button(actions, text="Add to list",
                                      command=self._roster_add)
        self.r_apply_btn.grid(row=0, column=0, sticky="we", padx=(0, 3))
        ttk.Button(actions, text="New animal", command=self._roster_new).grid(
            row=0, column=1, sticky="we", padx=(3, 0))
        ttk.Button(actions, text="Change animal ID\u2026",
                   command=self._roster_rename).grid(
            row=1, column=0, sticky="we", padx=(0, 3), pady=(4, 0))
        ttk.Button(actions, text="Remove from roster\u2026",
                   command=self._roster_remove).grid(
            row=1, column=1, sticky="we", padx=(3, 0), pady=(4, 0))
        ttk.Separator(actions).grid(row=2, column=0, columnspan=2, sticky="we",
                                    pady=6)
        ttk.Button(actions, text="Save roster", command=self._roster_save).grid(
            row=3, column=0, columnspan=2, sticky="we")
        ttk.Label(actions, text=(
            "Writes every pending change to the shared roster (animals.json) "
            "and logs it under the person editing."), **hint).grid(
            row=4, column=0, columnspan=2, sticky="we", pady=(4, 0))
        self._refresh_preset_box()
        self._refresh_roster_more()

    def _toggle_roster_more(self) -> None:
        if self.r_more.winfo_ismapped():
            self.r_more.grid_remove()
            self.r_more_btn.configure(text="Additional settings \u25b8")
        else:
            self.r_more.grid()
            self.r_more_btn.configure(text="Additional settings \u25be")
        self._refresh_roster_more()

    def _refresh_roster_more(self) -> None:
        """Keep the hidden settings' values in view while closed."""
        label = getattr(self, "r_more_summary", None)
        if label is None:
            return
        reward = self.r_reward.get().strip()
        reward = reward + " \u00b5L" if reward else "not set"
        preset = self.r_preset.get().strip() or "not set"
        label.configure(text=(f"Legacy reward: {reward} \u00b7 Cued "
                              f"procedure: {preset}"))

    def _refresh_roster_mode(self) -> None:
        """Name what the form will do: add a new animal, or apply an edit to
        the one loaded from the list."""
        if not hasattr(self, "r_apply_btn"):
            return
        sel = self._roster_selected_id
        rid = self.r_id.get().strip()
        if sel and rid == sel:
            self.r_form_title.set(f"Edit animal {sel}")
            self.r_apply_btn.configure(text="Apply edit to list")
        else:
            self.r_form_title.set("New animal" + (
                f" (form copied from {sel})" if sel else ""))
            self.r_apply_btn.configure(text="Add to list")

    def _roster_new(self) -> None:
        """Clear the form for a new animal (nothing in the list changes)."""
        if self._may_leave_roster_form():
            self._clear_roster_form()

    def _may_leave_roster_form(self) -> bool:
        pending = self._roster_form_unapplied()
        return not pending or messagebox.askyesno(
            "Discard roster form?",
            f"The form has {pending}. Discard these edits?\n\n"
            "Choose No to keep editing. The pending list is unchanged.",
            default="no")

    def _clear_roster_form(self) -> None:
        self._roster_selected_id = ""
        for var in (self.r_id, self.r_aliases, self.r_dob, self.r_water,
                    self.r_reward, self.r_preset, self.r_cohort):
            var.set("")
        self.r_experimenter.set(self.profile_operator)
        self.r_cue.set(_CUE_DEFAULT)
        self.r_active.set(True)
        try:
            self.r_tree.selection_remove(*self.r_tree.selection())
        except (AttributeError, tk.TclError):
            pass
        self._refresh_roster_mode()

    def _refresh_preset_box(self) -> None:
        """Re-read the presets file's names into the drop-down and say what
        the chosen cell means (docs/decisions/0275)."""
        presets = cued_presets.load_presets()
        names = sorted(presets.presets)
        current = self.r_preset.get().strip()
        self.r_preset_box.configure(values=_preset_choices(names, current))
        note = _preset_note(current, names, presets.problem)
        if self.r_preset_note.get() != note:
            self.r_preset_note.set(note)

    def _refresh_roster(self) -> None:
        self.r_tree.delete(*self.r_tree.get_children())
        self._roster_items = {}
        reg = animals.AnimalRegistry(self.roster)
        today = dt.date.today()
        saved = {str(r.get("id")): r for r in self.saved_roster}
        pending = set(self._roster_pending())
        for rec in self.roster:
            days = reg.age_days(rec["id"], today)
            age = "" if days is None else f"{days} d ({days / 7:.1f} wk)"
            status = "retired" if animals.marked_retired(rec) else "active"
            if rec["id"] in pending:
                status += " \u00b7 not saved"
            iid = self.r_tree.insert("", "end", values=(
                rec["id"], ", ".join(rec.get("aliases", [])),
                str(rec.get("date_of_birth", "") or ""), age,
                _cue_label(rec.get("high_tone_is_left")),
                _num_label(rec.get("daily_water_ml")),
                _num_label(rec.get("reward_ul")),
                str(rec.get("task_preset", "") or ""),
                str(rec.get("cohort", "") or ""),
                str(rec.get("experimenter", "") or ""),
                status), tags=("pending",) if rec["id"] in pending else ())
            self._roster_items[rec["id"]] = iid
        # The form belongs to this exact version of the list. Reload and
        # rename both replace it, including aliases added by the core.
        selected = self._roster_items.get(self._roster_selected_id)
        if selected:
            self.r_tree.selection_set(selected)
            self.r_tree.see(selected)
            self._load_selected_roster(rebind=True)
        else:
            self._clear_roster_form()
        if pending:
            mine = {str(r.get("id")) for r in self.roster}
            words = [f"{rid} ({'new' if rid not in saved else 'removed' if rid not in mine else 'edited'})"
                     for rid in sorted(pending)]
            self.r_pending.set(
                f"Not saved \u00b7 {len(pending)} animal"
                f"{'s' if len(pending) != 1 else ''} changed: "
                + ", ".join(words) + ". Choose Save roster to write them.")
        else:
            self.r_pending.set("")

    def _load_selected_roster(self, _event=None, *, rebind=False) -> None:
        sel = self.r_tree.selection()
        if not sel:
            return
        rid = next((aid for aid, iid in self._roster_items.items() if iid == sel[0]), "")
        if not rid or (not rebind and rid == self._roster_selected_id):
            return  # including delayed selection events after a rebind
        if not rebind and not self._may_leave_roster_form():
            previous = self._roster_items.get(self._roster_selected_id)
            if previous:
                self.r_tree.selection_set(previous)
            else:
                self.r_tree.selection_remove(*sel)
            return
        # Never read fields back from numeric-looking Treeview cells ("007").
        rec = next(r for r in self.roster if r["id"] == rid)
        self._roster_selected_id = rid
        self.r_id.set(rid)
        self.r_aliases.set(", ".join(rec.get("aliases", [])))
        self.r_dob.set(rec.get("date_of_birth", ""))
        self.r_cue.set(_cue_label(rec.get("high_tone_is_left")))
        self.r_water.set(_num_label(rec.get("daily_water_ml")))
        self.r_reward.set(_num_label(rec.get("reward_ul")))
        self.r_preset.set(rec.get("task_preset", ""))
        self.r_cohort.set(rec.get("cohort", ""))
        self.r_experimenter.set(rec.get("experimenter", ""))
        self.r_active.set(not animals.marked_retired(rec))
        if hasattr(self, "r_apply_btn"):
            self._refresh_roster_mode()

    def _roster_form_record(self) -> Optional[dict]:
        """The rat described by the form boxes, or None (after saying why) when
        the id is blank or a date / number is invalid."""
        rid = self.r_id.get().strip()
        if not rid:
            messagebox.showwarning("Missing animal ID",
                                   "Enter the animal ID from the cage card.")
            return None
        aliases = [a.strip() for a in self.r_aliases.get().split(",") if a.strip()]
        dob = self.r_dob.get().strip()
        staged = animals.normalize_records([{
            "id": rid, "aliases": aliases, "date_of_birth": dob,
            "high_tone_is_left": _cue_value(self.r_cue.get()),
            "daily_water_ml": _num_value(self.r_water.get()),
            "reward_ul": _num_value(self.r_reward.get()),
            "cohort": self.r_cohort.get().strip(),
            "active": bool(self.r_active.get()),
            "task_preset": self.r_preset.get().strip(),
            "experimenter": self.r_experimenter.get().strip()}])
        # Check the date + numbers here too so a typo is caught at Add rather
        # than at Save, when several staged edits would be refused together.
        errors = animals.validate_records(staged)
        if errors:
            messagebox.showwarning("Check the entry", "\n".join(errors))
            return None
        return staged[0]

    def _stage_roster(self, roster: list, rid: str, what: str) -> None:
        """Validate the whole edited roster, then keep it (unsaved)."""
        errors = animals.validate_records(roster)
        if errors:
            messagebox.showwarning("Check the entry", "\n".join(errors))
            return
        self.roster = roster
        self._roster_selected_id = rid
        self._refresh_roster()
        self._set_status(f"{what}: in the pending list, not saved. Choose "
                         "Save roster to write it.")

    def _roster_add(self) -> None:
        """Apply the form to the animal loaded from the list, or add it as a
        new animal. Never renames, so copying an animal's row under a new ID
        adds an animal; an ID already in the roster that is not the loaded
        one is refused rather than overwritten."""
        rec = self._roster_form_record()
        if rec is None:
            return
        rid = rec["id"]
        existing = next((r for r in self.roster if r["id"] == rid), None)
        if existing is not None and rid != self._roster_selected_id:
            state = (" (retired)" if animals.marked_retired(existing) else "")
            messagebox.showwarning(
                "Not added",
                f"Animal ID {rid} is already in the roster{state}. Select it "
                "in the list to edit it, or enter a different ID.")
            return
        what = (f"Edit to {rid}" if existing is not None
                else f"New animal {rid}")
        self._stage_roster(animals.apply_roster_edit(self.roster, rec),
                           rid, what)

    def _roster_rename(self) -> None:
        """Rename the selected rat to the form's id after a confirmation whose
        default is No (docs/decisions/0242)."""
        old_id = self._roster_selected_id
        if not old_id or not any(r["id"] == old_id for r in self.roster):
            messagebox.showwarning("Change animal ID",
                                   "Select the animal in the list first.")
            return
        rec = self._roster_form_record()
        if rec is None:
            return
        rid = rec["id"]
        if rid == old_id:
            messagebox.showwarning(
                "Change animal ID",
                f"Type the new ID for {old_id} in the Animal ID box first.")
            return
        if any(r["id"] == rid for r in self.roster):
            messagebox.showwarning(
                "Change animal ID", f"'{rid}' is already in the roster.")
            return
        if not messagebox.askyesno(
                "Change animal ID?",
                f"Change animal ID '{old_id}' to '{rid}'?\n\n"
                f"'{old_id}' becomes an alias, so its old sessions still find "
                "this animal. Rows already in the daily log and the session "
                "review notes keep the old ID; they are not rewritten.\n\n"
                "If a recording was made under the wrong animal, use Review "
                "animal ID on the Sessions tab instead. To add a new animal, "
                "press No and use Add to list.",
                default=messagebox.NO, icon=messagebox.WARNING):
            return
        self._stage_roster(animals.apply_roster_edit(self.roster, rec, old_id),
                           rid, f"{old_id} -> {rid}")

    def _roster_remove(self) -> None:
        sel = self.r_tree.selection()
        if not sel:
            messagebox.showwarning("Remove from roster",
                                   "Select the animal in the list first.")
            return
        rid = next((aid for aid, iid in self._roster_items.items() if iid == sel[0]), "")
        rec = next((r for r in self.roster if str(r["id"]) == rid), None)
        if rec is None:
            return
        if not self._may_leave_roster_form():
            return
        if not messagebox.askyesno(
                "Remove from roster?",
                f"Remove {rid} from the pending roster list?\n\n"
                "When the roster is saved, the animal is no longer known to "
                "the rig or these records views. Its daily records and "
                "recordings are not deleted.\n\nTo stop daily checks but keep "
                "the animal's identity, untick Active instead (retirement).",
                default=messagebox.NO, icon=messagebox.WARNING):
            return
        self.roster = [r for r in self.roster if str(r["id"]) != rid]
        if self._roster_selected_id == rid:
            self._roster_selected_id = ""
        self._refresh_roster()
        self._set_status(f"{rid} removed from the pending list, not saved. "
                         "Choose Save roster to write it.")

    def _roster_form_unapplied(self) -> str:
        """What the form holds that is not in the pending list ("" if
        nothing), so Save roster can say so instead of dropping it."""
        rid = self.r_id.get().strip()
        sel = self._roster_selected_id
        if not sel and rid:
            return f"new animal {rid} (not added to the list)"
        current = next((r for r in self.roster if r["id"] == sel),
                       {"id": "", "experimenter": self.profile_operator})
        if rid != current["id"]:
            return f"ID typed for {current['id']} ({rid or 'blank'})"
        form = {
            "aliases": [a.strip() for a in self.r_aliases.get().split(",")
                        if a.strip()],
            "date_of_birth": self.r_dob.get().strip(),
            "high_tone_is_left": _cue_value(self.r_cue.get()),
            "daily_water_ml": _num_label(_num_value(self.r_water.get())),
            "reward_ul": _num_label(_num_value(self.r_reward.get())),
            "cohort": self.r_cohort.get().strip(),
            "active": bool(self.r_active.get()),
            "task_preset": self.r_preset.get().strip(),
            "experimenter": self.r_experimenter.get().strip()}
        have = {
            "aliases": list(current.get("aliases") or []),
            "date_of_birth": str(current.get("date_of_birth", "") or ""),
            "high_tone_is_left": current.get("high_tone_is_left"),
            "daily_water_ml": _num_label(current.get("daily_water_ml")),
            "reward_ul": _num_label(current.get("reward_ul")),
            "cohort": str(current.get("cohort", "") or ""),
            "active": not animals.marked_retired(current),
            "task_preset": str(current.get("task_preset", "") or ""),
            "experimenter": str(current.get("experimenter", "") or "")}
        changed = [k for k in form if form[k] != have[k]]
        return (f"edits to {rid or 'new animal'} not applied ({', '.join(changed)})"
                if changed else "")

    def _roster_save(self) -> None:
        operator = self._require_operator()
        if operator is None:
            return
        if self.experimenter and self._annotation_dirty():
            aid = self._current_session_row.get("animal", "")
            owner = animals.AnimalRegistry(self.roster).experimenter(aid)
            if animals.experimenter_key(owner) != animals.experimenter_key(self.experimenter):
                messagebox.showwarning(
                    "Roster not saved",
                    f"This change would hide session {self.current_session_id}. "
                    "Save or discard its review notes first. The roster edits "
                    "are still in the pending list.")
                return
        unapplied = self._roster_form_unapplied()
        if unapplied and not messagebox.askyesno(
                "Form not applied",
                f"The form has {unapplied}.\n\nSave roster writes the pending "
                "list only. Save the list and discard the form's changes?\n\n"
                "Choose No, then Add to list or Apply edit to list, to include "
                "them.", default=messagebox.NO):
            return
        try:
            # Bind the edit base and stamp to the very same save. Reading
            # again after logging could adopt someone else's reassignment.
            with records_write(self.animals_path):
                before = animals.load_records_for_write(self.animals_path)
                cleaned = animals.write_records(
                    self.roster, self.animals_path,
                    expect_mtime=self._mtimes.get("animals"))
                self._mtimes["animals"] = file_mtime(self.animals_path)
        except RecordsFileError as e:
            if file_mtime(self.animals_path) == self._mtimes.get("animals"):
                messagebox.showerror("Roster not saved", str(e))
                return
            # The roster is a whole-file replace of the staged in-memory list,
            # so a file changed on disk can't be merged automatically: reload
            # and reapply the roster edits (ADR-0155).
            pending = ", ".join(self._roster_pending()) or "none"
            messagebox.showerror(
                "Roster not saved",
                "Roster not saved. Another editor changed it.\n\n"
                f"Note your pending edits (animals: {pending}) before "
                "reloading, then reapply them.\n\n"
                f"Details: {e}")
            return
        except ValueError as e:
            messagebox.showerror("Roster not saved", str(e))
            return
        except OSError as e:
            messagebox.showerror("Roster not saved", str(e))
            return
        n = self._log_changes(
            records_changelog.diff_rows(self._roster_as_rows(before),
                                        self._roster_as_rows(cleaned), ("id",)),
            operator, "records_manager", "animals.json")
        self._set_status(f"Roster saved by {operator} "
                         f"({self._logged_text(n)}).")
        self._declined_mtimes.pop("animals", None)
        self._set_saved_roster(cleaned)
        self._refresh_files_warning()
        self._refresh_roster()
        self.d_animal["values"] = self.animal_ids
        self._sync_filter_values()
        if self._daily_dirty:
            self._invalidate_water()
            self._refresh_daily_table()
            self._refresh_daily_aside()
        else:
            self._reopen_daily()
        # A roster change also affects the Sessions rat filter and the Dashboard
        # per-rat strip/toggles, so refresh those too (#2). (Not _refresh_all -
        # that would clear an in-progress Daily form.)
        self._refresh_sessions()
        self._refresh_dashboard()
        self._refresh_status_banner()   # also the git label

    # ---- Dashboard tab ----------------------------------------------------
    def _build_dashboard_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text="Weight & water")
        head = ttk.Frame(tab)
        head.pack(side="top", fill="x")
        # Explicit From/To date range for the trend. The To date doubles as the
        # "as of" anchor for each rat's status row. The window length (not the
        # absolute dates) is what persists: on open we re-anchor To to today so
        # the dashboard never opens on a stale week (see docs/decisions).
        span = self._dash_span_pref()
        today = dt.date.today()
        self.dash_from = tk.StringVar(
            value=(today - dt.timedelta(days=span - 1)).isoformat())
        self.dash_to = tk.StringVar(value=today.isoformat())
        ttk.Label(head, text="Start date").pack(side="left")
        ttk.Entry(head, textvariable=self.dash_from, width=12).pack(
            side="left", padx=4)
        ttk.Label(head, text="End date").pack(side="left")
        ttk.Entry(head, textvariable=self.dash_to, width=12).pack(
            side="left", padx=4)
        # Update chart re-reads the recordings too, so the chart, the Daily
        # entry history and its water panel use the same reading.
        ttk.Button(head, text="Update chart",
                   command=self._reread_water).pack(side="left")
        # Quick-fill: last N days ending today (a convenience over the raw range).
        for n in (7, 14, 28):
            ttk.Button(head, text=f"Last {n} days",
                       command=lambda days=n: self._dash_quick_fill(days)).pack(
                side="left", padx=(4, 0))
        # Optional water overlay: off by default (the water records still have
        # gaps/mislabels, so it isn't informative yet - see docs/decisions/0087)
        # and only meaningful for a single rat, so it draws when exactly one rat
        # is toggled on (bars for several rats at once would be unreadable).
        self.dash_show_water = tk.BooleanVar(value=False)
        ttk.Checkbutton(head, text="Show daily water (mL) \u00b7 one animal only",
                        variable=self.dash_show_water,
                        command=self._refresh_dashboard).pack(side="left", padx=(12, 0))

        # Per-rat show/hide toggles + a compact status line each, above one shared
        # combined trend chart. The BooleanVars persist across refreshes so a rat
        # stays hidden until the operator re-enables it.
        self.dash_rat_show: Dict[str, tk.BooleanVar] = {}
        self.dash_strip = ttk.Frame(tab)
        self.dash_strip.pack(side="top", fill="x", pady=(8, 0))
        self.dash_body = ttk.Frame(tab)
        self.dash_body.pack(side="top", fill="both", expand=True, pady=(8, 0))
        self._dash_canvases: List = []

    def _rat_color(self, aid: str) -> str:
        """Stable trace colour for a rat, keyed on its roster position."""
        try:
            idx = self.all_animal_ids.index(aid)
        except ValueError:
            idx = abs(hash(aid))
        return _RAT_PALETTE[idx % len(_RAT_PALETTE)]

    def _sync_dash_toggles(self) -> None:
        """Ensure every current rat has a show/hide var (default on) and drop
        vars for rats no longer in the roster."""
        for aid in self.animal_ids:
            self.dash_rat_show.setdefault(aid, tk.BooleanVar(value=True))
        for aid in list(self.dash_rat_show):
            if aid not in self.animal_ids:
                del self.dash_rat_show[aid]

    def _dash_span_pref(self) -> int:
        """Persisted trend-window length in days (clamped to [1, cap]); default
        14. Only the length persists - _build re-anchors To to today so we never
        reopen on a stale week."""
        try:
            span = int(self._load_prefs().get("dash_span_days",
                                              _DASH_DEFAULT_SPAN_DAYS))
        except (TypeError, ValueError):
            span = _DASH_DEFAULT_SPAN_DAYS
        return max(1, min(span, _DASH_MAX_SPAN_DAYS))

    def _dash_quick_fill(self, days: int) -> None:
        """Set the range to the last ``days`` ending today, then refresh."""
        today = dt.date.today()
        self.dash_from.set((today - dt.timedelta(days=days - 1)).isoformat())
        self.dash_to.set(today.isoformat())
        self._refresh_dashboard()

    def _dash_window(self) -> Optional[tuple]:
        """Validated ``(from_iso, to_iso)`` from the entries, or None (with a
        status message) if either isn't a date, From > To, or the span exceeds
        the cap. Persists the span length on success."""
        start = self.dash_from.get()
        end = self.dash_to.get()
        for label, value in (("From", start), ("To", end)):
            if not _is_iso_date(value):
                self._set_status(f"Dashboard {label} '{value}' must be "
                                 "YYYY-MM-DD.")
                return None
        d0 = dt.date.fromisoformat(start)
        d1 = dt.date.fromisoformat(end)
        if d0 > d1:
            self._set_status("Dashboard From date must be on or before To.")
            return None
        span = (d1 - d0).days + 1
        if span > _DASH_MAX_SPAN_DAYS:
            self._set_status(f"Dashboard range {span} days exceeds the "
                             f"{_DASH_MAX_SPAN_DAYS}-day cap; narrow it.")
            return None
        self._save_prefs(dash_span_days=span)
        return start, end

    def _refresh_dashboard(self) -> None:
        window = self._dash_window()
        if window is None:
            # Keep the last good view rather than reading against a mis-typed
            # range (which would silently show every rat as "not logged"); #14.
            return
        start, end = window
        self._sync_dash_toggles()
        for w in (*self.dash_strip.winfo_children(),
                  *self.dash_body.winfo_children()):
            w.destroy()
        # Drop the previous chart canvas reference (its Tk widget was just
        # destroyed); the combined chart repopulates this per refresh.
        self._dash_canvases = []
        # The To date is the "as of" anchor for each rat's current status.
        # Retired rats never raise the not-logged alarm, even when shown
        # (ADR-0242).
        on_duty = self._for_profile(
            animals.active_ids(self.saved_roster) if self.saved_roster
            else list(self.animal_ids))
        missing = dashboard.not_logged_today(self._water_daily, on_duty, end)
        for aid in self.animal_ids:
            self._dashboard_status_row(self.dash_strip, aid, end,
                                       missing.get(aid),
                                       retired=aid not in on_duty)
        self._trend_chart_combined(self.dash_body, start, end)

    def _dashboard_status_row(self, parent, aid: str, date: str,
                              missing: Optional[str],
                              retired: bool = False) -> None:
        """One compact row per rat: a show/hide toggle + colour swatch (matching
        its trace) followed by today's welfare status and water intake."""
        row = ttk.Frame(parent)
        row.pack(side="top", fill="x", anchor="w")
        colour = self._rat_color(aid)
        ttk.Checkbutton(row, variable=self.dash_rat_show[aid],
                        command=self._refresh_dashboard).pack(side="left")
        tk.Label(row, text="  ", background=colour).pack(side="left", padx=(0, 4))
        ttk.Label(row, text=aid, width=9).pack(side="left")
        if retired:
            ttk.Label(row, text="Retired (not on the daily checks)",
                      foreground="#888").pack(side="left")
            return

        status = dashboard.weight_status(self._water_daily, aid, date)
        pct_val = status["pct_baseline"]
        below = f" \u00b7 below {dashboard.THRESHOLD_LABEL}"
        if self._water_daily_problem:
            line, fg = "Alert: daily table unreadable", "#9C0006"
        elif missing and not status["ad_lib"]:
            line = f"Alert: {missing} ({date})"
            fg = "#9C0006"
        elif status["weight_g"] is not None and (
                not status["baseline_g"] or pct_val is None):
            prefix = "Ad lib \u00b7 " if status["ad_lib"] else ""
            line = (f"{prefix}Weight {status['weight_g']:g} g \u00b7 baseline unavailable "
                    f"({date})")
            fg = "#9a6700"
        elif status["ad_lib"]:
            # Off-restriction day: no not-weighed alarm; show the weight if it
            # happens to be recorded (ADR-0100).
            if pct_val is None:
                line = "Ad lib (off restriction)"
            else:
                flag = below if status["below_threshold"] else ""
                line = (f"Ad lib \u00b7 weight {pct_val * 100:.1f}% of "
                        f"baseline{flag}")
            fg = "#9C0006" if status["below_threshold"] else "#2451b3"
        elif pct_val is None:
            line = f"Weight not recorded ({date})"
            fg = "#9C0006"
        else:
            pct = pct_val * 100
            flag = below if status["below_threshold"] else ""
            deficit = status["grams_to_threshold"] or 0.0
            need = (f" (needs +{deficit:.1f} g to reach "
                    f"{dashboard.THRESHOLD_LABEL})" if deficit else "")
            line = f"Weight {pct:.1f}% of baseline{flag}{need}"
            fg = "#9C0006" if status["below_threshold"] else "#1a7f37"
        ttk.Label(row, text=line, foreground=fg).pack(side="left")

        # Known water by source and the estimated remaining supplement (or why
        # there is none), from the same calculation as the Stop line
        # (docs/decisions/0313). End dates other than today are history: no
        # remaining supplement, matching the Daily entry panel.
        result = self._day_water(aid, date)
        wb = dashboard.water_breakdown(result.sources())
        partial = result.partial
        if wb["sources"]:
            parts = " + ".join(f"{n} {ml:g}" for n, ml in wb["sources"])
            water = (f"   Water (mL): {parts} = {result.total_ml:.2f}"
                     + (" \u00b7 partial" if partial else ""))
        else:
            water = "   Water: incomplete evidence" if partial else "   Water: none recorded"
        ttk.Label(row, text=water, foreground="#555").pack(side="left")
        if date != _today_iso():
            return
        if result.supplement_ml is not None:
            text = (f" \u00b7 estimated remaining supplement "
                    f"{result.supplement_ml:.2f} mL")
            fg = "#1a7f37"
        else:
            text = (" \u00b7 remaining supplement unavailable: "
                    + "; ".join(result.reasons()))
            fg = "#9a6700"
        ttk.Label(row, text=text, foreground=fg).pack(side="left")

    def _identity_correction_dialog(self) -> None:
        """Log a decision about whose session this is (docs/decisions/0313):
        disputed (counts for neither animal and flags both), confirmed (counts
        once for the corrected animal) or cleared (back to the recorded
        animal). Append-only; the recording and its summary are never edited."""
        row = self._session_row_by_item and next(
            (r for r in self._session_row_by_item.values()
             if r.get("session_id", "") == self.current_session_id), None)
        if not self.current_session_id or not row:
            messagebox.showinfo("Choose a session",
                                "Select a session in the list first.")
            return
        operator = self._require_operator()
        if operator is None:
            return
        recorded = str(row.get("animal", "")).strip()
        dlg = tk.Toplevel(self.root)
        dlg.title("Review animal ID")
        dlg.transient(self.root)
        dlg.grab_set()
        decisions = {
            "Disputed: count for neither animal": identity_corrections.DISPUTED,
            "Confirmed: belongs to the other animal":
                identity_corrections.CONFIRMED,
            "Cleared: belongs to the recorded animal":
                identity_corrections.CLEARED,
        }
        v_status = tk.StringVar(value=next(iter(decisions)))
        v_animal = tk.StringVar()
        ttk.Label(dlg, text=f"Session {self.current_session_id} was recorded "
                  f"for animal {recorded}.", wraplength=460).grid(
            row=0, column=0, columnspan=2, padx=8, pady=(8, 4), sticky="w")
        ttk.Label(dlg, text="Decision").grid(row=1, column=0, sticky="e", padx=6, pady=3)
        ttk.Combobox(dlg, textvariable=v_status, state="readonly", width=38,
                     values=list(decisions)).grid(
            row=1, column=1, sticky="w", padx=6)
        ttk.Label(dlg, text="Other animal ID").grid(row=2, column=0, sticky="e",
                                                    padx=6, pady=3)
        ttk.Combobox(dlg, textvariable=v_animal, width=14,
                     values=self.all_animal_ids).grid(row=2, column=1, sticky="w", padx=6)
        ttk.Label(dlg, text="Evidence").grid(row=3, column=0, sticky="ne", padx=6, pady=3)
        evidence = tk.Text(dlg, width=44, height=4, wrap="word")
        evidence.grid(row=3, column=1, padx=6, pady=3)
        ttk.Label(dlg, foreground="#555", wraplength=460, text=(
            "Disputed: the session's water counts for neither animal until "
            "resolved, and both show a flag. Confirmed: it counts once, for "
            "the other animal. Cleared: back to the recorded animal. Each "
            "decision is added to the corrections log; the recording itself "
            "is never edited. This is not a roster rename."),
        ).grid(row=4, column=0, columnspan=2, padx=8, pady=4, sticky="w")

        def _ok() -> None:
            registry = animals.AnimalRegistry(self.saved_roster)
            event = {"session_id": self.current_session_id,
                     "status": decisions.get(v_status.get(), v_status.get()),
                     "original_animal": recorded,
                     "corrected_animal": v_animal.get().strip(),
                     "operator": operator,
                     "evidence": evidence.get("1.0", "end").strip()}
            try:
                identity_corrections.append_event(event, registry=registry)
            except (ValueError, RecordsFileError) as exc:
                messagebox.showwarning("Not saved", str(exc), parent=dlg)
                return
            dlg.destroy()
            # Every water figure that may include this session is re-read.
            self._reread_water()
            self._set_status(f"Animal ID decision saved for "
                             f"{self.current_session_id} by {operator}.")

        btns = ttk.Frame(dlg)
        btns.grid(row=5, column=0, columnspan=2, pady=(6, 8))
        ttk.Button(btns, text="Save decision", command=_ok).pack(side="left")
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(
            side="left", padx=(6, 0))
        dlg.wait_window()

    def _roster_target(self, aid: str, roster: Optional[list] = None) -> Optional[float]:
        """The animal's daily water target (mL) from ``roster`` (default the
        roster as loaded), or None."""
        for rec in self.saved_roster if roster is None else roster:
            if rec.get("id") == aid:
                try:
                    value = float(rec.get("daily_water_ml"))
                except (TypeError, ValueError):
                    return None
                return value if value > 0 else None
        return None

    def _day_water(self, aid: str, date: str) -> daily_water.DayWater:
        """One animal's day read from the recording folders, the daily table
        file and the identity corrections - the same inputs and calculation
        as the Stop line, so a registry CSV that is behind cannot show a
        different figure. A folder, table or corrections file that cannot be
        read withholds the estimate; the known amounts still show
        (docs/decisions/0312, 0313). One folder scan per date per refresh."""
        cache = self.__dict__.setdefault("_day_rows_cache", {})
        # Keyed by the day it was read too: nothing read before midnight is
        # reused after it.
        key = (date, _today_iso())
        if key not in cache:
            self.__dict__.setdefault("_water_read_at", {})[date] = \
                dt.datetime.now().strftime("%H:%M")
            try:
                roots = [str(p) for p in phase3_recordings_roots()]
            except Exception as exc:
                cache[key] = ([], [f"recordings roots unknown ({exc})"])
            else:
                cache[key] = today_water.day_rows(date, roots, daily=self.daily)
        # The roster file as saved now, not as loaded: a rename in another
        # window adds an alias the daily rows and sessions may use (ADR-0321).
        problems = []
        try:
            roster = animals.load_records_for_write(self.animals_path)
        except Exception as exc:
            roster = self.saved_roster
            problems.append(f"roster could not be read ({exc})")
        registry = animals.AnimalRegistry(roster) if roster else None
        normalizer = registry.normalize if registry else None
        canonical = (normalizer(aid) if normalizer else None) or aid
        # This profile's folders hold only its own rats' sessions: an estimate
        # for a rat reassigned since loading would leave out the new owner's.
        if not self._owned_now(aid):
            problems.append(f"{aid} is no longer assigned to experimenter profile "
                            f"{self.experimenter} in the saved roster (Reload)")
        return today_water.today(
            aid, date, roots=(), daily_path=self.daily_path,
            target_ml=self._roster_target(canonical, roster), normalize=normalizer,
            extra_problems=problems, rows_and_problems=cache[key])

    def _corrections_state(self) -> tuple:
        """``(corrections, problem)`` in force, re-read when the file changes.
        ``problem`` is "" when the log is absent or usable."""
        path = identity_corrections.default_path()
        try:
            stamp = os.path.getmtime(path)
        except OSError:
            stamp = None
        cached = self.__dict__.get("_corrections_cache")
        if cached is None or cached[0] != stamp:
            found, bad = identity_corrections.load_checked(path)
            cached = (stamp, ({} if bad else found), bad)
            self._corrections_cache = cached
        return cached[1], cached[2]

    def _corrections(self) -> Optional[Dict[str, Any]]:
        """The identity corrections in force, or None when the log exists but
        cannot be used: then no screen may fall back to the original animal
        (docs/decisions/0313); the day figures say why via ``_day_water``."""
        found, bad = self._corrections_state()
        return None if bad else found

    def _water_trend(self, aid: str, start: str, end: str
                     ) -> Optional[List[Dict[str, Any]]]:
        """The Weight & water chart's daily water bars, or None when the
        identity corrections cannot be used (the bars would credit a moved
        session to its original animal).

        The core's trend picks the dates (ad-lib days excluded, ADR-0100); each
        figure is the same day account the Daily entry history shows
        (``_history_water``), so the two cannot disagree. A date whose
        sessions are not all in the session list is returned with
        ``total_ml`` None and the reason in ``withheld`` rather than as a
        smaller amount (docs/decisions/0337)."""
        corrections = self._corrections()
        if corrections is None:
            return None
        dates = [r["date"] for r in dashboard.water_ml_trend(
            self._water_daily, self._water_sessions, aid, end, start_date=start,
            corrections=corrections)]
        today = _today_iso()
        if start <= today <= end and today not in dates \
                and not self._water_daily.conflict(aid, today) \
                and not daily_log.is_ad_lib(self._water_daily.for_date(aid, today)):
            if self._day_water(aid, today).session_ids:
                dates.append(today)
        out: List[Dict[str, Any]] = []
        for date in sorted(dates):
            account, problem = self._history_water(aid, date)
            if account is None:
                return None
            partial = account.partial
            out.append({"date": date,
                        "total_ml": None if problem else account.total_ml,
                        "withheld": problem, "partial": partial})
        return out

    def _enabled_dash_rats(self) -> List[str]:
        return [aid for aid in self.animal_ids
                if self.dash_rat_show.get(aid) and self.dash_rat_show[aid].get()]

    def _trend_chart_combined(self, parent, start: str, end: str) -> None:
        """One shared chart overlaying each enabled rat's % baseline line over the
        ``[start, end]`` window on a TRUE date x-axis (so the 7-day rhythm reads
        as even spacing, gaps show as gaps). Two shading layers sit behind the
        lines: a faint calendar-weekend reference and solid ad-lib bands where
        the data marks off-restriction (union across enabled rats; ADR-0100).
        Per-rat colour, markers, red below the threshold, endpoint label, one
        dashed threshold line. The optional water-mL overlay draws only for a solo rat (see
        docs/decisions/0087). Falls back to text if matplotlib is unavailable."""
        enabled = self._enabled_dash_rats()
        series = {}
        for aid in enabled:
            trend = dashboard.weight_trend(self._water_daily, aid, end,
                                           start_date=start)
            pts = [(t["date"], t["pct_baseline"] * 100.0) for t in trend
                   if t.get("pct_baseline") is not None]
            if pts:
                series[aid] = pts
        if not series:
            msg = ("no rats selected" if not enabled
                   else "not enough data to plot")
            ttk.Label(parent, text=f"% baseline {start} to {end}:  ({msg})",
                      foreground="#555").pack(side="top", anchor="w", pady=(4, 0))
            return
        try:
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
            from matplotlib.figure import Figure
            import matplotlib.dates as mdates
        except ImportError:
            self._trend_text_fallback(parent, series)
            return

        thr = dashboard.BELOW_THRESHOLD * 100.0

        fig = Figure(figsize=(6.4, 3.0), dpi=100)
        fig.subplots_adjust(left=0.10, right=0.88, top=0.93, bottom=0.16)
        ax = fig.add_subplot(111)
        ax.xaxis_date()

        def _num(d: dt.date) -> float:
            return mdates.date2num(d)

        # Two-layer shading behind everything (bands centred on their days, so
        # extend half a day each side). Only the first band of each kind carries
        # a legend label to avoid duplicate legend entries.
        first = True
        for s, e in dashboard.weekend_spans(start, end):
            ax.axvspan(_num(s) - 0.5, _num(e) + 0.5, color="#000000",
                       alpha=0.05, lw=0, zorder=0,
                       label="weekend" if first else None)
            first = False
        first = True
        for s, e in dashboard.ad_lib_spans(self._water_daily, enabled, start, end):
            ax.axvspan(_num(s) - 0.5, _num(e) + 0.5, color="#ff7f0e",
                       alpha=0.15, lw=0, zorder=0,
                       label="ad-lib" if first else None)
            first = False

        # Water overlay only makes sense for one rat (twin-axis bars for several
        # would be unreadable), so require an exact solo selection.
        if self.dash_show_water.get() and len(enabled) == 1:
            aid = enabled[0]
            wt = self._water_trend(aid, start, end)
            if wt is None:
                ax.text(0.01, 0.97, "Water not shown: the identity corrections "
                        "file cannot be read", transform=ax.transAxes,
                        fontsize=7, color="#9C0006", va="top")
            else:
                shown = [r for r in wt if r["total_ml"] is not None]
                not_reread = [r for r in wt if r["total_ml"] is None
                              and r.get("withheld") == NOT_REREAD]
                withheld = [r for r in wt if r["total_ml"] is None
                            and r.get("withheld") != NOT_REREAD]
                if shown:
                    axw = ax.twinx()
                    for r in shown:
                        axw.bar(_num(dt.date.fromisoformat(r["date"])),
                                r["total_ml"], color="#7fb3d5", alpha=0.30,
                                width=0.6, zorder=0,
                                hatch="//" if r["partial"] else None)
                    axw.set_ylabel("Daily water (mL)", fontsize=8,
                                   color="#4a789c")
                    axw.tick_params(axis="y", labelsize=7, colors="#4a789c")
                    axw.set_ylim(0, max(r["total_ml"] for r in shown) * 1.25
                                 or 1.0)
                notes = []
                if any(r["partial"] for r in shown):
                    notes.append("hatched = known amounts only")
                if withheld and self.on_disk_sessions is None:
                    notes.append(f"{len(withheld)} date(s) not shown: recording "
                                 "folders could not be reached")
                elif withheld:
                    notes.append(f"{len(withheld)} date(s) not shown: session "
                                 "list behind (Update session list & reports)")
                if not_reread:
                    notes.append(f"{len(not_reread)} date(s) not shown: "
                                 "recordings not re-read since "
                                 f"{self.on_disk_scanned_on} (Update chart)")
                if notes:
                    ax.text(0.01, 0.97, "Water: " + "; ".join(notes),
                            transform=ax.transAxes, fontsize=7,
                            color="#9a6700", va="top")

        ax.axhline(thr, color="#9C0006", lw=1.0, ls="--", alpha=0.7, zorder=1)
        all_y = [y for pts in series.values() for _, y in pts]
        for aid, pts in series.items():
            colour = self._rat_color(aid)
            xs = [dt.date.fromisoformat(d) for d, _ in pts]
            ys = [y for _, y in pts]
            ax.plot(xs, ys, color=colour, lw=1.6, marker="o", ms=3.5,
                    label=f"Rat {aid}", zorder=2)
            below = [(x, y) for x, y in zip(xs, ys) if y < thr]
            if below:
                ax.scatter([x for x, _ in below], [y for _, y in below],
                           s=22, color="#9C0006", zorder=4)
            ax.annotate(f"{ys[-1]:.0f}%", (xs[-1], ys[-1]),
                        textcoords="offset points", xytext=(4, 2), fontsize=7,
                        color=colour)

        lo = min(min(all_y), thr) - 2
        hi = max(max(all_y), 100.0) + 2
        ax.set_ylim(lo, hi)
        ax.set_ylabel("% baseline", fontsize=8)
        ax.tick_params(axis="y", labelsize=7)
        # Honour the requested window (not just the data range) and pad half a
        # day each side so end markers/bands aren't clipped.
        ax.set_xlim(_num(dt.date.fromisoformat(start)) - 0.5,
                    _num(dt.date.fromisoformat(end)) + 0.5)
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=8))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
        for lbl in ax.get_xticklabels():
            lbl.set_fontsize(7)
        ax.grid(True, axis="y", alpha=0.15)
        ax.legend(fontsize=7, loc="lower left", framealpha=0.6, ncol=2)

        # Caption so the shading is self-explanatory without a manual.
        ttk.Label(parent,
                  text="Shaded: grey = calendar weekend, orange = ad-lib "
                       "(off-restriction) days.",
                  foreground="#777").pack(side="bottom", anchor="w")

        canvas = FigureCanvasTkAgg(fig, master=parent)
        canvas.draw()
        canvas.get_tk_widget().pack(side="top", fill="both", expand=True,
                                    pady=(4, 0))
        # Keep a reference so the canvas isn't garbage-collected before redraw.
        self._dash_canvases.append(canvas)

    def _trend_text_fallback(self, parent, series: Dict[str, list]) -> None:
        """Text summary used only when matplotlib can't be imported."""
        ttk.Label(parent, text="14-day % baseline (matplotlib unavailable):",
                  foreground="#555").pack(side="top", anchor="w", pady=(4, 0))
        for aid, pts in series.items():
            first_d, first_y = pts[0]
            last_d, last_y = pts[-1]
            ttk.Label(parent, foreground=self._rat_color(aid),
                      text=f"Rat {aid}:  {first_d} {first_y:.0f}%  ->  "
                           f"{last_d} {last_y:.0f}%").pack(side="top", anchor="w")

    # ---------------------------------------------------------------- refresh
    def _registry_built_str(self) -> str:
        """When session_registry.csv was last built, human-readable: the v2
        header's ``built_at`` when present (what the BUILD recorded), else the
        file's modification time (a v1 file), else "never"."""
        built = (getattr(self, "registry_meta", None) or
                 session_registry.BuildMeta()).built_at
        if built:
            try:
                return dt.datetime.fromisoformat(built).strftime("%Y-%m-%d %H:%M")
            except ValueError:
                return built
        m = self._file_mtime(self.registry_path)
        if m is None:
            return "never"
        return dt.datetime.fromtimestamp(m).strftime("%Y-%m-%d %H:%M")

    def _refresh_status_banner(self) -> None:
        """Show session-list freshness and possible edits in either workbook."""
        # Fold the staleness signals into one tested struct (core:
        # records_edits.registry_staleness) and just render it here.
        changed = getattr(self, "_changed_copies", set())
        st = records_edits.registry_staleness(
            getattr(self, "on_disk_sessions", None),
            [r.get("session_id", "") for r in self.registry_rows
             if r.get("session_id", "").strip() not in changed],
            getattr(self, "ignored_sessions", set()),
            len(self.registry_rows),
            self._excel_has_unsynced_edits())
        reg = (f"Session list: {st.n_indexed} session"
               f"{'' if st.n_indexed == 1 else 's'} "
               f"\u00b7 updated {self._registry_built_str()}")
        problems = getattr(self, "_scan_problems", {})
        if problems:
            reason = problems.get("", "unreadable session")
            reg += f" \u00b7 recording scan incomplete: {reason}"
        elif not st.roots_seen:
            reg += " \u00b7 recording folders could not be reached"
        if st.stale:
            k = len(st.unindexed)
            reg += (f" \u00b7 outdated: {k} recording{'' if k == 1 else 's'} "
                    "missing or indexed from a different copy \u2014 use Update session list "
                    "& reports (Data management)")
        excel = ("Check Excel edits before updating reports" if st.excel_unsynced
                 else "Excel: no changes detected")
        self.banner_var.set(reg + "   |   " + excel)
        self.banner.configure(foreground=(
            "#9a6700" if st.warn or not st.roots_seen or problems
            else "#555"))
        problem = getattr(self, "roster_problem", "")
        if problem:
            self.banner_var.set(problem + "   |   " + self.banner_var.get())
            self.banner.configure(foreground="#b00020")
        self._refresh_git_label()

    # ---- Commit records (ADR-0155) ---------------------------------------
    def _git_run(self) -> records_git.GitRun:
        """A git runner bound to the resources repo (the folder the records
        files live in)."""
        return records_git.git_runner(str(animals.resources_root()))

    def _records_git_status(self) -> records_git.RecordsStatus:
        return records_git.records_status(
            self._git_run(), records_changelog.load_entries(self.changelog_path))

    def _refresh_git_label(self) -> None:
        """The toolbar's 'N records edits not yet committed' label."""
        st = self._records_git_status()
        if not st.ok:
            self.git_var.set("Shared records: Git unavailable, commit state "
                             "unknown")
            self.git_label.configure(foreground="#9a6700")
            return
        n = len(st.pending)
        if n:
            self.git_var.set(f"Shared records: {n} saved edit"
                             f"{'' if n == 1 else 's'} not yet committed "
                             "(all editors and animals)")
            self.git_label.configure(foreground="#9a6700")
        elif st.records_changed:
            self.git_var.set("Shared records: files changed, not yet committed")
            self.git_label.configure(foreground="#9a6700")
        else:
            self.git_var.set("Shared records: all saved edits committed "
                             "on this PC")
            self.git_label.configure(foreground="#555")

    def _on_commit_records(self) -> None:
        """Stage only the records files and commit them to the resources repo,
        after the operator has seen (and may edit) the generated message."""
        if self._busy:
            messagebox.showinfo("Busy", "Wait for the running build to finish.")
            return
        if self._has_unsaved() and not messagebox.askyesno(
                "Unsaved edits",
                "You have unsaved edits - they are not on disk, so they will "
                "NOT be in this commit:\n\n" + self._unsaved_summary()
                + "\n\nCommit what is already saved anyway?", default="no"):
            return
        st = self._records_git_status()
        why = records_git.refusal(st)
        if why:
            (messagebox.showinfo if why.startswith("Nothing")
             else messagebox.showwarning)("Commit records", why)
            self._refresh_git_label()
            return
        message = records_git.build_message(st.pending, st.records_changed)
        self._commit_dialog(st, message)

    def _commit_dialog(self, st: records_git.RecordsStatus,
                       message: str) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("Review & commit shared records")
        dlg.transient(self.root)
        frm = ttk.Frame(dlg, padding=10)
        frm.pack(fill="both", expand=True)
        files = ", ".join(os.path.basename(p) for p in st.records_changed)
        ttk.Label(frm, wraplength=560, text=(
            f"Shared record files to commit: {files}\n\n"
            "This commits every saved edit in these files, by all editors and "
            "for all animals, not only your profile's. Only these files are "
            "staged. The commit stays on this PC: nothing is pushed, and no "
            "recordings are copied or verified. Edits saved later need "
            "another commit.\n\nEdit the message if you like, then Commit."),
                  justify="left").pack(anchor="w")
        txt = tk.Text(frm, width=76, height=14, wrap="word")
        txt.pack(fill="both", expand=True, pady=(6, 6))
        txt.insert("1.0", message)
        btns = ttk.Frame(frm)
        btns.pack(fill="x")

        def _do_commit() -> None:
            msg = txt.get("1.0", "end").strip() + "\n"
            if not msg.strip():
                messagebox.showwarning("Commit records",
                                       "The commit message is empty.")
                return
            # Re-query right before committing so a file staged in between
            # (another window, a terminal) is caught by the same refusal.
            fresh = self._records_git_status()
            result = records_git.commit_records(self._git_run(), fresh, msg)
            dlg.destroy()
            if result.ok:
                messagebox.showinfo("Commit records", result.summary)
                self._set_status(result.summary)
            else:
                messagebox.showerror("Commit records", result.summary)
            self._refresh_git_label()

        ttk.Button(btns, text="Commit", command=_do_commit).pack(side="right")
        ttk.Button(btns, text="Cancel",
                   command=dlg.destroy).pack(side="right", padx=(0, 6))
        dlg.grab_set()
        txt.focus_set()

    def _refresh_all(self) -> None:
        self._reopen_daily()
        self._refresh_sessions()
        self._refresh_roster()
        self._refresh_dashboard()
        self._refresh_status_banner()

    # ------------------------------------------------------- prefs / mtimes
    def _load_prefs(self) -> dict:
        """The small machine-local GUI-pref dict (best-effort; {} if absent)."""
        try:
            with open(_PREFS_PATH, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_prefs(self, **updates) -> None:
        """Merge ``updates`` into the pref file, preserving the other keys."""
        prefs = self._load_prefs()
        prefs.update(updates)
        try:
            with open(_PREFS_PATH, "w", encoding="utf-8") as fh:
                json.dump(prefs, fh, indent=2)
        except OSError:
            pass

    @staticmethod
    def _file_mtime(path: str) -> Optional[float]:
        try:
            return os.path.getmtime(path)
        except OSError:
            return None

    # ---- recording roots (tracked project config; ADR-0156) ---------------
    def _load_roots(self) -> None:
        """Refresh the scan roots from tmaze.paths (the tracked config, with the
        env override for archives honoured the same way the CLI does)."""
        self.recordings_root = str(scan_primary_root())
        self.recordings_archives = [str(p) for p in phase3_recordings_archives()]

    def _migrate_roots_prefs(self) -> None:
        """One-time move of the recordings folders out of the machine-local pref
        file into the tracked host/recordings_roots.json (ADR-0156).

        A pref value is carried over only when the config has nothing for that
        slot, so a config someone already committed is never overwritten by a
        stale pref; either way the legacy keys are removed so the pref file
        can't silently disagree with the config later."""
        prefs = self._load_prefs()
        if not any(k in prefs for k in _LEGACY_ROOT_PREF_KEYS):
            return
        cfg = read_recordings_roots_config()
        primary = cfg["primary"]
        archives = list(cfg["archives"])
        old_root = str(prefs.get("recordings_root") or "").strip()
        if old_root and not primary and os.path.normcase(os.path.normpath(
                old_root)) != os.path.normcase(os.path.normpath(
                str(scan_primary_root()))):
            primary = os.path.normpath(old_root)
        old_arch = prefs.get("recordings_archives")
        if isinstance(old_arch, list) and not archives:
            archives = [os.path.normpath(p.strip()) for p in old_arch
                        if isinstance(p, str) and p.strip()]
        if (primary, archives) != (cfg["primary"], cfg["archives"]):
            try:
                write_recordings_roots_config(primary, archives)
            except OSError:
                return  # keep the prefs; try again next start
        for k in _LEGACY_ROOT_PREF_KEYS:
            prefs.pop(k, None)
        try:
            with open(_PREFS_PATH, "w", encoding="utf-8") as fh:
                json.dump(prefs, fh, indent=2)
        except OSError:
            pass

    def _save_roots(self, primary: Optional[str], archives: List[str]) -> bool:
        """Write the tracked roots config; False (after telling the user) if the
        file could not be written."""
        try:
            write_recordings_roots_config(primary, archives)
        except OSError as e:
            messagebox.showerror(
                "Could not save recordings folders",
                f"{recordings_roots_config_path()}\n{e}")
            return False
        self._load_roots()
        return True

    def _profile_label(self) -> str:
        if self.experimenter:
            return f"Experimenter profile: {self.experimenter}"
        return "No profile"

    def _recordings_summary(self) -> str:
        """The recordings-bar label: the primary root, plus a "(+N archived)"
        suffix when archive roots are configured (and a note when the env var
        is overriding the tracked archive list for this process)."""
        n = len(self.recordings_archives)
        s = self.recordings_root
        if n:
            s += f"   (+{n} archived)"
        if archives_env_override() is not None:
            s += "   [archives from TMAZE_RECORDINGS_ARCHIVES]"
        return s

    def _workbook_versions(self) -> Dict[str, Optional[str]]:
        return {name: _workbook_digest(os.path.join(self.records_dir, name))
                for name in _EDITABLE_SHEETS}

    def _workbooks_to_check(self, versions: Dict[str, Optional[str]]) -> List[str]:
        # First run, lost preferences and the old daily-only timestamp do
        # not establish that these editable sheets were imported (ADR-0347).
        synced = self._load_prefs().get("workbook_digests")
        if not isinstance(synced, dict):
            synced = {}
        return [name for name, version in versions.items()
                if version is not None and version != synced.get(name)]

    def _excel_has_unsynced_edits(self) -> bool:
        try:
            return bool(self._workbooks_to_check(self._workbook_versions()))
        except OSError:
            return True

    def _on_pick_recordings(self) -> None:
        start = self.recordings_root if os.path.isdir(self.recordings_root) else None
        chosen = filedialog.askdirectory(
            title="Select the Phase 3 recordings folder to scan",
            initialdir=start)
        if not chosen:
            return
        # Store null when the pick IS the rig's write folder, so the config
        # keeps following that machine setting instead of freezing a copy.
        picked = os.path.normpath(chosen)
        primary: Optional[str] = picked
        if os.path.normcase(picked) == os.path.normcase(
                os.path.normpath(str(phase3_recordings_root()))):
            primary = None
        if not self._save_roots(primary, read_recordings_roots_config()["archives"]):
            return
        self.rec_root_var.set(self._recordings_summary())
        self._set_status(f"Recordings folder set to {self.recordings_root} "
                         f"(saved to {os.path.basename(str(recordings_roots_config_path()))}; "
                         "commit it with the code). Click Generate files to re-scan.")

    def _on_manage_archives(self) -> None:
        """Add/remove read-only ARCHIVE recordings roots (older sessions moved off
        the rig disk; docs/decisions/0113). These are scanned in ADDITION to the
        primary folder on the next Generate; the rig still writes only to the
        primary. Changes persist immediately."""
        dlg = tk.Toplevel(self.root)
        dlg.title("Archive recordings folders")
        dlg.transient(self.root)
        dlg.grab_set()
        ttk.Label(
            dlg, wraplength=460, justify="left",
            text=("Extra, read-only folders where older sessions were moved when "
                  "the rig disk filled. They are scanned in addition to the "
                  "primary recordings folder when you click 'Generate files'. "
                  "Point each at a 'phase3_recordings' folder.")).pack(
            side="top", anchor="w", padx=10, pady=(10, 6))

        wrap = ttk.Frame(dlg)
        wrap.pack(side="top", fill="both", expand=True, padx=10)
        lb = tk.Listbox(wrap, height=6, width=64)
        for p in self.recordings_archives:
            lb.insert("end", p)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=lb.yview)
        lb.configure(yscrollcommand=vsb.set)
        lb.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        def _add() -> None:
            chosen = filedialog.askdirectory(
                title="Select an archive phase3_recordings folder", parent=dlg)
            if not chosen:
                return
            norm = os.path.normpath(chosen)
            existing = {os.path.normcase(lb.get(i)) for i in range(lb.size())}
            if os.path.normcase(norm) in existing:
                return
            lb.insert("end", norm)

        def _remove() -> None:
            for i in reversed(lb.curselection()):
                lb.delete(i)

        btns = ttk.Frame(dlg)
        btns.pack(side="top", fill="x", padx=10, pady=(6, 0))
        ttk.Button(btns, text="Add folder...", command=_add).pack(side="left")
        ttk.Button(btns, text="Remove selected", command=_remove).pack(
            side="left", padx=(6, 0))

        def _save() -> None:
            paths = [lb.get(i) for i in range(lb.size())]
            if not self._save_roots(read_recordings_roots_config()["primary"],
                                    paths):
                return
            self.rec_root_var.set(self._recordings_summary())
            n = len(paths)
            self._set_status(
                f"{n} archive folder{'' if n == 1 else 's'} saved to "
                f"{os.path.basename(str(recordings_roots_config_path()))} "
                "(commit it with the code). Click Generate files to re-scan.")
            dlg.destroy()

        foot = ttk.Frame(dlg)
        foot.pack(side="bottom", fill="x", padx=10, pady=10)
        ttk.Button(foot, text="Save", command=_save).pack(side="left")
        ttk.Button(foot, text="Cancel", command=dlg.destroy).pack(
            side="left", padx=(6, 0))

    # ---------------------------------------------------------------- actions
    def _on_reload(self) -> None:
        discard_rig = self.rig_tab.has_unsaved()
        if self._has_unsaved() and not self._confirm_discard(
                "Reloading replaces them with the saved records"):
            return
        self._daily_dirty = False
        self._reset_annotation_modified()
        self._load_data()
        self._declined_mtimes = {}
        self._refresh_files_warning()
        self.d_animal["values"] = self.animal_ids
        self._sync_filter_values()
        self._refresh_all()
        if self.rig_tab.reload(discard=discard_rig):
            self._set_status("Reloaded saved records.")
        else:
            self._set_status("Other records reloaded. Rig log reload failed; rig note kept.")

    def _on_toggle_retired(self) -> None:
        """Show or hide retired rats in the daily views (ADR-0242). Only the
        lists change; the records on disk are not touched."""
        self.show_retired = bool(self.show_retired_var.get())
        self._save_prefs(show_retired=self.show_retired)
        self.animal_ids = self._for_profile(
            animals.active_ids(self.saved_roster, self.show_retired)
            if self.saved_roster else list(self.all_animal_ids))
        self.d_animal["values"] = self.animal_ids
        self._sync_filter_values()
        self._refresh_daily_table()
        self._refresh_dashboard()

    def _on_ctrl_s(self) -> None:
        """Ctrl+S: save the daily record when the Daily entry tab is in front."""
        try:
            current = self.nb.tab(self.nb.select(), "text")
        except tk.TclError:
            current = ""
        if current == "Daily entry":
            self._save_daily()
        elif current == "Sessions":
            # The Sessions tab saves review notes through its own button; nudge.
            self._set_status("Use 'Save review notes' on the Sessions tab.")

    _WATCHED = (("daily", "daily_log.csv"), ("annot", "session_annotations.csv"),
                ("animals", "animals.json"))

    def _watched_paths(self) -> Dict[str, str]:
        return {"daily": self.daily_path, "annot": self.annot_path,
                "animals": self.animals_path}

    def _refresh_files_warning(self) -> None:
        """The persistent header line naming files changed by another editor
        that this window has not reloaded (docs/decisions/0337)."""
        var = getattr(self, "files_var", None)
        if var is None:
            return
        paths = self._watched_paths()
        stale = [name for key, name in self._WATCHED
                 if key in self._declined_mtimes
                 and file_mtime(paths[key]) != self._mtimes.get(key)]
        if not stale:
            var.set("")
            return
        var.set(", ".join(stale) + (" was" if len(stale) == 1 else " were")
                + " changed by another editor or Excel and this window has not "
                "reloaded. Daily and date-range saves keep the other editor's "
                "values or refuse; roster and review-note saves check before "
                "writing. Use Reload "
                "saved records (Data management) to see the changes.")

    def _poll_files_changed(self) -> None:
        """Notice when another surface (an Excel build, a hand edit, another
        editor) rewrote a records file since we loaded it, and offer to reload.

        Also re-reads the recordings once after midnight.

        A declined prompt does NOT adopt the new modification times: the window
        still holds the old contents, so saves must keep seeing the file as
        changed. Only the declined stamps are remembered, so the same change
        is not asked about again (docs/decisions/0337).

        Skipped while a build is running (it rewrites these files itself) or when
        a prompt is already up. Reschedules itself either way.
        """
        try:
            if self._busy or getattr(self, "_reload_prompt_open", False):
                return
            # After midnight, read the recordings again so no day's water is
            # shown from a scan taken before that day ended (ADR-0337).
            if getattr(self, "on_disk_scanned_on", _today_iso()) != _today_iso():
                self._reread_water()
            paths = self._watched_paths()
            now = {key: file_mtime(path) for key, path in paths.items()}
            changed = [key for key, _name in self._WATCHED
                       if now[key] != self._mtimes.get(key)
                       and now[key] != self._declined_mtimes.get(key, object())]
            if changed:
                self._reload_prompt_open = True
                try:
                    keep = self._has_unsaved()
                    names = ", ".join(name for key, name in self._WATCHED
                                      if key in changed)
                    msg = (f"{names} changed on disk (another editor, an Excel "
                           "build or a hand edit).")
                    if keep:
                        msg += ("\n\nYou have unsaved changes:\n\n"
                                + self._unsaved_summary())
                    msg += "\n\nReload saved records now?"
                    if messagebox.askyesno("Records changed on disk", msg,
                                           default="no" if keep else "yes"):
                        self._on_reload()
                    else:
                        for key in changed:
                            self._declined_mtimes[key] = now[key]
                        self._refresh_files_warning()
                finally:
                    self._reload_prompt_open = False
        finally:
            self.root.after(_FILE_WATCH_MS, self._poll_files_changed)

    def _set_toolbar_enabled(self, enabled: bool) -> None:
        """Grey out (or restore) the toolbar's action buttons - used to lock the
        toolbar while a build runs (QoL - busy-state toolbar)."""
        state = "normal" if enabled else "disabled"
        for btn in getattr(self, "_toolbar_buttons", []):
            try:
                btn.configure(state=state)
            except tk.TclError:
                pass

    def _open_path(self, path: str, what: str) -> None:
        """Open a file/folder with the OS default handler (QoL)."""
        if not os.path.exists(path):
            messagebox.showinfo("Not found",
                                f"{what} does not exist yet:\n{path}")
            return
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except OSError as e:
            messagebox.showwarning("Could not open", f"{what}:\n{e}")

    def _open_records_folder(self) -> None:
        self._open_path(self.records_dir, "The records folder")

    def _open_workbook(self) -> None:
        self._open_path(self.daily_xlsx_path, "The daily workbook")

    @staticmethod
    def _grid_tree_with_scrollbars(container, tree) -> None:
        """Lay a Treeview out with BOTH a vertical and a horizontal scrollbar
        (QoL - the daily/roster tables are wider than the pane)."""
        vsb = ttk.Scrollbar(container, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(container, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        container.rowconfigure(0, weight=1)
        container.columnconfigure(0, weight=1)

    def _attach_heading_tooltips(self, tree, tips: Dict[str, str]) -> None:
        """Show a small hover tip over a Treeview HEADING (QoL). Headings aren't
        separate widgets, so we watch pointer motion and map the region+column to
        the tip text; the popup follows the pointer and hides off the headings."""
        state = {"tip": None, "col": None}

        def hide() -> None:
            if state["tip"] is not None:
                state["tip"].destroy()
                state["tip"] = None
            state["col"] = None

        def on_motion(event) -> None:
            if tree.identify_region(event.x, event.y) != "heading":
                hide()
                return
            col = tree.identify_column(event.x)  # like "#3"
            try:
                cid = tree["columns"][int(col[1:]) - 1]
            except (ValueError, IndexError):
                hide()
                return
            text = tips.get(cid)
            if not text:
                hide()
                return
            if col == state["col"] and state["tip"] is not None:
                state["tip"].wm_geometry(
                    f"+{event.x_root + 12}+{event.y_root + 16}")
                return
            hide()
            state["col"] = col
            tw = tk.Toplevel(tree)
            tw.wm_overrideredirect(True)
            tw.wm_geometry(f"+{event.x_root + 12}+{event.y_root + 16}")
            tk.Label(tw, text=text, background="#ffffe0", relief="solid",
                     borderwidth=1, justify="left", padx=6, pady=3,
                     wraplength=320).pack()
            state["tip"] = tw

        tree.bind("<Motion>", on_motion, add="+")
        tree.bind("<Leave>", lambda _e: hide(), add="+")

    def _confirm_job_with_drafts(self, action: str) -> bool:
        return not self._has_unsaved() or messagebox.askyesno(
            "Unsaved edits",
            f"{action} uses saved files, not these edits:\n\n{self._unsaved_summary()}"
            "\n\nContinue and keep editing? Views will not reload automatically "
            "while edits are unsaved.", default="no")

    def _on_generate(self, *, allow_shrink: bool = False) -> None:
        if not self._confirm_job_with_drafts("Updating reports"):
            return
        try:
            versions = self._workbook_versions()
        except OSError as exc:
            messagebox.showerror("Cannot check Excel edits",
                                 f"Reports not updated. Close Excel and check access:\n{exc}")
            return
        pending = self._workbooks_to_check(versions)
        if pending:
            sheets = "\n".join(f"{name} — {_EDITABLE_SHEETS[name]}" for name in pending)
            if not messagebox.askyesno(
                    "Check Excel edits before replacing workbooks",
                    f"These workbooks changed or have no known sync point:\n\n{sheets}\n\n"
                    "Updating reports will overwrite any unimported edits. Choose No "
                    "to save a copy and check both sheets against the saved records "
                    "before using Import workbook edits.\n\nReplace the workbooks anyway?",
                    default="no"):
                self._set_status("Update cancelled. Workbooks unchanged.")
                return
        self._run_async("Generating files...", lambda: self._do_generate(versions, allow_shrink))

    def _on_import(self) -> None:
        if not self._confirm_job_with_drafts("Importing workbook edits"):
            return
        operator = self._require_operator()
        if operator is None:
            return
        self._run_async("Importing from Excel...",
                        lambda: self._do_import(operator))

    def _on_fit_pending(self) -> None:
        """Fit every un-fit session's video<->firmware clocks (``sync_fit --all``)
        off the UI thread.

        Unlike Generate/Import this touches BUNDLE files (each session's ``sync/``
        artifacts + manifest), not the records CSVs, so it reports on its own path
        (``_drain_fit_queue``) rather than the Generate/Import chain's
        ``_async_done`` - which would wrongly reload records data and re-mark the
        Excel workbook in-sync. Already-fit bundles are skipped; run 'Generate
        files' afterwards to refresh the registry's sync columns
        (docs/decisions/0188)."""
        if self._busy:
            return
        self._busy = True
        self._set_toolbar_enabled(False)
        self._set_status("Fitting pending sessions (video<->firmware clocks)...")

        def worker():
            try:
                proc = subprocess.run(
                    [sys.executable, "-m", "tmaze.tools.sync_fit", "--all"],
                    capture_output=True, text=True, timeout=_FIT_ALL_TIMEOUT_S)
                ok = proc.returncode == 0
                text = (proc.stdout or "").strip() or "(no output)"
                if (proc.stderr or "").strip():
                    text += "\n\nERR:\n" + proc.stderr.strip()
            except (OSError, subprocess.SubprocessError) as e:
                ok, text = False, f"{type(e).__name__}: {e}"
            self._fit_queue.put((ok, text))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(_ASYNC_POLL_MS, self._drain_fit_queue)

    def _drain_fit_queue(self) -> None:
        """Poll the fit-run queue on the UI thread; report when the run finishes.

        A non-zero exit means at least one bundle was ATTEMPTED but its fit failed
        (not a crash) - so it's a "some failed" result, not an error dialog."""
        try:
            ok, text = self._fit_queue.get_nowait()
        except queue.Empty:
            self.root.after(_ASYNC_POLL_MS, self._drain_fit_queue)
            return
        self._busy = False
        self._set_toolbar_enabled(True)
        self._set_status("Fit complete." if ok
                         else "Fit finished - some sessions could not be fit.")
        self._show_result_dialog(
            text + "\n\nRun 'Generate files' to refresh the registry's sync "
            "columns.", ok)

    def _refresh_dlc_status(self, repeat: bool = True) -> None:
        """Update the DLC status label off the UI thread (scanning the bundles
        on Z: takes seconds), then again every few minutes unless ``repeat`` is
        off (a one-off refresh beside the running loop)."""
        if getattr(self, "_dlc_status_running", False):
            return
        self._dlc_status_running = True
        result: "queue.Queue" = queue.Queue()

        def worker():
            try:
                from tmaze.core import derivatives as D
                from tmaze.paths import derivatives_root
                from tmaze.tools import dlc_offline as DO
                cfg, root = DO.load_config(), str(derivatives_root())
                states = DO.all_states(cfg, root)
                pid = DO.running_pid(D.pipeline_dir(root, cfg.pipeline))
                result.put((DO.status_text(D.counts(states), pid), states))
            except Exception as e:  # a missing share or config must not break the window
                result.put((f"DLC: status unavailable ({type(e).__name__})", None))

        def drain():
            try:
                text, states = result.get_nowait()
            except queue.Empty:
                self.root.after(_ASYNC_POLL_MS, drain)
                return
            self._dlc_status_running = False
            self._dlc_counts_text = _tracking_words(text)
            self.dlc_var.set(self._dlc_progress_text or self._dlc_counts_text)
            if states is not None:
                self._dlc_states = states
                self._apply_dlc_column()
            if repeat:
                self.root.after(_DLC_STATUS_MS, self._refresh_dlc_status)

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(_ASYNC_POLL_MS, drain)

    def _poll_dlc_progress(self) -> None:
        """Every few seconds: if a DLC run is going, show which session it is on
        and how far through (from its logs); when it ends, refresh the counts."""
        result: "queue.Queue" = queue.Queue()

        def worker():
            try:
                from tmaze.core import derivatives as D
                from tmaze.paths import derivatives_root
                from tmaze.tools import dlc_offline as DO
                pdir = D.pipeline_dir(str(derivatives_root()), DO.load_config().pipeline)
                if DO.running_pid(pdir):
                    sid, text = DO.live_session(pdir) or ("", "DLC running")
                    result.put((text, sid))
                else:
                    result.put(("", ""))
            except Exception:  # a missing share or config must not break the window
                result.put(("", ""))

        def drain():
            try:
                text, sid = result.get_nowait()
            except queue.Empty:
                self.root.after(_ASYNC_POLL_MS, drain)
                return
            was_running = bool(self._dlc_progress_text)
            self._dlc_progress_text = _tracking_words(text) if text else ""
            text = self._dlc_progress_text
            self.dlc_var.set(text or self._dlc_counts_text)
            if sid != self._dlc_running_sid:
                # A session finished (or a run began / ended): rescan so its row
                # shows the new state.
                self._dlc_running_sid = sid
                self._apply_dlc_column()
                self._refresh_dlc_status(repeat=False)
            elif was_running and not text:
                self._refresh_dlc_status(repeat=False)
            self.root.after(_DLC_PROGRESS_MS, self._poll_dlc_progress)

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(_ASYNC_POLL_MS, drain)

    def _dlc_label(self, sid: str) -> str:
        from tmaze.tools import dlc_offline as DO
        return DO.state_label(sid, self._dlc_states, self._dlc_running_sid, self._dlc_known())

    def _apply_dlc_column(self) -> None:
        """Rewrite the Sessions table's DLC cells in place (no reload, so the
        selection and the annotation editor are left alone)."""
        tree = getattr(self, "s_tree", None)
        if tree is None:
            return
        for iid, row in self._session_row_by_item.items():
            tree.set(iid, "dlc", self._dlc_label(str(row.get("session_id", "")).strip()))

    def _dlc_ready(self, title: str) -> Optional[str]:
        """The pipeline folder if DLC may start now, else None (after telling
        the operator why)."""
        from tmaze.core import derivatives as D
        from tmaze.paths import derivatives_root
        from tmaze.tools import dlc_offline as DO
        try:
            cfg = DO.load_config()
            pdir = D.pipeline_dir(str(derivatives_root()), cfg.pipeline)
            running = DO.running_pid(pdir)
            rig = DO.rig_running()
        except Exception as e:
            messagebox.showwarning(title, f"Could not check the DLC setup:\n{e}")
            return None
        if running:
            messagebox.showinfo(title, f"DLC is already running (pid {running}).")
            return None
        if rig:
            messagebox.showinfo(title, "The rig GUI is open. DLC only runs while the "
                                "rig is not in use; close the rig GUI first.")
            return None
        return pdir

    def _with_dlc_states(self, title: str, then) -> None:
        """Scan every session's DLC state off the UI thread (seconds, on Z:),
        then call ``then(states)`` on the UI thread."""
        result: "queue.Queue" = queue.Queue()

        def worker():
            try:
                from tmaze.paths import derivatives_root
                from tmaze.tools import dlc_offline as DO
                result.put(DO.all_states(DO.load_config(), str(derivatives_root())))
            except Exception as e:  # a missing share or config must not break the window
                result.put(e)

        def drain():
            try:
                got = result.get_nowait()
            except queue.Empty:
                self.root.after(_ASYNC_POLL_MS, drain)
                return
            self._set_status("")
            if isinstance(got, Exception):
                messagebox.showwarning(title, f"Could not read the DLC results:\n{got}")
                return
            then(got)

        self._set_status("Checking which sessions have DLC results...")
        threading.Thread(target=worker, daemon=True).start()
        self.root.after(_ASYNC_POLL_MS, drain)

    def _dlc_known(self) -> Optional[List[str]]:
        """The animals DLC may run on (docs/decisions/0232); None = no filter."""
        return [str(r["id"]) for r in self.roster] or None

    def _start_dlc(self, title: str, pdir: str, args: List[str]) -> None:
        """Start ``tmaze.tools.dlc_offline`` as a separate background process,
        its output in the pipeline's ``_logs/`` (docs/decisions/0227)."""
        from tmaze.paths import host_dir
        from tmaze.tools import dlc_offline as DO
        logs = os.path.join(pdir, DO.LOGS_NAME)
        try:
            os.makedirs(logs, exist_ok=True)
            log_path = os.path.join(logs, f"run_{dt.datetime.now():%Y%m%d_%H%M%S}.log")
            with open(log_path, "w", encoding="utf-8") as log:
                flags = (getattr(subprocess, "DETACHED_PROCESS", 0)
                         | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
                subprocess.Popen([sys.executable, "-u", "-m", "tmaze.tools.dlc_offline"] + args,
                                 stdout=log, stderr=subprocess.STDOUT, cwd=str(host_dir()),
                                 creationflags=flags)
        except OSError as e:
            messagebox.showwarning(title, f"Could not start DLC:\n{e}")
            return
        self._set_status(f"DLC started; log: {log_path}")
        self.root.after(5000, lambda: self._refresh_dlc_status(repeat=False))

    def _on_run_dlc(self) -> None:
        """Choose sessions by date and animal, then start DLC (docs/decisions/0232)."""
        if self._dlc_ready("Run DLC") is None:
            return
        self._with_dlc_states("Run DLC", self._dlc_dialog)

    def _dlc_dialog(self, states: Dict[str, str]) -> None:
        from tmaze.tools import dlc_offline as DO
        known = self._dlc_known()
        all_ids = known or sorted({DO.session_animal_date(s)[0] for s in states})
        dlg = tk.Toplevel(self.root)
        dlg.title("Run DLC")
        dlg.transient(self.root)
        dlg.geometry(f"+{self.root.winfo_rootx() + 80}+{self.root.winfo_rooty() + 60}")
        dlg.grab_set()
        body = ttk.Frame(dlg, padding=10)
        body.pack(fill="both", expand=True)
        v_from, v_to = tk.StringVar(), tk.StringVar()
        v_animals = {a: tk.BooleanVar(value=True) for a in all_ids}
        v_stale = tk.BooleanVar(value=True)
        for r, (label, var) in enumerate((("From (YYYY-MM-DD, blank = all)", v_from),
                                          ("To (YYYY-MM-DD, blank = today)", v_to))):
            ttk.Label(body, text=label).grid(row=r, column=0, sticky="e", padx=6, pady=3)
            ttk.Entry(body, textvariable=var, width=14).grid(row=r, column=1, sticky="w", padx=6)
        ttk.Label(body, text="Animals").grid(row=2, column=0, sticky="e", padx=6, pady=3)
        ticks = ttk.Frame(body)
        ticks.grid(row=2, column=1, sticky="w", padx=6)
        for a in all_ids:
            ttk.Checkbutton(ticks, text=a, variable=v_animals[a]).pack(side="left", padx=(0, 6))
        ttk.Checkbutton(body, text="Redo sessions whose video changed since their result",
                        variable=v_stale).grid(row=3, column=0, columnspan=2, sticky="w",
                                               padx=6, pady=3)
        count = ttk.Label(body, text="", wraplength=380, justify="left")
        count.grid(row=4, column=0, columnspan=2, sticky="w", padx=6, pady=(6, 3))
        btns = ttk.Frame(body)
        btns.grid(row=5, column=0, columnspan=2, pady=(8, 6))
        b_start = ttk.Button(btns, text="Start")
        b_start.pack(side="left")
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="left", padx=(6, 0))

        def choices():
            """(args for dlc_offline, run count) or (None, why not)."""
            try:
                d_from, d_to = DO.parse_day(v_from.get()), DO.parse_day(v_to.get())
            except ValueError:
                return None, "Dates must be YYYY-MM-DD (or blank)."
            animals = [a for a in all_ids if v_animals[a].get()]
            if not animals:
                return None, "Tick at least one animal."
            n, done = DO.selection_counts(states, known=known, animals=animals,
                                          date_from=d_from, date_to=d_to,
                                          include_stale=v_stale.get())
            if not n:
                return None, f"Nothing to run ({done} chosen sessions already done)."
            args = DO.run_args(date_from=v_from.get().strip(), date_to=v_to.get().strip(),
                               animals=animals, all_animals=all_ids,
                               include_stale=v_stale.get())
            return args, (f"{n} session{'' if n == 1 else 's'} to run, newest first "
                          f"(about {n} h on the GPU); {done} already done.")

        def update(*_):
            args, text = choices()
            count.configure(text=text, foreground="#555" if args is not None else "#9C0006")
            b_start.state(["!disabled"] if args is not None else ["disabled"])

        def start():
            args, _text = choices()
            if args is None:
                return
            dlg.destroy()
            pdir = self._dlc_ready("Run DLC")
            if pdir is not None:
                self._start_dlc("Run DLC", pdir, args)

        b_start.configure(command=start)
        for var in [v_from, v_to, v_stale] + list(v_animals.values()):
            var.trace_add("write", update)
        update()
        ttk.Label(body, text="It keeps going after this window is closed, stops by itself "
                  "if the rig GUI is opened (that session is redone next time), and "
                  "'Stop DLC' stops it too.", wraplength=380, foreground="#555").grid(
            row=6, column=0, columnspan=2, sticky="w", padx=6, pady=(0, 6))

    def _on_run_dlc_selected(self) -> None:
        """DLC on the rows highlighted in the Sessions table (docs/decisions/0232)."""
        title = "Run DLC on selected"
        sids = [str(self._session_row_by_item.get(i, {}).get("session_id", "")).strip()
                for i in self.s_tree.selection()]
        sids = [s for s in sids if s]
        if not sids:
            messagebox.showinfo(title, "Highlight one or more sessions first "
                                "(Ctrl-click or Shift-click to pick several).")
            return
        if self._dlc_ready(title) is None:
            return
        self._with_dlc_states(title, lambda states: self._run_dlc_on(title, sids, states))

    def _run_dlc_on(self, title: str, sids: List[str], states: Dict[str, str]) -> None:
        from tmaze.core import derivatives as D
        from tmaze.tools import dlc_offline as DO
        known = self._dlc_known()
        no_video = [s for s in sids if s not in states]
        unknown = DO.unknown_animal([s for s in sids if s in states], known)
        ok = [s for s in sids if s in states and s not in unknown]
        done = [s for s in ok if states[s] == D.STATE_DONE]
        new = DO.choose(states, sessions=ok, known=known)
        notes = []
        if no_video:
            notes.append(f"no video: {', '.join(no_video)}")
        if unknown:
            notes.append(f"animal not in the roster: {', '.join(unknown)}")
        redo = False
        if done:
            answer = messagebox.askyesnocancel(
                title, f"{len(done)} of the selected session{'s' if len(done) > 1 else ''} "
                "already have a DLC result. Redo them?\n\nEach old result is replaced "
                "only when that session's rerun starts, so a stopped run keeps the "
                "results it didn't reach.\n\nNo = run only the sessions without a result.")
            if answer is None:
                return
            redo = answer
        n = len(new) + (len(done) if redo else 0)
        extra = ("\n\nNot run - " + "; ".join(notes)) if notes else ""
        if not n:
            messagebox.showinfo(title, "Nothing to run." + extra)
            return
        if not messagebox.askyesno(
                title, f"Run DeepLabCut on {n} session{'' if n == 1 else 's'}, newest first "
                f"(about {n} h on the GPU)?{extra}\n\nIt keeps going after this window is "
                "closed, stops by itself if the rig GUI is opened, and 'Stop DLC' stops it."):
            return
        pdir = self._dlc_ready(title)
        if pdir is not None:
            self._start_dlc(title, pdir, DO.run_args(sessions=ok, redo=redo))

    def _on_stop_dlc(self) -> None:
        from tmaze.paths import derivatives_root
        from tmaze.tools import dlc_offline as DO
        try:
            DO.request_stop(DO.load_config(), str(derivatives_root()))
        except Exception as e:
            messagebox.showwarning("Stop DLC", f"Could not ask DLC to stop:\n{e}")
            return
        self._set_status("Asked DLC to stop; it stops within about 30 s "
                         "(the session it was on is redone next time).")

    def _on_close(self) -> None:
        """Window-close guard: warn on a running build or unsaved edits (#3)."""
        if self._busy:
            if not messagebox.askyesno(
                    "Quit?", "A build is still running. Quit anyway?",
                    default="no"):
                return
        if self._has_unsaved() and not messagebox.askyesno(
                "Quit?",
                "You have unsaved changes:\n\n" + self._unsaved_summary()
                + "\n\nQuit anyway?", default="no"):
            return
        # Remember the window size/position for next launch (QoL).
        try:
            self._save_prefs(geometry=self.root.winfo_geometry())
        except tk.TclError:
            pass
        self.root.destroy()

    def _workbook_step(self, out: _ChainOutcome, name: str, args: List[str],
                       approved: Optional[Dict[str, Optional[str]]] = None) -> _StepResult:
        """Check the reviewed file at dispatch; capture this builder's own output."""
        path = os.path.join(self.records_dir, name)
        script = f"build_{os.path.splitext(name)[0]}.py"
        try:
            if approved is not None and _workbook_digest(path) != approved[name]:
                return _StepResult(script, False, f"{name} changed during the update. "
                                   "Not replaced. Check Excel edits and try again.")
            step = self._run_script(script, args)
            if step.ok:
                digest = _workbook_digest(path)
                if digest is None:
                    return _StepResult(script, False, f"Missing output: {name}. {step.detail}")
                out.workbook_digests[name] = digest
            return step
        except OSError as exc:
            return _StepResult(script, False, f"Cannot verify {name}: {exc}")

    def _do_generate(self, approved: Dict[str, Optional[str]],
                     allow_shrink: bool = False) -> _ChainOutcome:
        """Worker: registry, then the two workbook builders. The chain STOPS at
        the first failed step (a half-built registry must not feed the View
        sheets), and stops - without writing - when the registry build would
        drop sessions unless ``allow_shrink`` (the main thread asks the operator
        and re-runs with it set; docs/decisions/0158)."""
        out = _ChainOutcome()
        reg = self._build_registry_inprocess(allow_shrink)
        out.steps.append(_StepResult("session registry", reg.ok, reg.summary()))
        if reg.refused_shrink:
            out.shrink, out.shrink_refused, out.halted = reg.shrink, True, True
            return out
        if reg.unknown_animals:
            out.steps[-1].detail += ("  WARNING: animal ids not in animals.json: "
                                     + ", ".join(reg.unknown_animals))
        if not reg.ok:
            out.halted = True
            return out
        # The builder's default is the shared registry; under an experimenter
        # profile the one just built is in its own folder (docs/decisions/0319).
        for name, args in (("daily_log.xlsx", ["--rebuild"]),
                           ("session_training_log.xlsx",
                            ["--registry", self.registry_path])):
            step = self._workbook_step(out, name, args, approved)
            out.steps.append(step)
            if not step.ok:
                out.halted = True
                break
        return out

    def _do_import(self, operator: str) -> _ChainOutcome:
        """Worker: run the two importing builders under ``operator``. They log
        what they changed to records_changes.csv themselves (ADR-0155), so the
        GUI does not diff here - one writer, one log entry per change. The
        second builder is independent of the first, so both always run."""
        out = _ChainOutcome()
        out.steps.append(self._workbook_step(
            out, "daily_log.xlsx", ["--export", "--operator", operator]))
        out.steps.append(self._workbook_step(
            out, "session_training_log.xlsx",
            ["--import-annotations", "--operator", operator,
             "--registry", self.registry_path]))
        return out

    def _build_registry_inprocess(self, allow_shrink: bool
                                  ) -> build_session_registry.BuildOutcome:
        """Rebuild session_registry.csv through the tool's ``run_build`` (a
        structured result, no printed text to parse). No roots are passed: the
        tool resolves the same tracked roots config this GUI shows
        (tmaze.paths.phase3_recordings_roots), so a GUI Generate and a
        command-line run scan identical folders (docs/decisions/0156). The CSV
        still lands in the tool's fixed output dir (docs/decisions/0088)."""
        with contextlib.redirect_stdout(io.StringIO()):
            return build_session_registry.run_build(allow_shrink=allow_shrink)

    def _run_script(self, name: str, args: List[str]) -> _StepResult:
        """Run a resources-repo builder as a subprocess; return its result."""
        script = os.path.join(self.records_dir, name)
        if not os.path.exists(script):
            return _StepResult(name, False, f"not found ({script})")
        try:
            proc = subprocess.run([sys.executable, script, *args],
                                  cwd=self.records_dir, capture_output=True,
                                  text=True, timeout=_BUILDER_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError) as e:
            return _StepResult(name, False, str(e))
        out = (proc.stdout or "").strip().replace("\n", " | ")
        err = (proc.stderr or "").strip().replace("\n", " | ")
        # A builder needs openpyxl; if this env lacks it, point at the fix rather
        # than leaving a raw ModuleNotFoundError traceback (see docs/decisions/0085).
        if proc.returncode != 0 and "No module named 'openpyxl'" in err:
            err += "  (install it in this env: pip install openpyxl)"
        detail = out
        if proc.returncode != 0:
            detail = f"rc={proc.returncode}  {out}".strip()
        if err:
            detail += "  ERR: " + err
        return _StepResult(name, proc.returncode == 0, detail)

    def _run_async(self, busy_msg: str, work) -> None:
        """Run ``work`` (returns a _ChainOutcome) off the UI thread, then report.

        The worker posts its result to ``self._async_queue`` and the UI thread
        picks it up in :meth:`_drain_async_queue` (scheduled with ``after``). The
        worker itself never touches Tk (docs/decisions/0163).
        """
        if self._busy:
            return
        self._busy = True
        self._set_toolbar_enabled(False)
        self._set_status(busy_msg)

        def worker():
            try:
                result = work()
            except Exception as e:  # noqa: BLE001
                result = _ChainOutcome(
                    steps=[_StepResult("build", False, f"{type(e).__name__}: {e}")],
                    halted=True)
            self._async_queue.put(result)

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(_ASYNC_POLL_MS, self._drain_async_queue)

    def _drain_async_queue(self) -> None:
        """Poll the background-result queue on the UI thread; report when ready."""
        try:
            result = self._async_queue.get_nowait()
        except queue.Empty:
            self.root.after(_ASYNC_POLL_MS, self._drain_async_queue)
            return
        self._async_done(result)

    def _async_done(self, result: _ChainOutcome) -> None:
        self._busy = False
        self._set_toolbar_enabled(True)
        if result.shrink_refused:
            # Nothing was written. Show what would vanish and let the operator
            # decide on the main thread (ADR-0158).
            self._set_status("Generate stopped: sessions would vanish.")
            if self._confirm_shrink(result.shrink):
                self._on_generate(allow_shrink=True)
            else:
                self._set_status("Generate cancelled - nothing was written.")
            return
        # Never bless edits made while the other workbook was being built.
        if result.ok and result.workbook_digests.keys() == _EDITABLE_SHEETS.keys():
            self._save_prefs(workbook_digests=result.workbook_digests)
        status = "Done." if result.ok else "Finished with errors."
        detail = result.text()
        if self._has_unsaved():
            # Success and failure can both leave changed files. Keep the old
            # edit bases and stamps for the normal conflict checks (ADR-0340).
            notice = ("Unsaved edits kept. Views not refreshed. Finish editing, "
                      "then choose Reload saved records.")
            status += " " + notice
            detail += "\n\n" + notice
        else:
            self._on_reload()
        self._set_status(status)
        self._show_result_dialog(detail, result.ok)

    def _show_result_dialog(self, text: str, ok: bool) -> None:
        """A scrollable result window (QoL) - a chain's per-step output can be
        long, so a fixed messagebox truncated it. Warning-tinted on failure."""
        dlg = tk.Toplevel(self.root)
        dlg.title("Result" if ok else "Result - finished with errors")
        dlg.transient(self.root)
        header = ttk.Label(
            dlg, padding=(10, 8),
            text=("All steps succeeded." if ok
                  else "Some steps failed - see below."),
            foreground=("#227722" if ok else "#9C0006"))
        header.pack(side="top", fill="x")
        wrap = ttk.Frame(dlg, padding=(10, 0))
        wrap.pack(side="top", fill="both", expand=True)
        txt = tk.Text(wrap, width=90, height=18, wrap="word")
        ysb = ttk.Scrollbar(wrap, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=ysb.set)
        txt.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        wrap.rowconfigure(0, weight=1)
        wrap.columnconfigure(0, weight=1)
        txt.insert("1.0", text or "(no output)")
        txt.configure(state="disabled")
        ttk.Button(dlg, text="Close", command=dlg.destroy).pack(
            side="bottom", pady=(6, 10))
        dlg.geometry("720x420")

    def _confirm_shrink(self, report: Optional[session_registry.ShrinkReport]
                        ) -> bool:
        """Ask whether to accept a registry build that DROPS sessions. Lists the
        vanishing ids (capped) and explains the likely cause first."""
        ids = list(report.vanished) if report else []
        n = len(ids)
        shown = "\n".join(ids[:15]) + (f"\n... and {n - 15} more" if n > 15 else "")
        return messagebox.askyesno(
            "Sessions would vanish from the registry",
            f"The scan found {n} fewer session{'' if n == 1 else 's'} than the "
            "current registry holds. Nothing has been written.\n\n"
            "Usually this means a recordings folder is unreachable (archive "
            "drive not mounted, path changed in host/recordings_roots.json) - "
            "check the recordings bar below the tabs.\n\n"
            f"Missing:\n{shown}\n\n"
            "Write the smaller registry anyway? (Only if these sessions were "
            "really deleted or moved to the ignore list.)", default="no")

    def _set_status(self, text: str) -> None:
        self.status_var.set(text)


def main() -> int:
    root = tk.Tk()
    RecordsManager(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
