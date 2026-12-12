"""
settings_used.py - the bundle's record of the settings a session ran with
(pure core).

Until docs/decisions/0277 the bundle's ``config/phase3.json`` was rebuilt at
Start from the Phase 3 tab's values, with the values the roster, a cued preset
or the probe tick decided swapped in and ``<key>_field`` / ``<key>_source``
written beside each. Now ``config/phase3.json`` is the file as the tab loaded
it, and what the session used is listed here, in
``config/session_settings_used.json``::

    {"schema_version": 1, "session_id": "...", "session_mode": "phase3",
     "stage": "Phase 3", "task_label": "cued task", "settings_from": "files",
     "settings": [{"setting": "reward.pulse_ms", "value": 365,
                   "source": "animals.json"}, ...]}

One row per setting, each with where its value came from. The task tab gives
``settings_from`` and the rows; the Session panel adds the header, because the
stage (an operator override) is known only there. A Rules Shaping session
writes the same file with ``session_mode`` ``rules`` and rows from
``core/rules_settings.py`` (docs/decisions/0280), when the rules were armed at
Start.

Pure stdlib; headless tests: python -m unittest tests.test_settings_used
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from tmaze.core.session.session_meta import MODE_PHASE3, MODE_RULES

FILE_NAME = "session_settings_used.json"
# Bump when the layout of this file changes, so an offline reader can branch.
SCHEMA_VERSION = 1

# "Settings from:" (docs/decisions/0277): the roster + preset + phase3.json,
# or the tab's boxes (from WP-4M8c).
SETTINGS_FROM_FILES = "files"
SETTINGS_FROM_TAB = "tab"

_TASK_LABELS = {MODE_PHASE3: "cued task", MODE_RULES: "shaping"}


def task_label(session_mode: str) -> str:
    """"cued task" / "shaping" for the session mode; "" for any other."""
    return _TASK_LABELS.get(session_mode, "")


def build_record(*, session_id: str, session_mode: str, stage: str,
                 settings_from: str, settings: List[Dict[str, Any]]
                 ) -> Dict[str, Any]:
    """The file's content: the header, then the rows as given."""
    return {
        "schema_version": SCHEMA_VERSION,
        "session_id": session_id,
        "session_mode": session_mode,
        "stage": stage,
        "task_label": task_label(session_mode),
        "settings_from": settings_from,
        "settings": [dict(r) for r in settings],
    }


def read_record(config_dir: str) -> Optional[Dict[str, Any]]:
    """The record in a bundle's ``config/`` folder, or None when the file is
    absent (a bundle made before docs/decisions/0277, a Rules session made
    before docs/decisions/0280, or one started with the rules not armed).
    Raises ``ValueError`` (JSON errors included) when the file is there but
    is not a record, so a caller can tell "old bundle" from "broken file"."""
    path = os.path.join(config_dir, FILE_NAME)
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as fh:
        record = json.load(fh)
    if not isinstance(record, dict) or not isinstance(
            record.get("settings"), list):
        raise ValueError(f"{FILE_NAME} has no settings list")
    return record


def rows_to_nested(rows: List[Dict[str, Any]]) -> dict:
    """The rows as a nested dict in phase3.json's layout
    (``reward.pulse_ms`` -> ``{"reward": {"pulse_ms": ...}}``); the roster
    rows land under ``animals``."""
    out: dict = {}
    for row in rows:
        *parents, leaf = str(row.get("setting", "")).split(".")
        node = out
        for part in parents:
            node = node.setdefault(part, {})
        node[leaf] = row.get("value")
    return out
