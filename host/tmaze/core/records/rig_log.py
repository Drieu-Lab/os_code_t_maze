"""
rig_log.py - the rig-wide notes log (pure core).

Session notes (``session_notes``, ADR-0074) belong to one session and live in
its bundle; the daily table's ``notes`` belong to one rat on one day. Neither
has a home for notes about the RIG or the lab environment that cut across rats
and sessions - "left solenoid dripping", "new bedding vendor from today", a bug
to fix. This core is that home: an ordered list of :class:`RigNote` entries
kept in ``records/rig/rig_log.jsonl`` in the sibling resources repo, beside the
other records files (see docs/decisions/0235).

A note is linked to sessions by the PERIOD it applies to, not by when it was
typed: ``effective_from`` (defaults to the moment it was written, can be
backdated) and an optional ``effective_to``. So a note jotted days later ("the
cue speaker has been loose since Monday") still reaches the right sessions when
the session registry is rebuilt (:func:`applies_to`). Resolving a note ends its
period at the resolve time unless an end was already set; reopening clears the
end only if resolving had set it.

Each note has a ``category`` from a small, editable list kept in
``host/rig_log_categories.json`` (seeded with :data:`DEFAULT_CATEGORIES`). A
note whose category was later removed from the list still loads and keeps its
stored name.

On disk: JSON Lines, a first line ``{"schema_version": N}`` then one compact
object per note. The whole file is rewritten atomically (temp + ``os.replace``)
on each save, like the session notes file, because notes can be edited and
deleted. Reads are best-effort (:func:`load`); the save path uses the strict
:func:`load_for_write`, which refuses an unreadable or newer-schema file rather
than overwriting it, and :func:`save` takes the file's modification time from
when it was read so a concurrent edit is not silently overwritten (ADR-0155).

Pure stdlib, no Tk. Headless tests: python -m unittest tests.test_rig_log.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from tmaze.core.records import (
    NO_MTIME_CHECK,
    RecordsFileError,
    animals,
    check_unchanged,
    file_mtime,
    records_changelog,
)
from tmaze.paths import host_dir

SCHEMA_VERSION = 1

STATUS_OPEN = "open"
STATUS_RESOLVED = "resolved"
STATUSES = (STATUS_OPEN, STATUS_RESOLVED)

# The category whose open/resolved status the GUI highlights.
BUG = "bug"
DEFAULT_CATEGORIES = ["bug", "rig_hardware", "environment", "procedure",
                      "observation"]

_ID_PREFIX = "rn-"

# How the log names itself in records_changes.csv (the ``file`` column).
CHANGELOG_FILE = "rig_log.jsonl"


@dataclass
class RigNote:
    """One rig-wide note.

    ``animals`` empty means the note applies to every rat. ``effective_to``
    None with ``status`` open means the note still applies. ``end_from_resolve``
    records that :meth:`RigLog.resolve` (not a human) set ``effective_to``, so
    :meth:`RigLog.reopen` knows whether to clear it. ``session_id`` is set when
    the note was written while a session was running.
    """
    id: str
    created_iso: str
    operator: str
    category: str
    text: str
    effective_from: str
    status: str = STATUS_OPEN
    effective_to: Optional[str] = None
    end_from_resolve: bool = False
    resolved_iso: Optional[str] = None
    resolved_by: Optional[str] = None
    animals: List[str] = field(default_factory=list)
    session_id: Optional[str] = None
    edited_iso: Optional[str] = None

    def is_open(self) -> bool:
        return self.status != STATUS_RESOLVED

    def is_bug(self) -> bool:
        return self.category.lower() == BUG

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "created_iso": self.created_iso,
            "operator": self.operator,
            "category": self.category,
            "text": self.text,
            "status": self.status,
            "effective_from": self.effective_from,
            "effective_to": self.effective_to,
            "end_from_resolve": self.end_from_resolve,
            "resolved_iso": self.resolved_iso,
            "resolved_by": self.resolved_by,
            "animals": list(self.animals),
            "session_id": self.session_id,
            "edited_iso": self.edited_iso,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "RigNote":
        """Rebuild a note, tolerating missing optional keys. Raises
        ``KeyError``/``TypeError``/``ValueError`` on a record without an id."""
        nid = str(d["id"]).strip()
        if not nid:
            raise ValueError("rig note without an id")
        created = str(d.get("created_iso") or "")
        status = str(d.get("status") or STATUS_OPEN)
        return cls(
            id=nid,
            created_iso=created,
            operator=str(d.get("operator") or ""),
            category=str(d.get("category") or ""),
            text=str(d.get("text") or ""),
            effective_from=str(d.get("effective_from") or created),
            status=status if status in STATUSES else STATUS_OPEN,
            effective_to=d.get("effective_to") or None,
            end_from_resolve=bool(d.get("end_from_resolve", False)),
            resolved_iso=d.get("resolved_iso") or None,
            resolved_by=d.get("resolved_by") or None,
            animals=_clean_animals(d.get("animals")),
            session_id=d.get("session_id") or None,
            edited_iso=d.get("edited_iso") or None,
        )

    def as_flat_row(self) -> Dict[str, str]:
        """The note as a row of strings, for the records change log
        (``records_changelog.record`` with key field ``id``)."""
        row = {k: ("" if v is None else str(v))
               for k, v in self.as_dict().items()}
        row["animals"] = ";".join(self.animals)
        row["end_from_resolve"] = "true" if self.end_from_resolve else ""
        return row


class RigLog:
    """An ordered list of :class:`RigNote` with add / edit / resolve / reopen /
    delete. Single-threaded like the other cores (the Tk thread is the sole
    caller); the shell saves with :func:`save` after each change."""

    def __init__(self, notes: Optional[Iterable[RigNote]] = None) -> None:
        self._notes: List[RigNote] = list(notes or [])

    # --------------------------------------------------------------- mutate
    def add(self, text: str, *, category: str, operator: str, created_iso: str,
            effective_from: Optional[str] = None,
            effective_to: Optional[str] = None,
            animals: Optional[Iterable[str]] = None,
            session_id: Optional[str] = None) -> RigNote:
        """Append a new open note and return it. ``effective_from`` defaults to
        ``created_iso``. Raises ``ValueError`` on an empty category, an
        unparseable date, or an end before the start."""
        cat = _clean(category)
        if not cat:
            raise ValueError("a rig note needs a category")
        start = _clean(effective_from) or created_iso
        end = _clean(effective_to) or None
        _check_period(start, end)
        note = RigNote(id=self._new_id(created_iso), created_iso=created_iso,
                       operator=_clean(operator), category=cat,
                       text=str(text or "").strip(), effective_from=start,
                       effective_to=end, animals=_clean_animals(animals),
                       session_id=_clean(session_id) or None)
        self._notes.append(note)
        return note

    def edit(self, note_id: str, *, edited_iso: str,
             text: Optional[str] = None, category: Optional[str] = None,
             effective_from: Optional[str] = None,
             effective_to: Optional[str] = None, clear_end: bool = False,
             animals: Optional[Iterable[str]] = None) -> Optional[RigNote]:
        """Change the given fields of a note in place and stamp ``edited_iso``.
        Arguments left as None are unchanged; ``clear_end=True`` removes the
        end date. Returns the note, or None if ``note_id`` isn't found. Raises
        ``ValueError`` on an empty category, a bad date or an inverted period
        (the note is left unchanged)."""
        n = self.get(note_id)
        if n is None:
            return None
        new_cat = n.category if category is None else _clean(category)
        if not new_cat:
            raise ValueError("a rig note needs a category")
        new_from = n.effective_from if effective_from is None \
            else _clean(effective_from)
        if not new_from:
            raise ValueError("a rig note needs a start (effective_from)")
        if clear_end:
            new_to: Optional[str] = None
        elif effective_to is None:
            new_to = n.effective_to
        else:
            new_to = _clean(effective_to) or None
        _check_period(new_from, new_to)
        if text is not None:
            n.text = str(text).strip()
        n.category = new_cat
        if new_to != n.effective_to:
            n.end_from_resolve = False
        n.effective_from, n.effective_to = new_from, new_to
        if animals is not None:
            n.animals = _clean_animals(animals)
        n.edited_iso = edited_iso
        return n

    def resolve(self, note_id: str, *, resolved_iso: str,
                resolved_by: str) -> Optional[RigNote]:
        """Mark a note resolved. Ends its period at ``resolved_iso`` unless an
        end was already set (or would fall before the start). Returns the note,
        or None if absent."""
        n = self.get(note_id)
        if n is None:
            return None
        n.status = STATUS_RESOLVED
        n.resolved_iso = resolved_iso
        n.resolved_by = _clean(resolved_by) or None
        if n.effective_to is None and _not_before(resolved_iso,
                                                  n.effective_from):
            n.effective_to = resolved_iso
            n.end_from_resolve = True
        return n

    def reopen(self, note_id: str) -> Optional[RigNote]:
        """Mark a note open again, clearing the end only if resolving set it."""
        n = self.get(note_id)
        if n is None:
            return None
        n.status = STATUS_OPEN
        n.resolved_iso = None
        n.resolved_by = None
        if n.end_from_resolve:
            n.effective_to = None
            n.end_from_resolve = False
        return n

    def delete(self, note_id: str) -> bool:
        n = self.get(note_id)
        if n is None:
            return False
        self._notes.remove(n)
        return True

    # ----------------------------------------------------------------- read
    def get(self, note_id: str) -> Optional[RigNote]:
        nid = str(note_id).strip()
        for n in self._notes:
            if n.id == nid:
                return n
        return None

    def notes(self) -> List[RigNote]:
        """The live ordered list (do not mutate in place)."""
        return self._notes

    def __len__(self) -> int:
        return len(self._notes)

    def filter(self, *, category: Optional[str] = None,
               status: Optional[str] = None, animal: Optional[str] = None,
               start: Optional[str] = None,
               end: Optional[str] = None) -> List[RigNote]:
        """Notes matching every given filter, newest ``effective_from`` first.

        ``category`` matches case-insensitively; ``status`` is ``open`` /
        ``resolved`` (None = all); ``animal`` keeps notes for all rats plus
        those naming it; ``start``/``end`` keep notes whose period overlaps
        that range (either may be None for an open-ended range)."""
        out = []
        for n in self._notes:
            if category and n.category.lower() != category.lower():
                continue
            if status == STATUS_OPEN and not n.is_open():
                continue
            if status == STATUS_RESOLVED and n.is_open():
                continue
            if animal is not None and not _animal_matches(n, animal):
                continue
            if (start or end) and not _overlaps(n, start, end):
                continue
            out.append(n)
        return sorted(out, key=lambda n: _sort_key(n.effective_from),
                      reverse=True)

    def for_session(self, start_iso: str, end_iso: Optional[str],
                    animal: Optional[str]) -> List[RigNote]:
        """Notes that applied to a session, oldest first (see
        :func:`applies_to`)."""
        hits = [n for n in self._notes
                if applies_to(n, start_iso, end_iso, animal)]
        return sorted(hits, key=lambda n: _sort_key(n.effective_from))

    # ----------------------------------------------------------- serialize
    def render_jsonl(self) -> str:
        """The whole log as JSON Lines: a schema line, then one note per line
        in stored order."""
        lines = [json.dumps({"schema_version": SCHEMA_VERSION})]
        lines += [json.dumps(n.as_dict(), ensure_ascii=False)
                  for n in self._notes]
        return "\n".join(lines) + "\n"

    def flat_rows(self) -> List[Dict[str, str]]:
        """Every note as a row of strings, for the records change log."""
        return [n.as_flat_row() for n in self._notes]

    def _new_id(self, created_iso: str) -> str:
        """A readable id from the creation time (``rn-20261203-055812``), with
        ``-2``, ``-3``... appended if that second is already taken."""
        stamp = "".join(ch for ch in created_iso[:19] if ch.isdigit())
        base = _ID_PREFIX + (stamp[:8] + "-" + stamp[8:14] if len(stamp) >= 14
                             else stamp or "note")
        taken = {n.id for n in self._notes}
        nid, k = base, 2
        while nid in taken:
            nid, k = f"{base}-{k}", k + 1
        return nid


# --------------------------------------------------------------------------- #
# Display (what the Records Manager's Rig log table shows)
# --------------------------------------------------------------------------- #

TABLE_COLUMNS = ("status", "category", "period", "animals", "text", "operator")
ALL_ANIMALS_LABEL = "all"
_TEXT_PREVIEW_CHARS = 80


def short_time(text: Optional[str]) -> str:
    """``YYYY-MM-DD HH:MM`` for a date-time, the date alone for a bare date,
    the raw text if it doesn't parse, "" for None."""
    s = _clean(text)
    if not s:
        return ""
    if len(s) == 10:
        return s
    t = parse_time(s)
    return t.strftime("%Y-%m-%d %H:%M") if t else s


