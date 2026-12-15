"""
settings_used.py - the bundle's record of the settings a session ran with
(pure core).

Until docs/decisions/0277 the bundle's ``config/phase3.json`` was rebuilt at
Start from the Phase 3 tab's values, with the values the roster, a cued preset
or the probe tick decided swapped in and ``<key>_field`` / ``<key>_source``
written beside each. Now ``config/phase3.json`` is the file as the tab loaded
it, and what the session used is listed here, in
``config/session_settings_used.json``::

    {"schema_version": 2, "session_id": "...", "session_mode": "phase3",
     "stage": "Phase 3", "task_label": "cued task", "settings_from": "files",
     "settings": [{"setting": "reward.pulse_ms", "value": 365,
                   "source": "animals.json"},
                  {"setting": "sequence.high_tone_hz", "value": 8000,
                   "source": "phase3.json", "in_effect": false}, ...]}

One row per setting, each with where its value came from. A row whose setting
had no effect that session (another setting the code reads switched it off)
also carries ``"in_effect": false``; a row with an effect carries no such
field (schema 2, docs/decisions/0283; a schema-1 record was not checked). The
task cores decide which rows: ``phase3/settings_source.not_in_effect`` and
``rules_settings``. The task tab gives
``settings_from`` and the rows; the Session panel adds the header, because the
stage (an operator override) is known only there. A Rules Shaping session
writes the same file with ``session_mode`` ``rules`` and rows from
``core/rules_settings.py`` (docs/decisions/0280), when the rules were armed at
Start. A Free Recording writes the header with ``session_mode`` ``free`` and
an empty ``settings`` list: it ran no task, so no setting was used
(docs/decisions/0284).

Pure stdlib; headless tests: python -m unittest tests.test_settings_used
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from tmaze.core.session.session_meta import MODE_FREE, MODE_PHASE3, MODE_RULES

FILE_NAME = "session_settings_used.json"
# Bump when the layout of this file changes, so an offline reader can branch.
# 2: rows that had no effect carry IN_EFFECT False (docs/decisions/0283).
SCHEMA_VERSION = 2
# Separate until each controller consumes a prepared plan. Free stays v2.
PLAN_VERSION = 3  # plan_record.py; docs/decisions/0292

# The row field marking a setting that had no effect that session; absent
# means in effect (owner: no reason field, docs/decisions/0283).
IN_EFFECT = "in_effect"

# "Settings from:" (docs/decisions/0277): the roster + preset + phase3.json,
# or the tab's boxes (from WP-4M8c).
SETTINGS_FROM_FILES = "files"
SETTINGS_FROM_TAB = "tab"

_TASK_LABELS = {MODE_PHASE3: "cued task", MODE_RULES: "shaping",
                MODE_FREE: "free recording"}


def task_label(session_mode: str) -> str:
    """"cued task" / "shaping" / "free recording" for the session mode; ""
    for any other."""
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


def mark_not_in_effect(rows: List[Dict[str, Any]],
                       settings) -> List[Dict[str, Any]]:
    """Copies of ``rows`` with ``in_effect: False`` on each row whose
    ``setting`` is in ``settings``; the other rows get no field."""
    off = frozenset(settings)
    out = []
    for row in rows:
        row = dict(row)
        row.pop(IN_EFFECT, None)
        if row.get("setting") in off:
            row[IN_EFFECT] = False
        out.append(row)
    return out


def read_record(config_dir: str) -> Optional[Dict[str, Any]]:
    """Raw record or None if absent. Absence alone does not mean old;
    use settings_evidence.read_effective for reporting (ADR-0288)."""
    path = os.path.join(config_dir, FILE_NAME)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            record = json.load(fh)
    except FileNotFoundError:
        return None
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
        path = row.get("setting")
        if not isinstance(path, str) or "." not in path or not all(path.split(".")):
            raise ValueError(f"invalid setting {path}")
        *parents, leaf = path.split(".")
        node = out
        for part in parents:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise ValueError(f"conflicting setting {path}")
        if leaf in node:
            raise ValueError(f"repeated or conflicting setting {path}")
        node[leaf] = row["value"]
    return out
