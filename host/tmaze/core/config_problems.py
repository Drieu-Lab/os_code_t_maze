"""
config_problems.py - remember which config files could not be read (pure core).

Several host config readers fall back to defaults when a file is present but
broken (a stray comma in hand-edited JSON), so the rig keeps running. Falling
back is right; doing it without a word is not (review [B-18]). Each reader
reports the problem here, and the Experiment Control window lists every
reported file in one warning at start-up (docs/decisions/0243).

Keyed by a short file name, so re-reading the same broken file does not pile up
entries; a reader that later reads the file cleanly calls :func:`resolve`.
Module-level state guarded by a lock (readers run on the Tk thread and on
worker threads). Stdlib only; headless tests: test_config_problems.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class ConfigProblem:
    """One config file that exists but could not be used."""
    name: str
    path: str
    error: str

    def describe(self) -> str:
        return f"{self.name}: {self.error}\n    ({self.path})"


_LOCK = threading.Lock()
_PROBLEMS: Dict[str, ConfigProblem] = {}


def report(name: str, path, error) -> None:
    """Record that ``name`` (at ``path``) could not be read; ``error`` is the
    exception or a short text. Replaces an earlier report for the same name."""
    text = (f"{type(error).__name__}: {error}"
            if isinstance(error, BaseException) else str(error))
    with _LOCK:
        _PROBLEMS[name] = ConfigProblem(name=name, path=str(path), error=text)


def resolve(name: str) -> None:
    """Forget a report for ``name`` (the file has since been read cleanly)."""
    with _LOCK:
        _PROBLEMS.pop(name, None)


def problems() -> List[ConfigProblem]:
    """Every outstanding problem, sorted by file name."""
    with _LOCK:
        return [_PROBLEMS[k] for k in sorted(_PROBLEMS)]


def get(name: str) -> Optional[ConfigProblem]:
    """The outstanding problem for ``name``, or None."""
    with _LOCK:
        return _PROBLEMS.get(name)


def clear() -> None:
    """Forget everything (tests)."""
    with _LOCK:
        _PROBLEMS.clear()


def summary_text(items: Optional[List[ConfigProblem]] = None) -> str:
    """The operator-facing warning text, or "" when nothing is outstanding."""
    items = problems() if items is None else items
    if not items:
        return ""
    lines = ["These settings files could not be read (each line says what the "
             "rig does instead):", ""]
    lines += [p.describe() for p in items]
    lines += ["", "Fix the file (usually a typo or a stray comma) and restart, "
              "or ask whoever maintains the rig. See docs/decisions/0243."]
    return "\n".join(lines)