def period_label(note: RigNote) -> str:
    """``from -> to``, with ``now`` for an open-ended note still open."""
    end = short_time(note.effective_to) or ("now" if note.is_open() else "?")
    return f"{short_time(note.effective_from)} -> {end}"


def table_row(note: RigNote) -> Tuple[str, ...]:
    """The note's cells in :data:`TABLE_COLUMNS` order; the text is its first
    line, cut to a preview length."""
    first = (note.text.splitlines() or [""])[0]
    if len(first) > _TEXT_PREVIEW_CHARS or "\n" in note.text:
        first = first[:_TEXT_PREVIEW_CHARS].rstrip() + "..."
    return (note.status, note.category, period_label(note),
            ", ".join(note.animals) or ALL_ANIMALS_LABEL, first, note.operator)


def is_open_bug(note: RigNote) -> bool:
    """Whether the table should highlight this note (an unresolved bug)."""
    return note.is_bug() and note.is_open()


# --------------------------------------------------------------------------- #
# Linking notes to sessions
# --------------------------------------------------------------------------- #

def applies_to(note: RigNote, start_iso: str, end_iso: Optional[str],
               animal: Optional[str]) -> bool:
    """Whether ``note`` applied to a session from ``start_iso`` to ``end_iso``
    for ``animal``: its period overlaps the session and it names no rats or
    names this one. An unknown session end counts as the start (a point).
    Unparseable times never match."""
    if animal is not None and not _animal_matches(note, animal):
        return False
    return _overlaps(note, start_iso, end_iso or start_iso)


