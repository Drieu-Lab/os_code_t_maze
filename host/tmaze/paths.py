"""paths.py - the one place that resolves on-disk locations for the tmaze tools.

Modules that need a file path import from here instead of hand-rolling
``os.path.dirname(__file__) + "/.."`` chains, which silently break when a file
moves to a different depth (see ADR-0083). Two kinds of location:

- ``repo_root()`` - the code-repo root, found by searching *upward* for a
  landmark (``.git`` / ``pyproject.toml``) rather than counting ``..`` hops, so
  it is immune to how deep the caller sits. Use it for sibling in-repo files
  (e.g. the firmware pin-map header).
- ``package_data(*parts)`` - a file bundled inside the ``tmaze`` package,
  addressed by package name via ``importlib.resources`` (also depth-immune).

For the *sibling* ``os_code_t_maze_resources`` repo, keep using
``tmaze.core.records`` ``resources_root()`` (env override + landmark default),
not a fixed relative hop.

Pure stdlib; no Tk/OpenCV/serial, so cores may import this freely.
"""
from __future__ import annotations

import json
import os
from importlib import resources
from pathlib import Path
from typing import Optional

from tmaze.core import config_problems

_LANDMARKS = (".git", "pyproject.toml")


def _report_unreadable(name: str, path, error, consequence: str) -> None:
    """Tell the operator a present config file could not be read and what the
    rig does instead (docs/decisions/0243)."""
    text = (f"{type(error).__name__}: {error}"
            if isinstance(error, BaseException) else str(error))
    config_problems.report(name, path, f"{text} - {consequence}")

# Where the rig writes recordings (camera video + the per-session Phase 3
# bundles). This is a *machine* location (not in-repo), so it is the one thing
# here that isn't landmark-resolved: it defaults to the rig PC's folder but can
# be overridden per-machine via the TMAZE_RECORDINGS_DIR env var, so the box
# isn't hardcoded and tests can point elsewhere (see docs/decisions/0088).
# Relative to the signed-in account, so another account gets its own folder
# (on the rig: C:\Users\Celine\Documents\t-maze_recordings; docs/decisions/0258).
_RECORDINGS_ENV = "TMAZE_RECORDINGS_DIR"
_DEFAULT_CAMERA_OUTPUT_DIR = str(Path.home() / "Documents" / "t-maze_recordings")

# Extra, read-only ARCHIVE recordings roots (older sessions moved off the rig PC
# when its disk fills, e.g. Z:\Ravi\phase3_recordings). Discovery scans these in
# ADDITION to the primary root; the rig still WRITES only to the primary. Each
# entry is a full `phase3_recordings` folder (the one that directly holds session
# bundles). Since docs/decisions/0156 the list is PROJECT CONFIG in the tracked
# host/recordings_roots.json (below); this env var (os.pathsep-separated) is a
# per-process OVERRIDE kept for tests/other machines. See docs/decisions/0113.
_RECORDINGS_ARCHIVES_ENV = "TMAZE_RECORDINGS_ARCHIVES"

# Where sessions may live, as TRACKED project config (docs/decisions/0156). The
# set of folders holding the experiment's history is a fact about the project,
# not a per-machine taste, so it is versioned with the code instead of hidden in
# a git-ignored pref: `{"primary": <folder or null>, "archives": [<folders>]}`.
# `primary` null means "the folder the rig writes to" (phase3_recordings_root).
_ROOTS_CONFIG_FILENAME = "recordings_roots.json"
ROOTS_CONFIG_SCHEMA_VERSION = 1


