"""
identity_corrections.py - the logged animal-identity corrections (pure core).

A session's animal comes from what Start wrote. When that is wrong or in
doubt the original recording is never edited (design §8, ADR-0312). Instead
a human adds an event here, in ``records/animal/identity_corrections.csv``
of the records repo, and the daily reports read it:

- ``disputed``  - two animals may own the session. The session is counted for
  neither and both animals' daily estimates are withheld until resolved.
- ``confirmed`` - the session belongs to ``corrected_animal``. Reports count it
  there once; the recording and the registry row stay as recorded.
- ``cleared``   - the dispute is dropped and the recorded animal stands.

The file is an append-only log: one row per decision, the latest row for a
session wins, and the earlier rows stay as the history of who decided what and
on what evidence. Same commented-CSV conventions and refusal to overwrite an
unreadable file as ``session_annotations``.

Pure stdlib, headless: python -m unittest tests.test_identity_corrections
"""

from __future__ import annotations

import csv
import datetime as _dt
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from tmaze.core.records import (
    NO_MTIME_CHECK,
    RecordsFileError,
    animals,
    check_header,
    check_unchanged,
    read_commented_csv,
)

FIELDS = ["ts", "session_id", "status", "original_animal",
          "corrected_animal", "operator", "evidence"]
SCHEMA_VERSION = 1

DISPUTED, CONFIRMED, CLEARED = "disputed", "confirmed", "cleared"
STATUSES = (DISPUTED, CONFIRMED, CLEARED)


@dataclass(frozen=True)
class Correction:
    """The current decision about one session's animal."""
    session_id: str
    status: str
    original_animal: str
    corrected_animal: str


def default_path() -> str:
    return os.path.join(animals.resources_root(), "records", "animal",
                        "identity_corrections.csv")


def _clean(row: Dict[str, str]) -> Dict[str, str]:
    return {f: str(row.get(f, "") or "").strip() for f in FIELDS}


def load_rows(path: Optional[str] = None) -> List[Dict[str, str]]:
    """Best-effort read; [] when the file is missing or unreadable."""
    try:
        parsed = read_commented_csv(path or default_path())
    except (OSError, ValueError):
        return []
    return [_clean(r) for r in parsed.rows]


def load_rows_for_write(path: Optional[str] = None) -> List[Dict[str, str]]:
    """Absent -> []; present but unreadable or from a newer schema -> raise,
    so a save can never replace the log with only the new row."""
    p = path or default_path()
    if not os.path.exists(p):
        return []
    try:
        with open(p, "r", encoding="utf-8-sig", newline="") as fh:
            conflict = any(line.startswith(("<<<<<<<", "=======", ">>>>>>>"))
                           for line in fh)
        parsed = read_commented_csv(p)
    except (OSError, ValueError) as exc:
        raise RecordsFileError(
            f"{p} exists but could not be read ({exc}); refusing to overwrite "
            "it, which would drop the decisions already in the file.") from exc
    problems = check_header(parsed.header, FIELDS, parsed.schema_version,
                            SCHEMA_VERSION)
    if conflict:
        problems.append("It contains unresolved merge-conflict markers.")
    if list(parsed.header) != FIELDS:
        problems.append("Its header is not the full version-1 column list.")
    if problems:
        raise RecordsFileError(f"{p} is not safe to save into: "
                               + " ".join(problems))
    return [_clean(r) for r in parsed.rows]


def resolve(rows: List[Dict[str, str]]) -> Dict[str, Correction]:
    """``{session_id: Correction}`` - the latest well-formed row per session
    (file order is the order of decisions). A ``cleared`` session reads as its
    recorded animal and is omitted. A malformed or unknown-status row is
    ignored rather than guessed at."""
    out: Dict[str, Correction] = {}
    for raw in rows or []:
        r = _clean(raw)
        sid = r["session_id"]
        if not sid or r["status"] not in STATUSES:
            continue
        if r["status"] == CLEARED:
            out.pop(sid, None)
            continue
        if not r["corrected_animal"]:
            continue
        out[sid] = Correction(sid, r["status"], r["original_animal"],
                              r["corrected_animal"])
    return out


def load(path: Optional[str] = None) -> Dict[str, Correction]:
    return resolve(load_rows(path))


def load_checked(path: Optional[str] = None) -> Tuple[Dict[str, Correction], str]:
    """``(corrections, problem)``. ``problem`` is "" when the log is absent or
    readable, else why it could not be used (unreadable, wrong header, newer
    schema, merge markers). An unusable log must never look like "no
    corrections": pass the problem to ``daily_water.day_water`` as
    ``evidence_incomplete`` so the day's estimate is withheld."""
    try:
        return resolve(load_rows_for_write(path)), ""
    except RecordsFileError as exc:
        return {}, str(exc)


def validate_event(event: Dict[str, str], registry=None) -> List[str]:
    """Why an event may not be saved; [] when it may. Every decision names who
    made it, and a decision that moves or doubts an animal names the evidence.
    With a loaded roster (``registry``) both animals must be on it."""
    r = _clean(event)
    problems = []
    if registry is not None and getattr(registry, "available", False):
        for f in ("original_animal", "corrected_animal"):
            if r[f] and registry.normalize(r[f]) is None:
                problems.append(f"{f} {r[f]!r} is not on the roster")
        a, b = (registry.normalize(r[f]) for f in
                ("original_animal", "corrected_animal"))
        if a and a == b:
            problems.append("original and corrected animal are the same rat")
    if not r["session_id"]:
        problems.append("session_id is required")
    if r["status"] not in STATUSES:
        problems.append(f"status must be one of {', '.join(STATUSES)}")
    if not r["operator"]:
        problems.append("operator is required")
    if r["status"] in (DISPUTED, CONFIRMED):
        if not r["original_animal"] or not r["corrected_animal"]:
            problems.append("original_animal and corrected_animal are required")
        elif r["original_animal"] == r["corrected_animal"]:
            problems.append("the two animals must differ")
        if not r["evidence"]:
            problems.append("evidence is required")
    return problems


def append_event(event: Dict[str, str], path: Optional[str] = None,
                 expect_mtime=NO_MTIME_CHECK,
                 now: Optional[_dt.datetime] = None,
                 registry=None) -> Dict[str, str]:
    """Add one decision to the end of the log (atomic rewrite, nothing else
    changes). With a loaded roster the animals are saved under their canonical
    ids (an alias such as "Rat 601" becomes "601") and an unknown one is
    refused. Raises ``ValueError`` for an invalid event and
    :class:`RecordsFileError` for an unreadable or changed file."""
    problems = validate_event(event, registry)
    if problems:
        raise ValueError("; ".join(problems))
    p = path or default_path()
    check_unchanged(p, expect_mtime)
    rows = load_rows_for_write(p)
    new = _clean(event)
    if registry is not None and getattr(registry, "available", False):
        for f in ("original_animal", "corrected_animal"):
            if new[f]:
                new[f] = registry.normalize(new[f])
    if not new["ts"]:
        new["ts"] = (now or _dt.datetime.now()).isoformat(timespec="seconds")
    rows.append(new)
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(f"# schema_version={SCHEMA_VERSION}\n")
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, p)
    return new
