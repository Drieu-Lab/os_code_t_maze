"""machine_config.py - where this PC keeps the programs the rig starts.

The tracked ``host/dlc_head.json`` and ``host/dlc_offline.json`` name Python
interpreters by full path (``C:/Users/Celine/anaconda3/envs/...``), and
``core.cpu_policy`` names the rig PC's faulty CPU cores. Those are facts about
one machine, so another PC or Windows account would otherwise have to edit
tracked files. Two things make that unnecessary (docs/decisions/0258):

- ``host/machine_local.json`` (git-ignored, optional) holds this machine's
  values for the keys in :data:`ALLOWED_KEYS` only. Settings that change what
  a session records (the DLC model, thresholds, crop) are not allowed here:
  ``dlc_head.json`` is copied into every bundle, and the copy must describe
  what ran.
- :func:`resolve_python`: when a configured interpreter does not exist, the
  conda env of the same name next to the running interpreter is used, so a
  new account with the same env names needs no file at all.

Stdlib only, no hardware or window code. It does read one small file and
prints a problem with it once to the console (the offline tools have no
window), so it is not a pure core; tests point ``TMAZE_MACHINE_LOCAL`` at a
temporary file. Headless tests: test_machine_config.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Callable, Dict, Optional

from tmaze.core import config_problems
from tmaze.paths import host_dir

LOCAL_FILENAME = "machine_local.json"
# Points the reader at another file (tests; a second checkout on one PC).
LOCAL_ENV = "TMAZE_MACHINE_LOCAL"

DLC_HEAD_PYTHON = "dlc_head_python"
DLC_OFFLINE_PYTHON = "dlc_offline_python"
DLC_OFFLINE_EXTRA_SITE_PACKAGES = "dlc_offline_extra_site_packages"
AVOID_CPUS = "avoid_cpus"
ALLOWED_KEYS = (DLC_HEAD_PYTHON, DLC_OFFLINE_PYTHON,
                DLC_OFFLINE_EXTRA_SITE_PACKAGES, AVOID_CPUS)
_PATH_KEYS = (DLC_HEAD_PYTHON, DLC_OFFLINE_PYTHON, DLC_OFFLINE_EXTRA_SITE_PACKAGES)

_ENVS_DIR = "envs"
_printed: set = set()


def local_path() -> Path:
    """The machine-local file: ``TMAZE_MACHINE_LOCAL`` if set, else
    ``host/machine_local.json``."""
    env = os.environ.get(LOCAL_ENV, "").strip()
    return Path(env) if env else host_dir() / LOCAL_FILENAME


def _problem(path: Path, text: str) -> None:
    """Report to the start-up warning list and, once per message, to stderr
    (the offline tools have no window)."""
    config_problems.report(LOCAL_FILENAME, path, text)
    if text not in _printed:
        _printed.add(text)
        print(f"[machine_config] {path}: {text}", file=sys.stderr, flush=True)


def _valid(key: str, value) -> bool:
    if key in _PATH_KEYS:
        return isinstance(value, str) and bool(value.strip())
    if key == AVOID_CPUS:
        return (isinstance(value, list)
                and all(isinstance(c, int) and not isinstance(c, bool) and c >= 0
                        for c in value))
    return False


def load_local(path: Optional[Path] = None) -> Dict[str, object]:
    """This machine's overrides: ``{key: value}`` for the allowed, well-formed
    keys. An absent file is ``{}``. A broken file, an unknown key or a value of
    the wrong type is reported and left out; keys starting with ``_`` are notes."""
    p = Path(path) if path is not None else local_path()
    try:
        with open(p, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        config_problems.resolve(LOCAL_FILENAME)
        return {}
    except (OSError, ValueError) as exc:
        _problem(p, f"{type(exc).__name__}: {exc} - the tracked settings are used")
        return {}
    if not isinstance(raw, dict):
        _problem(p, "not a JSON object - the tracked settings are used")
        return {}
    out: Dict[str, object] = {}
    ignored = []
    for key, value in raw.items():
        if key.startswith("_"):
            continue
        if key in ALLOWED_KEYS and _valid(key, value):
            out[key] = value.strip() if isinstance(value, str) else list(value)
        else:
            ignored.append(key)
    if ignored:
        _problem(p, f"ignored {', '.join(sorted(ignored))} (allowed: "
                    f"{', '.join(ALLOWED_KEYS)}; paths are text, avoid_cpus a "
                    "list of core numbers)")
    else:
        config_problems.resolve(LOCAL_FILENAME)
    return out


def sibling_env_python(configured: str, current_exe: str) -> Optional[str]:
    """``configured`` re-rooted onto the conda install ``current_exe`` belongs
    to: ``.../envs/<name>/<rest>`` -> ``<current conda>/envs/<name>/<rest>``.
    None when ``configured`` is not inside an ``envs`` folder."""
    parts = Path(configured).parts
    lowered = [p.lower() for p in parts]
    if _ENVS_DIR not in lowered[:-1]:
        return None
    i = len(lowered) - 1 - lowered[::-1].index(_ENVS_DIR)
    tail = parts[i + 1:]
    if not tail:
        return None
    exe_dir = Path(current_exe).parent
    # Inside an env (<conda>/envs/<env>/python.exe) or the base install
    # (<conda>/python.exe).
    if exe_dir.parent.name.lower() == _ENVS_DIR:
        envs_dir = exe_dir.parent
    else:
        envs_dir = exe_dir / _ENVS_DIR
    return str(envs_dir.joinpath(*tail))


def resolve_python(configured: str, override: Optional[str] = None,
                   current_exe: Optional[str] = None,
                   exists: Callable[[str], bool] = os.path.isfile) -> str:
    """The interpreter to start: ``override`` (from ``machine_local.json``)
    when given; else ``configured`` if it exists; else the same-named conda env
    next to the running interpreter if that exists; else ``configured`` (the
    caller's own missing-file error then names the tracked path)."""
    if override:
        return override
    if not configured or exists(configured):
        return configured
    candidate = sibling_env_python(configured, current_exe or sys.executable)
    if candidate and exists(candidate):
        return candidate
    return configured