def repo_root() -> Path:
    """Absolute path to the code-repo root (the folder holding ``.git`` /
    ``pyproject.toml``), located by walking up from this file until a landmark
    is found. Raises if none is found (an unexpected, unrecoverable layout)."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if any((parent / mark).exists() for mark in _LANDMARKS):
            return parent
    raise RuntimeError(
        f"could not locate the repo root (no {' / '.join(_LANDMARKS)}) above {here}"
    )


def host_dir() -> Path:
    """Absolute path to the repo's ``host/`` folder - the home of the per-rig
    runtime config/data that lives *beside* the package, not inside it:
    ``zones.json`` / ``roi_polygon.json`` / ``landmarks.json`` / ``rig_scale.json``
    / ``phase3.json`` / ``rules.json`` / ``note_tags.json`` / ``session_meta.json``
    and the ``data/`` logs. Anchored off ``repo_root()`` so it is unaffected by how
    deep the calling module sits in the package (see docs/decisions/0083)."""
    return repo_root() / "host"


def package_data(*parts: str) -> Path:
    """Filesystem path to a data file bundled inside the ``tmaze`` package,
    addressed by package name (depth-immune, unlike a relative ``..`` path)."""
    return Path(resources.files("tmaze").joinpath(*parts))


def camera_output_dir() -> Path:
    """Root folder the rig writes recordings under (camera video + the
    per-session bundle tree). This is the single source of truth for *where
    recordings live* - shared by the camera/session UI and the session-registry
    tool so they can't drift (see docs/decisions/0088).

    Precedence: the active experimenter profile's ``recordings_base``
    (docs/decisions/0319), then the operator-picked GUI pref (persisted in
    ``rig_prefs.json`` via the Session panel), then the ``TMAZE_RECORDINGS_DIR``
    env var, then the machine default. The GUI pref wins over the env var the
    same way the Records Manager scan root does (docs/decisions/0151, extends
    0088); the env var stays useful for tests/other machines that have no pref
    file."""
    profile = active_experimenter_profile()
    if profile is not None:
        return Path(profile.recordings_base)
    pref = recordings_base_pref()
    return Path(pref or os.environ.get(_RECORDINGS_ENV) or _DEFAULT_CAMERA_OUTPUT_DIR)


def phase3_recordings_root() -> Path:
    """Where the Phase 3 session bundles live: ``<camera_output_dir>/
    phase3_recordings`` (the PRIMARY root the rig writes to and the default the
    tools scan). Use :func:`phase3_recordings_roots` when you also want the
    read-only archive locations (docs/decisions/0113)."""
    return camera_output_dir() / "phase3_recordings"


# --------------------------------------------------------------------------- #
# Recording roots as project config (host/recordings_roots.json)
#
# See docs/decisions/0156. Read best-effort (a missing/malformed file means "no
# archives, primary = the rig's write folder"); written by the Records Manager's
# Browse / Archives controls with an atomic replace, preserving the file's
# `_schema` note.

def recordings_roots_config_path() -> Path:
    """Absolute path to the tracked roots config (``host/recordings_roots.json``)."""
    return host_dir() / _ROOTS_CONFIG_FILENAME


def read_recordings_roots_config() -> dict:
    """``{"primary": Optional[str], "archives": list[str]}`` from the config
    file. Best-effort: absent/malformed -> ``{"primary": None, "archives": []}``.
    Blank strings are dropped; the archive list keeps the file's order."""
    out: dict = {"primary": None, "archives": []}
    path = recordings_roots_config_path()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        return out
    except (OSError, ValueError) as exc:
        _report_unreadable(_ROOTS_CONFIG_FILENAME, path, exc,
                           "no archive folders are scanned")
        return out
    if not isinstance(raw, dict):
        _report_unreadable(_ROOTS_CONFIG_FILENAME, path, "not a JSON object",
                           "no archive folders are scanned")
        return out
    config_problems.resolve(_ROOTS_CONFIG_FILENAME)
    prim = raw.get("primary")
    if isinstance(prim, str) and prim.strip():
        out["primary"] = prim.strip()
    arch = raw.get("archives")
    if isinstance(arch, list):
        out["archives"] = [a.strip() for a in arch
                           if isinstance(a, str) and a.strip()]
    return out


def write_recordings_roots_config(primary: Optional[str],
                                  archives: list[str]) -> None:
    """Persist the roots config, keeping any ``_schema`` note already in the
    file. ``primary`` None/blank is stored as null (= the rig's write folder).
    Atomic (write-then-replace) so a crash can't leave a half-written file."""
    p = recordings_roots_config_path()
    existing: dict = {}
    try:
        with open(p, "r", encoding="utf-8") as fh:
            loaded = json.load(fh)
        if isinstance(loaded, dict):
            existing = loaded
    except (OSError, ValueError):
        pass
    data: dict = {}
    if "_schema" in existing:
        data["_schema"] = existing["_schema"]
    data["schema_version"] = ROOTS_CONFIG_SCHEMA_VERSION
    data["primary"] = (str(primary).strip() or None) if primary else None
    data["archives"] = [str(a).strip() for a in archives if str(a).strip()]
    tmp = str(p) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, p)