def _overlaps(note: RigNote, start_iso: Optional[str],
              end_iso: Optional[str]) -> bool:
    n_from = parse_time(note.effective_from)
    n_to = parse_time(note.effective_to, end_of_day=True) \
        if note.effective_to else None
    if n_from is None or (note.effective_to and n_to is None):
        return False
    s = parse_time(start_iso) if start_iso else None
    e = parse_time(end_iso, end_of_day=True) if end_iso else None
    if (start_iso and s is None) or (end_iso and e is None):
        return False
    if e is not None and n_from > e:
        return False
    if s is not None and n_to is not None and n_to < s:
        return False
    return True


def _animal_matches(note: RigNote, animal: str) -> bool:
    if not note.animals:
        return True
    a = str(animal).strip().lower()
    return any(x.lower() == a for x in note.animals)


def parse_time(text: Optional[str], *,
               end_of_day: bool = False) -> Optional[_dt.datetime]:
    """Parse an ISO date or date-time into a naive LOCAL datetime, or None.

    Offset-aware stamps (ADR-0182) are converted to this host's local time and
    naive ones (older bundles, hand-typed dates) are taken as local, so the two
    compare. A bare date means the start of that day, or with
    ``end_of_day=True`` its last moment, so an end date typed as a day
    includes the whole day."""
    s = _clean(text)
    if not s:
        return None
    try:
        if len(s) == 10:
            d = _dt.date.fromisoformat(s)
            t = _dt.time.max if end_of_day else _dt.time.min
            return _dt.datetime.combine(d, t)
        dt = _dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt


