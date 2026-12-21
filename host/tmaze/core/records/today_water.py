"""
today_water.py - "today for this animal" read from the recordings themselves.

Design §7: at Stop and in the Records Manager the day's water is one account.
:func:`daily_water.day_water` is the arithmetic; this module only gathers its
inputs, so the Stop line and the Records Manager cannot differ (ADR-0313):

* the day's sessions come from the bundle folders under every recordings root
  (primary and archives), read the way the registry builder reads them, so the
  session that was just closed counts once even before the registry CSV is
  rebuilt, and a session that is both in a root and passed in ``include_dirs``
  is still one session id;
* a root that cannot be listed, a daily table (read with its strict header
  check), identity-corrections file or session exclusion list that exists but
  cannot be used, a folder of that day named like a session that cannot be
  opened or has no readable manifest (in no root), or a day with no readable
  evidence at all withholds the
  supplement estimate (``evidence_incomplete``) instead of reading as "0"; a
  file that is genuinely absent follows its own rule (no daily row, no
  corrections, nothing excluded);
* the roots are :func:`tmaze.paths.phase3_recordings_roots`: the scan folder,
  the rig's write folder and the archives, the same list for Stop, the
  Records Manager and Generate;
* sessions the operator ignored, Bench / Test Runs and failed Starts are not
  real sessions and are left out, as in the registry.

Nothing is written; closed bundles are only read.
Headless: python -m unittest tests.test_today_water
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from tmaze.core.records import daily_log, daily_water, identity_corrections
from tmaze.core.session import session_registry


def _manifest_absent(folder: str, sid: str) -> bool:
    """Only a confirmed absence permits Stop's pre-publication exception.

    A negative isfile() can also mean access denied. A directory entry
    with inaccessible metadata is not a missing manifest (ADR-0350).
    """
    name = f"session_{sid}.json"
    try:
        os.stat(os.path.join(folder, name))
    except FileNotFoundError:
        try:
            return os.path.normcase(name) not in map(os.path.normcase, os.listdir(folder))
        except OSError:
            return False
    except OSError:
        return False
    return False


def day_rows(date: str, roots: Sequence[str], daily: Optional[Any] = None,
             ignore: Optional[Iterable[str]] = None,
             include_dirs: Iterable[str] = ()) -> tuple:
    """``(rows, problems)``: registry-style rows for every real session of
    ``date`` (any animal, so a correction can move one), plus why part of the
    history could not be read. ``include_dirs`` are bundle folders to read even
    if they do not look finished yet (the session just closed). ``ignore``
    None reads the exclusion list, whose problem (if any) is one of
    ``problems``. Each root is listed once: a listing that fails is a
    problem, never "no sessions"."""
    problems: List[str] = []
    wanted = str(date).strip()
    if ignore is None:
        ignore, bad = _load_ignored()
        if bad:
            problems.append(f"session exclusion list not usable: {bad}")
    skip = set(ignore or ())
    dirs: List[tuple] = []
    seen: set = set()
    unreadable: List[tuple] = []
    for root in roots:
        if not os.path.isdir(root):
            problems.append(f"recordings root not reachable: {root}")
            continue
        try:
            bundles, bad = session_registry.scan_with_problems(root, date=wanted)
        except OSError as exc:
            problems.append(f"recordings root could not be listed: {root} ({exc})")
            continue
        unreadable.extend((root, sid, why) for sid, why in bad)
        for bundle in bundles:
            sid = session_registry._session_id_of(bundle)
            if sid in seen:
                continue
            seen.add(sid)
            dirs.append((root, bundle))
    for extra in include_dirs or ():
        sid = session_registry._session_id_of(extra)
        if sid not in seen and os.path.isdir(extra):
            # Stop can supply its directory before the manifest exists, not
            # override a manifest that exists but failed the scan (ADR-0350).
            if (any(bad_id == sid for _, bad_id, _ in unreadable)
                    and not _manifest_absent(extra, sid)):
                continue
            seen.add(sid)
            dirs.append((None, extra))
    # A copy readable in any root (or just closed) counts; an excluded
    # session never does.
    for root, sid, why in unreadable:
        if (sid not in seen and sid not in skip
                and session_registry._animal_date_from_id(sid)[1] == wanted):
            problems.append(f"session {sid} in {root} could not be read ({why})")
    rows: List[Dict[str, Any]] = []
    for found_root, bundle in dirs:
        if session_registry._session_id_of(bundle) in skip:
            continue
        try:
            row, _tags = session_registry.bundle_row(
                bundle, daily=daily, root=found_root)
        except Exception as exc:               # one unreadable bundle
            problems.append(f"session {session_registry._session_id_of(bundle)} "
                            f"could not be read ({exc})")
            continue
        if row.get("test") is True:
            continue
        rows.append(row)
    session_registry._count_repeats_once(rows)
    return rows, problems


def today(animal: str, date: str, *, roots: Sequence[str],
          daily_path: Optional[str] = None,
          target_ml: Any = None,
          corrections_path: Optional[str] = None,
          ignore: Optional[Iterable[str]] = None,
          include_dirs: Iterable[str] = (),
          normalize: Optional[Callable[[str], Optional[str]]] = None,
          extra_problems: Iterable[str] = (),
          rows_and_problems: Optional[tuple] = None
          ) -> daily_water.DayWater:
    """One animal's water for ``date`` read from the recordings, the daily
    table and the identity corrections. Never raises for unreadable inputs:
    each becomes ``evidence_incomplete``. ``extra_problems`` are reasons the
    caller already knows (e.g. a file of the session just closed was not
    saved). ``rows_and_problems`` is a :func:`day_rows` result for ``date``
    already read (one folder scan shared by several animals)."""
    problems: List[str] = [p for p in extra_problems if p]
    try:
        # Strict: a renamed column must not read as blank cells (ADR-0155).
        daily_rows = daily_log.load_rows_for_write(daily_path)
    except daily_log.RecordsFileError as exc:
        daily_rows = []
        problems.append(f"daily table could not be read: {exc}")
    log = daily_log.DailyLog(daily_rows)
    daily_row, daily_gaps = daily_water.daily_row_for(animal, date, daily_rows,
                                                      normalize)
    corrections, bad = identity_corrections.load_checked(corrections_path)
    if bad:
        problems.append(f"identity corrections not usable: {bad}")
    if ignore is None:
        ignore, bad = _load_ignored()
        if bad:
            problems.append(f"session exclusion list not usable: {bad}")
    ignore = list(ignore or ())
    rows, row_problems = rows_and_problems or day_rows(
        date, roots, daily=log, ignore=ignore, include_dirs=include_dirs)
    problems.extend(row_problems)
    return daily_water.day_water(
        animal, date, rows, daily_row, target_ml, corrections,
        evidence_incomplete="; ".join(problems), normalize=normalize,
        ignored=ignore, daily_gaps=daily_gaps)


def registry_problem(on_disk_ids: Optional[Iterable[str]],
                     indexed_ids: Iterable[str], ignored: Iterable[str],
                     date: str) -> str:
    """Why the registry CSV cannot be trusted to hold all of ``date``'s
    sessions ("" when it can): no recordings root could be reached, or a
    bundle from that date is on disk but not indexed yet. Used by screens that
    read the registry file instead of the folders."""
    if on_disk_ids is None:
        return ("recordings folders could not be reached, so the registry "
                "may be missing sessions")
    missing = [s for s in session_registry.unindexed_sessions(
        list(on_disk_ids), list(indexed_ids), set(ignored or ()))
        if session_registry._animal_date_from_id(s)[1] == str(date).strip()]
    if missing:
        return (f"{len(missing)} session(s) of this date are on disk but not "
                "in the registry yet (run Generate)")
    return ""


def _load_ignored() -> tuple:
    """``(ids, problem)`` from the session exclusion list (strict read)."""
    from tmaze.core.records import session_ignore
    try:
        return session_ignore.load_ignored_checked()
    except Exception as exc:                  # never raise into Stop
        return set(), str(exc)