def scan_primary_root() -> Path:
    """The PRIMARY folder the records tools scan for session bundles: the
    config's ``primary`` when set, else the folder the rig writes to
    (:func:`phase3_recordings_root`). Kept separate from the write location so
    pointing the scan elsewhere never redirects recording (docs/decisions/0156).
    Under an experimenter profile the profile's ``scan_primary`` replaces the
    shared config's (docs/decisions/0319)."""
    profile = active_experimenter_profile()
    if profile is not None:
        return (Path(profile.scan_primary) if profile.scan_primary
                else phase3_recordings_root())
    prim = read_recordings_roots_config()["primary"]
    return Path(prim) if prim else phase3_recordings_root()


def archives_env_override() -> Optional[list[Path]]:
    """The archive roots from ``TMAZE_RECORDINGS_ARCHIVES`` if that env var is
    set (even to blank = "no archives"), else None. Exposed so a GUI can tell the
    operator the config file is being overridden for this process."""
    raw = os.environ.get(_RECORDINGS_ARCHIVES_ENV)
    if raw is None:
        return None
    return [Path(p) for p in raw.split(os.pathsep) if p.strip()]


def phase3_recordings_archives() -> list[Path]:
    """The read-only ARCHIVE recordings roots, in order: the
    ``TMAZE_RECORDINGS_ARCHIVES`` env override when set, else the tracked
    config's ``archives`` list, or the active experimenter profile's list in
    its place (docs/decisions/0319). These are scanned in addition to the
    primary root; the rig never writes to them (docs/decisions/0113, 0156)."""
    env = archives_env_override()
    if env is not None:
        return env
    profile = active_experimenter_profile()
    if profile is not None:
        return [Path(a) for a in profile.archives]
    return [Path(a) for a in read_recordings_roots_config()["archives"]]


def phase3_recordings_roots() -> list[Path]:
    """The full recordings search path: the scan primary first, then the folder
    the rig writes to, then any archive roots, order-preserving de-duplicated.
    This is the single source of truth for *everywhere sessions may live* -
    shared by the registry builder, the Records Manager, the Stop line, the
    past-session reader and the offline analysis reader so a history split
    across drives is fully discovered and every tool scans the SAME set
    (docs/decisions/0113, 0156, 0313; extends 0088). The write folder is always
    in it, so pointing the scan elsewhere cannot hide the sessions the rig is
    recording; it comes before the archives so a half-copied archive never
    shadows the original."""
    seen: set[str] = set()
    out: list[Path] = []
    for p in [scan_primary_root(), phase3_recordings_root(),
              *phase3_recordings_archives()]:
        key = os.path.normcase(os.path.normpath(str(p)))
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


# --------------------------------------------------------------------------- #
# Experimenter profiles (host/experimenter_profiles/<INITIALS>.json)
#
# See docs/decisions/0319. Each experimenter's desktop shortcut starts the rig or
# the Records Manager with TMAZE_EXPERIMENTER_PROFILE set to their initials; the
# profile then names that person's write folder, scan folder and archives in
# place of rig_prefs.json and recordings_roots.json for the whole run. The
# variable is set by the launcher before Python starts because some modules
# read the recordings folder at import time. Unset = no profile, today's
# behaviour. A named profile that cannot be used is never replaced by the
# shared folders: the launch is refused and the resolvers raise.
_PROFILE_ENV = "TMAZE_EXPERIMENTER_PROFILE"
_PROFILES_DIRNAME = "experimenter_profiles"


class ExperimenterProfileError(RuntimeError):
    """A named experimenter profile that cannot be used, with the reason for
    the operator."""


