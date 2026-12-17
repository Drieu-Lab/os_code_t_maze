"""
delivery_check.py - can a recording's delivery ledger be trusted to hold every
delivery? (pure core; docs/decisions/0307, 0313)

The registry, the daily water account and the bundle audit ask the same
question, so they share this answer. A ledger that exists but cannot be
opened, has no ledger header, or disagrees with what the summary recorded at
Stop (``delivery_record``, summary v18) is never read as an empty ledger:
each such case is a named problem, and the daily account withholds its
estimate for it.

From summary v16 (the ledger's first version) the summary must carry the
record; v16-17 were written only on the dev branch, never with an animal, so
one without it is a problem too. An older recording had no ledger and is not
flagged for lacking one.

Headless: python -m unittest tests.test_today_water
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from tmaze.core.reward import deliveries, reward_accounting

LEDGER_SUMMARY_VERSION = 16
WRITE_FAILED_MARK = "deliveries write failed"


def read_ledger(path: Optional[str]) -> Tuple[Optional[List[dict]], str]:
    """``(rows, problem)``. No path: ``(None, "")``. A file that cannot be
    opened or decoded, or whose header is not the ledger's: ``(None,
    "ledger_unreadable")``, never an empty list."""
    if not path:
        return None, ""
    from tmaze.core.records import parse_commented_csv
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
        parsed = parse_commented_csv(text)
    except (OSError, UnicodeDecodeError, ValueError):
        return None, "ledger_unreadable"
    if tuple(parsed.header) != tuple(deliveries.COLUMNS):
        return None, "ledger_unreadable"
    return parsed.rows, ""


def _int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _count(value: Any) -> int:
    n = _int(value)
    return max(0, n) if n is not None else 0


def _version(summary: Dict[str, Any]) -> int:
    return _int(summary.get("schema_version")) or 0


def problems(summary: Dict[str, Any], path: Optional[str],
             rows: Optional[Sequence[Any]], read_problem: str = "",
             notes_text: str = "") -> List[str]:
    """Why the ledger at ``path`` may be missing deliveries ([] when it can be
    trusted). ``rows``/``read_problem`` are :func:`read_ledger`'s answer;
    ``notes_text`` the recording's notes file, used only for recordings
    without a ``delivery_record``."""
    out: List[str] = []
    modern = _version(summary) >= LEDGER_SUMMARY_VERSION
    record = summary.get("delivery_record")
    if modern:
        if not isinstance(record, dict):
            out.append("delivery_record_missing")
            record = None
        elif record.get("ledger_saved") is not True:
            out.append("ledger_write_failed")
    else:
        notes = notes_text + " " + " ".join(
            str((n or {}).get("text", "")) for n in (summary.get("notes") or [])
            if isinstance(n, dict))
        if WRITE_FAILED_MARK in notes:
            out.append("ledger_write_failed")
    if not path:
        if modern:
            out.append("ledger_missing")
        return out
    if read_problem or rows is None:
        out.append(read_problem or "ledger_unreadable")
        return out
    account = reward_accounting.account(rows)
    if account.unreadable:
        out.append("ledger_unreadable_rows")
    if account.task.in_progress or account.manual.in_progress:
        out.append("ledger_unfinished")
    if modern:
        man = summary.get("manual_water") or {}
        said = _count(man.get("pulses")) + _count(man.get("other_valve_pulses"))
        has = (account.manual.deliveries + account.manual.uncertain
               + account.manual.not_delivered)
        if said > has:
            out.append("ledger_behind_summary")
    if record is not None:
        if (_int(record.get("rows")) != len(rows)
                or _int(record.get("uncertain")) != account.combined.uncertain):
            out.append("ledger_disagrees_record")
        if record.get("task_from_ledger") is True and \
                not _task_agrees(summary, account):
            out.append("ledger_disagrees_summary")
    return out


def _task_agrees(summary: Dict[str, Any], account) -> bool:
    """The summary's task water is the ledger's supported task volume
    (docs/decisions/0309), within the CSV's 0.1 uL rounding per row."""
    water = summary.get("estimated_water")
    if water is None:
        return True
    ul = water.get("ul") if isinstance(water, dict) else None
    if isinstance(ul, bool) or not isinstance(ul, (int, float)) \
            or not math.isfinite(float(ul)):
        return False
    slack = 0.05 * account.task.supported + 0.1
    return abs(float(ul) - account.task.supported_ul) <= slack
