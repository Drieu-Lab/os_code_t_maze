"""Optional per-experimenter tracking startup (docs/decisions/0335).

An experimenter profile file (``host/experimenter_profiles/<INITIALS>.json``,
docs/decisions/0319) may carry a ``tracking_startup`` block asking Experiment
Control to set up tracking when it opens under that profile::

    "tracking_startup": {
        "enable_tracking": true,
        "model": "animal_ratmodel_261219.npz",
        "dlc_live": true,
        "task_position": "head"
    }

``model`` is a file name in ``host/ratmodels`` or a full path ("" = none).
``task_position`` is ``"head"`` (DLC-Live head, centre-of-mass fallback; needs
``dlc_live``) or ``"com"`` (centre of mass). Every key is optional and off by
default. Nothing here captures a background, primes a line or starts a
session. A block that cannot be read is reported, never guessed at.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

TASK_HEAD = "head"
TASK_COM = "com"
_KEYS = ("enable_tracking", "model", "dlc_live", "task_position")


class TrackingStartupError(ValueError):
    """A ``tracking_startup`` block that cannot be used, with the reason."""


@dataclass(frozen=True)
class TrackingStartup:
    enable_tracking: bool = False
    model: str = ""
    dlc_live: bool = False
    task_position: str = TASK_COM

    def requested_text(self, *, full_model: bool = False) -> str:
        """Keep compact status lines, but show the configured path before launch."""
        parts = []
        if self.enable_tracking:
            parts.append("tracking on")
        if self.model:
            parts.append(f"model {self.model if full_model else os.path.basename(self.model)}")
        if self.dlc_live:
            parts.append("DLC-Live")
        if self.task_position == TASK_HEAD:
            parts.append("head for the task (CoM fallback)")
        return ", ".join(parts) or "nothing"


def parse(raw, profile: str = "") -> Optional[TrackingStartup]:
    """The block as a :class:`TrackingStartup`, or None when the profile has
    none. Raises :class:`TrackingStartupError` for anything else than the
    documented keys and values, so a typo is reported rather than ignored."""
    who = f"Experimenter profile {profile}: " if profile else ""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TrackingStartupError(f"{who}'tracking_startup' must be an object.")
    unknown = sorted(set(raw) - set(_KEYS))
    if unknown:
        raise TrackingStartupError(
            f"{who}'tracking_startup' has unknown setting(s) {', '.join(unknown)}; "
            f"allowed: {', '.join(_KEYS)}.")
    for key in ("enable_tracking", "dlc_live"):
        if key in raw and not isinstance(raw[key], bool):
            raise TrackingStartupError(
                f"{who}'tracking_startup.{key}' must be true or false.")
    model = raw.get("model", "")
    if model is None:
        model = ""
    if not isinstance(model, str):
        raise TrackingStartupError(f"{who}'tracking_startup.model' must be a file name.")
    task = raw.get("task_position", TASK_COM)
    if task not in (TASK_HEAD, TASK_COM):
        raise TrackingStartupError(
            f"{who}'tracking_startup.task_position' must be \"head\" or \"com\" "
            f"(got {task!r}).")
    out = TrackingStartup(bool(raw.get("enable_tracking", False)), model.strip(),
                          bool(raw.get("dlc_live", False)), task)
    if out.task_position == TASK_HEAD and not out.dlc_live:
        raise TrackingStartupError(
            f"{who}'tracking_startup.task_position' \"head\" needs \"dlc_live\": true.")
    return out


def model_path(model: str, model_dir: str) -> str:
    """``model`` as a path: a full path as given, else a file in ``model_dir``."""
    return model if os.path.isabs(model) else os.path.join(model_dir, model)