def _check_period(start: str, end: Optional[str]) -> None:
    s = parse_time(start)
    if s is None:
        raise ValueError(f"start {start!r} is not a date or date-time")
    if end is None:
        return
    e = parse_time(end, end_of_day=True)
    if e is None:
        raise ValueError(f"end {end!r} is not a date or date-time")
    if e < s:
        raise ValueError("the end is before the start")


def _not_before(later: str, earlier: str) -> bool:
    a, b = parse_time(later), parse_time(earlier)
    return a is not None and b is not None and a >= b


def _sort_key(text: str) -> _dt.datetime:
    return parse_time(text) or _dt.datetime.min


def _clean(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _clean_animals(values: Optional[Iterable[Any]]) -> List[str]:
    if values is None or isinstance(values, str):
        values = [] if not values else str(values).replace(",", ";").split(";")
    out: List[str] = []
    for v in values:
        c = _clean(v)
        if c and c.lower() not in (x.lower() for x in out):
            out.append(c)
    return out


# --------------------------------------------------------------------------- #
# File edge
# --------------------------------------------------------------------------- #

def changes(before: RigLog, after: RigLog) -> List[records_changelog.Change]:
    """The per-field changes that turn ``before`` into ``after``, keyed by note
    id, for ``records_changelog.append(..., file=CHANGELOG_FILE)``."""
    return records_changelog.diff_rows(before.flat_rows(), after.flat_rows(),
                                       ["id"])


def add_and_save(text: str, *, category: str, operator: str, source: str,
                 created_iso: str, path: Optional[str] = None,
                 changelog_path: Optional[str] = None,
                 **fields: Any) -> RigNote:
    """Add one note to the file on disk and log it - the whole write for a
    quick note from outside the Records Manager. Re-reads the file strictly,
    adds the note (``fields``: ``effective_from``, ``effective_to``,
    ``animals``, ``session_id``), saves against the modification time just
    read, then appends the change-log lines. Raises ``ValueError`` (bad input)
    or :class:`RecordsFileError` (unsafe file) before anything is written."""
    p = path or default_rig_log_path()
    seen = file_mtime(p)
    before = load_for_write(p)
    after = parse_jsonl(before.render_jsonl())[0]
    note = after.add(text, category=category, operator=operator,
                     created_iso=created_iso, **fields)
    save(after, p, expect_mtime=seen)
    records_changelog.append(changes(before, after), operator, source,
                             CHANGELOG_FILE, path=changelog_path)
    return note


def default_rig_log_path() -> str:
    """Path to ``records/rig/rig_log.jsonl`` in the resources repo."""
    return os.path.join(animals.resources_root(), "records", "rig",
                        "rig_log.jsonl")


def parse_jsonl(text: str) -> Tuple[RigLog, Optional[int]]:
    """Rebuild a log from JSON Lines text; returns ``(log, schema_version)``.

    Blank and malformed lines (e.g. a crash mid-write) are skipped. The schema
    version is None when the text has no schema line."""
    notes: List[RigNote] = []
    version: Optional[int] = None
    seen = set()
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        if "id" not in obj:
            if "schema_version" in obj:
                try:
                    version = int(obj["schema_version"])
                except (TypeError, ValueError):
                    pass
            continue
        try:
            note = RigNote.from_dict(obj)
        except (KeyError, TypeError, ValueError):
            continue
        if note.id not in seen:
            seen.add(note.id)
            notes.append(note)
    return RigLog(notes), version


def load(path: Optional[str] = None) -> RigLog:
    """Load the log best-effort: an empty log if the file is missing or
    unreadable (so readers like the registry still run)."""
    p = path or default_rig_log_path()
    try:
        with open(p, "r", encoding="utf-8") as fh:
            return parse_jsonl(fh.read())[0]
    except (OSError, UnicodeDecodeError):
        return RigLog()


def load_for_write(path: Optional[str] = None) -> RigLog:
    """Like :func:`load`, but for the save path: an absent file is an empty
    log; a present file that can't be read, or that was written by newer
    software (higher ``schema_version``), raises :class:`RecordsFileError`
    rather than being overwritten."""
    p = path or default_rig_log_path()
    if not os.path.exists(p):
        return RigLog()
    try:
        with open(p, "r", encoding="utf-8") as fh:
            log, version = parse_jsonl(fh.read())
    except (OSError, UnicodeDecodeError) as exc:
        raise RecordsFileError(
            f"{p} exists but could not be read ({exc}); refusing to overwrite "
            "it, which would drop the notes already in the file.") from exc
    if version is not None and version > SCHEMA_VERSION:
        raise RecordsFileError(
            f"{p} has schema_version={version}, newer than this software "
            f"({SCHEMA_VERSION}); update the software before saving.")
    return log


def save(log: RigLog, path: Optional[str] = None,
         expect_mtime=NO_MTIME_CHECK) -> None:
    """Write the log atomically (temp + ``os.replace``). ``expect_mtime`` is
    the file's :func:`tmaze.core.records.file_mtime` when it was read; a
    changed file raises :class:`RecordsFileError` before anything is written."""
    p = path or default_rig_log_path()
    check_unchanged(p, expect_mtime)
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(log.render_jsonl())
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, p)