class ExperimenterProfile:
    """One experimenter's folders: ``recordings_base`` (the folder holding
    ``phase3_recordings``, like rig_prefs' ``recordings_base``), an optional
    ``scan_primary`` (a ``phase3_recordings`` folder; None = the write folder)
    and read-only ``archives``."""

    def __init__(self, name: str, recordings_base: str,
                 scan_primary: Optional[str], archives: list[str],
                 tracking_startup=None) -> None:
        self.name = name
        self.recordings_base = recordings_base
        self.scan_primary = scan_primary
        self.archives = list(archives)
        # The optional "tracking_startup" block as written, read by Experiment
        # Control (tmaze.core.tracking_startup, docs/decisions/0335). Not
        # checked here: a bad block is reported in the Tracking tab and never
        # changes the profile's folders.
        self.tracking_startup = tracking_startup

    def folders(self) -> list[tuple[str, str]]:
        """Every folder the profile names, as ``(role, path)`` pairs."""
        out = [("recordings_base", self.recordings_base)]
        if self.scan_primary:
            out.append(("scan_primary", self.scan_primary))
        out += [("archives", a) for a in self.archives]
        return out


def experimenter_profiles_dir() -> Path:
    """The folder of profile files (``host/experimenter_profiles``)."""
    return host_dir() / _PROFILES_DIRNAME


def active_experimenter_profile_name() -> str:
    """The profile this process was launched with, or "" for none."""
    return os.environ.get(_PROFILE_ENV, "").strip()


def _profile_folder(raw, role: str, name: str, *, required: bool) -> Optional[str]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if required:
            raise ExperimenterProfileError(
                f"Experimenter profile {name}: '{role}' is missing.")
        return None
    if not isinstance(raw, str) or not os.path.isabs(raw.strip()):
        raise ExperimenterProfileError(
            f"Experimenter profile {name}: '{role}' must be a full folder path "
            f"(got {raw!r}).")
    return raw.strip()


def load_experimenter_profile(name: str,
                              directory=None) -> ExperimenterProfile:
    """Read ``<directory>/<name>.json`` (default: :func:`experimenter_profiles_dir`).

    Raises :class:`ExperimenterProfileError` for a name that is not plain
    letters/digits, a missing or unreadable file, or a folder entry that is
    not a full path."""
    name = str(name or "").strip()
    if not name or not name.isalnum():
        raise ExperimenterProfileError(
            f"Experimenter profile {name!r}: the name must be the person's "
            "initials (letters and digits only).")
    path = Path(directory or experimenter_profiles_dir()) / f"{name}.json"
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        raise ExperimenterProfileError(
            f"Experimenter profile {name}: {path} does not exist.") from None
    except (OSError, ValueError) as exc:
        raise ExperimenterProfileError(
            f"Experimenter profile {name}: {path} could not be read "
            f"({type(exc).__name__}: {exc}).") from None
    if not isinstance(raw, dict):
        raise ExperimenterProfileError(
            f"Experimenter profile {name}: {path} is not a JSON object.")
    archives = raw.get("archives", [])
    if archives is None:
        archives = []
    if not isinstance(archives, list):
        raise ExperimenterProfileError(
            f"Experimenter profile {name}: 'archives' must be a list of folders.")
    return ExperimenterProfile(
        name,
        _profile_folder(raw.get("recordings_base"), "recordings_base", name,
                        required=True),
        _profile_folder(raw.get("scan_primary"), "scan_primary", name,
                        required=False),
        [_profile_folder(a, "archives", name, required=True) for a in archives],
        raw.get("tracking_startup"))


# One load per process, so an edit to a profile file applies at the next
# launch and a session never sees its folders change mid-run.
_profile_cache: dict = {}


def checked_experimenter_profile(name: str) -> ExperimenterProfile:
    """Read a named profile without changing the running process (ADR-0343)."""
    profile = load_experimenter_profile(name)
    outside = _dev_scratch_problem(profile)
    if outside:
        raise ExperimenterProfileError(outside)
    return profile


def active_experimenter_profile() -> Optional[ExperimenterProfile]:
    """The launched profile, or None when no profile is set. Raises
    :class:`ExperimenterProfileError` when one is named but unusable, so no
    caller silently falls back to the shared folders."""
    name = active_experimenter_profile_name()
    if not name:
        return None
    key = (name, str(experimenter_profiles_dir()))
    if key not in _profile_cache:
        _profile_cache[key] = checked_experimenter_profile(name)
    return _profile_cache[key]