# --------------------------------------------------------------------------- #
# Category list
# --------------------------------------------------------------------------- #

def default_categories_path() -> str:
    """Path to ``host/rig_log_categories.json``."""
    return os.path.join(str(host_dir()), "rig_log_categories.json")


def clean_categories(names: Iterable[Any]) -> List[str]:
    """Trimmed, non-empty names with case-insensitive duplicates dropped."""
    out: List[str] = []
    for name in names:
        c = _clean(name)
        if c and c.lower() not in (x.lower() for x in out):
            out.append(c)
    return out


def load_categories(path: Optional[str] = None) -> List[str]:
    """The category list; :data:`DEFAULT_CATEGORIES` if the file is missing,
    malformed or empty."""
    p = path or default_categories_path()
    try:
        with open(p, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return list(DEFAULT_CATEGORIES)
    names = raw.get("categories") if isinstance(raw, dict) else None
    cleaned = clean_categories(names) if isinstance(names, list) else []
    return cleaned or list(DEFAULT_CATEGORIES)


def save_categories(names: Iterable[Any], path: Optional[str] = None) -> None:
    """Write the category list atomically. Raises ``ValueError`` if it would
    be empty."""
    cleaned = clean_categories(names)
    if not cleaned:
        raise ValueError("the category list must not be empty")
    p = path or default_categories_path()
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    body = {"_schema": {"note": "Rig-log note categories (ADR-0235). Edited "
                                "from the Records Manager's Rig log tab."},
            "categories": cleaned}
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps(body, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, p)


def categories_with(names: List[str], log: RigLog) -> List[str]:
    """The category list plus any category used in ``log`` but no longer in
    the list (so old notes still show and filter by their stored name)."""
    out = list(names)
    for n in log.notes():
        if n.category and n.category.lower() not in (x.lower() for x in out):
            out.append(n.category)
    return out