def _dev_scratch_problem(profile: ExperimenterProfile) -> Optional[str]:
    """In the dev worktree, why ``profile`` may not be used: a folder outside
    the scratch folder holding the dev records (docs/decisions/0259). None on
    the live checkout or when every folder is inside it."""
    if not is_worktree_checkout():
        return None
    from tmaze.core.records.animals import RESOURCES_ENV
    scratch = os.environ.get(RESOURCES_ENV, "").strip()
    allowed = [os.path.dirname(os.path.normpath(scratch))] if scratch else []
    outside = paths_outside(profile.folders(), allowed)
    if not outside:
        return None
    shown = "; ".join(f"{role}: {p}" for role, p in outside)
    return (f"Experimenter profile {profile.name} names folders outside the dev "
            f"scratch folder, so the dev copy could touch live recordings: "
            f"{shown}.")


def clear_experimenter_profile_cache() -> None:
    """Forget loaded profiles (tests change the environment between cases)."""
    _profile_cache.clear()


def registry_output_dir() -> Path:
    """Where the session registry CSVs are written and read:
    ``host/data/phase3_recordings``, or its ``<profile>`` subfolder under an
    experimenter profile, because each profile scans different folders and a
    shared registry would lose the other profiles' sessions on every rebuild
    (docs/decisions/0319)."""
    base = host_dir() / "data" / "phase3_recordings"
    name = active_experimenter_profile_name()
    return base / name if name else base


def experimenter_profile_problem() -> Optional[str]:
    """Why this process must not start with its experimenter profile, or None
    (no profile, or a usable one). Checked by the launchers before any window
    opens: the file must load, the initials must be in ``host/operators.json``
    when that file is readable, and in the dev worktree every folder must lie
    in the scratch folder (docs/decisions/0259, 0319)."""
    name = active_experimenter_profile_name()
    if not name:
        return None
    try:
        profile = load_experimenter_profile(name)
    except ExperimenterProfileError as exc:
        return str(exc)
    from tmaze.core.records import operators
    known = operators.load_operators()
    if known and name.casefold() not in {k.casefold() for k in known}:
        return (f"Experimenter profile {name}: {name} is not in "
                f"{operators.default_operators_path()} (known: "
                f"{', '.join(known)}).")
    return _dev_scratch_problem(profile)


# --------------------------------------------------------------------------- #
# Derived-data root (host/derivatives_root.json)
#
# Where pipelines write results computed from the bundles (docs/decisions/0226).
# Tracked project config like recordings_roots.json; the TMAZE_DERIVATIVES_DIR
# env var overrides it per process (tests, other machines).
_DERIVATIVES_ENV = "TMAZE_DERIVATIVES_DIR"
_DERIVATIVES_CONFIG_FILENAME = "derivatives_root.json"


def derivatives_root() -> Path:
    """The derived-data root. Raises RuntimeError if neither the env var nor
    ``host/derivatives_root.json`` names one."""
    env = os.environ.get(_DERIVATIVES_ENV, "").strip()
    if env:
        return Path(env)
    why = ""
    try:
        with open(host_dir() / _DERIVATIVES_CONFIG_FILENAME, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        root = raw.get("root") if isinstance(raw, dict) else None
    except FileNotFoundError:
        root = None
    except (OSError, ValueError) as e:
        root = None
        why = f" (the file could not be read: {type(e).__name__}: {e})"
    if not isinstance(root, str) or not root.strip():
        raise RuntimeError(f"no derived-data root: set {_DERIVATIVES_ENV} or 'root' in "
                           f"host/{_DERIVATIVES_CONFIG_FILENAME}{why}")
    return Path(root.strip())


# --------------------------------------------------------------------------- #
# Machine-local GUI preferences (rig_prefs.json)
#
# A small git-ignored file next to the other host/*.json config that remembers
# operator choices which must survive a restart. Kept HERE in pure ``paths`` (not
# in a UI module) so the single-source path resolver (``camera_output_dir``) and
# the Session panel share one file with one merge-writer, and so headless tools
# can read the same choice. Currently two keys: ``recordings_base`` (the rig
# recordings base folder; highest precedence in ``camera_output_dir``, extends
# ADR-0088) and ``low_disk_warn_gb`` (the operator-configurable free-space
# warning threshold shown on the Session panel). See docs/decisions/0151.
_PREFS_FILENAME = "rig_prefs.json"

# Default free-space warning threshold (GB) when the operator hasn't set one; the
# deliberate value lives in the ADR, callers pass it in so there's no magic number
# baked in here (docs/decisions/0151).
DEFAULT_LOW_DISK_WARN_GB = 40.0


def prefs_path() -> Path:
    """Absolute path to the machine-local GUI-pref file (``host/rig_prefs.json``)."""
    return host_dir() / _PREFS_FILENAME


def _load_prefs() -> tuple:
    """``(prefs, readable)``: the pref dict and whether the file was usable
    (an absent file is usable and empty). An unreadable file is reported."""
    path = prefs_path()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {}, True
    except (OSError, ValueError) as exc:
        _report_unreadable(_PREFS_FILENAME, path, exc,
                           "recordings folder, trainer and reward type fall back "
                           "to defaults, and the file is not overwritten")
        return {}, False
    if not isinstance(data, dict):
        _report_unreadable(_PREFS_FILENAME, path, "not a JSON object",
                           "recordings folder, trainer and reward type fall back "
                           "to defaults, and the file is not overwritten")
        return {}, False
    config_problems.resolve(_PREFS_FILENAME)
    return data, True


def read_prefs() -> dict:
    """The machine-local GUI-pref dict (best-effort; ``{}`` if absent/unreadable,
    and an unreadable file is reported; docs/decisions/0243)."""
    return _load_prefs()[0]


def write_prefs(**updates) -> bool:
    """Merge ``updates`` into the pref file, preserving the other keys. Returns
    whether it was written.

    Written to a temp file and swapped in, so a crash mid-write cannot leave a
    half-written file; and an existing file that cannot be read is left alone
    rather than replaced by the new keys only, which would silently drop the
    recordings folder (docs/decisions/0243). A failed write is swallowed like
    the other GUI-pref writers."""
    prefs, readable = _load_prefs()
    if not readable:
        return False
    prefs.update(updates)
    path = prefs_path()
    tmp = str(path) + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(prefs, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    except OSError:
        return False
    return True


def recordings_base_pref() -> Optional[str]:
    """The operator-picked recordings base folder, or ``None`` if unset. Highest
    precedence in :func:`camera_output_dir` (docs/decisions/0151, extends 0088)."""
    val = read_prefs().get("recordings_base")
    return val if isinstance(val, str) and val.strip() else None


def set_recordings_base(path: str) -> None:
    """Persist the recordings base folder the operator picked (docs/decisions/0151)."""
    write_prefs(recordings_base=str(path))


def low_disk_warn_gb(default: float = DEFAULT_LOW_DISK_WARN_GB) -> float:
    """The low-disk warning threshold in GB (operator-configurable, persisted);
    ``default`` when unset or invalid (docs/decisions/0151)."""
    val = read_prefs().get("low_disk_warn_gb")
    try:
        gb = float(val)
    except (TypeError, ValueError):
        return float(default)
    return gb if gb > 0 else float(default)


def set_low_disk_warn_gb(gb: float) -> None:
    """Persist the low-disk warning threshold in GB (docs/decisions/0151)."""
    write_prefs(low_disk_warn_gb=float(gb))


# --------------------------------------------------------------------------- #
# Dev-worktree isolation (docs/decisions/0259)

def is_worktree_checkout(root=None) -> bool:
    """True when ``root`` (default: this code repo) is a git *worktree*, whose
    ``.git`` is a file, not a folder. The live rig checkout is a normal clone
    (``.git`` folder) and the dev worktree is not, which is how the records
    lookup tells them apart without git or a setting (docs/decisions/0260)."""
    base = Path(root) if root is not None else repo_root()
    return (base / ".git").is_file()


def _is_within(path, root) -> bool:
    p = os.path.normcase(os.path.abspath(str(path)))
    r = os.path.normcase(os.path.abspath(str(root)))
    try:
        return os.path.commonpath([p, r]) == r
    except ValueError:  # different drives
        return False


def paths_outside(locations, allowed_roots) -> list:
    """The ``(name, path)`` pairs of ``locations`` that lie in none of
    ``allowed_roots``. Used by ``host/dev_preflight.ps1`` to prove a dev shell
    reads and writes only the dev worktree and ``_dev_scratch``."""
    roots = [r for r in allowed_roots if str(r).strip()]
    return [(name, p) for name, p in locations
            if not any(_is_within(p, r) for r in roots)]
