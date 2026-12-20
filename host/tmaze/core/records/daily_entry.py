"""One animal and one date per Daily edit (docs/decisions/0337).

The Records Manager's Daily form edits exactly one ``daily_log.csv`` record,
keyed ``(animal_id, date)``. This core holds the decisions behind that form so
they can be tested without a display:

- which saved row an animal and date refer to (:func:`find_saved`), refusing
  when rows exist under more than one of the animal's names;
- what a record that does not exist yet starts with (:func:`new_record`):
  the latest baseline and water method, and the restriction default;
- what the operator changed (:func:`form_changes`), which saved values a
  save would replace or clear (:func:`replaced_or_cleared`);
- what to write (:func:`merge_onto_current`): only the changed fields, laid
  over the row as it is on disk at save time, refusing a field another
  editor changed differently since the form was loaded;
- the words for the weighing context and a day's record status.

Nothing here touches Tk, the filesystem or the clock.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional

from tmaze.core.records import animals, daily_log, dashboard

# The fields the form edits: everything but the key and the derived mirror.
EDIT_FIELDS = tuple(f for f in daily_log.FIELDS
                    if f not in ("animal_id", "date", "pct_baseline"))


class OutsideProfile(ValueError):
    """The saved roster no longer assigns this animal to this profile."""


def registry_for_edit(aid: str, loaded: list, saved: list,
                      profile: str) -> animals.AnimalRegistry:
    """Check the identity the operator saw against one saved roster (ADR-0340).

    A change to the animal's names can move a row out of the edit *or* bring a
    different row into it. Check both directions, even without a profile.
    Other animals and non-identity fields need not block an edit.
    """
    errors = animals.validate_records(saved) or animals.validate_records(loaded)
    if errors:
        raise ValueError("Check the animal roster and reload saved records:\n"
                         + "\n".join(errors))
    registry = animals.AnimalRegistry(saved)
    owner = animals.experimenter_key(registry.experimenter(aid))
    if profile and owner != animals.experimenter_key(profile):
        raise OutsideProfile(f"'{aid}' is not assigned to experimenter profile "
                             f"{profile} in the saved roster. Reload saved records.")
    before = next((r for r in loaded if r["id"] == aid), None)
    now = next((r for r in saved if r["id"] == aid), None)
    if (not before or not now or registry.normalize(aid) != aid
            or owner != animals.experimenter_key(before.get("experimenter"))
            or set(before.get("aliases", [])) != set(now.get("aliases", []))):
        raise ValueError(f"The ID, aliases or owner of {aid} changed or could "
                         "not be verified. Reload saved records and check the "
                         "animal before editing.")
    return registry


def _clean(row: Optional[Dict[str, str]]) -> Dict[str, str]:
    return {f: str((row or {}).get(f, "") or "").strip()
            for f in daily_log.FIELDS}


def comparable(field_name: str, value) -> str:
    """A cell as compared for "changed": trimmed, with the water regime and
    method in their stored form (a blank regime and "restriction" are the
    same saved value). A method the list does not know is compared as
    written, so it is not mistaken for a blank one."""
    text = str(value or "").strip()
    if field_name == "water_regime":
        return daily_log.normalize_regime(text)
    if field_name == "water_method":
        return (daily_log.normalize_method(text) or text) if text else ""
    return text


# --------------------------------------------------------------------------- #
# Which record
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class SavedLookup:
    """The saved row for an animal and date. ``row`` is None when there is
    none; ``conflict`` is non-empty when the record cannot be edited here
    because rows exist under several of the animal's names."""

    row: Optional[Dict[str, str]] = None
    conflict: str = ""


def find_saved(rows: Iterable[Dict[str, str]], animal_id: str, date: str,
               normalize: Optional[Callable[[str], Optional[str]]] = None
               ) -> SavedLookup:
    """The saved ``daily_log`` row for ``animal_id`` on ``date``.

    ``normalize`` maps a stored id to the roster id (aliases), so a row
    stored as "Rat 812" is found for 812; the row keeps its stored id and a
    save writes back under it. Two rows for the same animal and date under
    different names are a conflict for a person to reconcile."""
    log = daily_log.DailyLog(list(rows), normalize)
    problem = log.conflict(animal_id, date)
    if problem:
        return SavedLookup(conflict=problem)
    row = log.for_date(animal_id, date)
    return SavedLookup(row=_clean(row) if row is not None else None)


@dataclass(frozen=True)
class NewRecord:
    """A record that does not exist yet: the row the form starts from and a
    sentence per prefilled value saying where it came from."""

    row: Dict[str, str]
    prefills: List[str] = field(default_factory=list)


def new_record(log: daily_log.DailyLog, animal_id: str, date: str
               ) -> NewRecord:
    """The starting row for a new ``(animal_id, date)`` record: blank day
    fields, the restriction default, and the baseline and water method of the
    animal's latest earlier record that has one (ADR-0155)."""
    aid = str(animal_id or "").strip()
    day = str(date or "").strip()
    row = _clean({"animal_id": aid, "date": day})
    notes: List[str] = []
    base = log.latest_for(aid, day or None, having="baseline_g") if aid else None
    if base:
        row["baseline_g"] = str(base.get("baseline_g", "")).strip()
        notes.append(f"Baseline {row['baseline_g']} g from {base.get('date')}.")
    method = (log.latest_for(aid, day or None, having="water_method")
              if aid else None)
    if method:
        token = daily_log.normalize_method(method.get("water_method"))
        if token:
            row["water_method"] = token
            notes.append(f"Water method {token.replace('_', ' ')} from "
                         f"{method.get('date')}.")
    return NewRecord(row=row, prefills=notes)


# --------------------------------------------------------------------------- #
# What changed
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class FieldChange:
    field: str
    old: str
    new: str


def form_changes(loaded: Dict[str, str], form: Dict[str, str]
                 ) -> List[FieldChange]:
    """The edited fields, as (field, value when loaded, value in the form),
    in ``daily_log.FIELDS`` order."""
    out = []
    for f in EDIT_FIELDS:
        old, new = comparable(f, loaded.get(f)), comparable(f, form.get(f))
        if old != new:
            out.append(FieldChange(f, str(loaded.get(f, "") or "").strip(),
                                   str(form.get(f, "") or "").strip()))
    return out


def replaced_or_cleared(changes: Iterable[FieldChange]) -> List[FieldChange]:
    """The changes that overwrite or blank a saved value; these are shown to
    the operator, with old and new, before saving."""
    return [c for c in changes if comparable(c.field, c.old)]


# --------------------------------------------------------------------------- #
# What to write
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class FieldConflict:
    field: str
    loaded: str
    theirs: str
    mine: str


@dataclass(frozen=True)
class MergeResult:
    """``row`` to write (None when refused), the fields another editor changed
    differently (``conflicts``) and a sentence when the record itself is gone
    (``problem``)."""

    row: Optional[Dict[str, str]] = None
    conflicts: List[FieldConflict] = field(default_factory=list)
    problem: str = ""

    @property
    def ok(self) -> bool:
        return self.row is not None


def merge_onto_current(loaded: Dict[str, str], loaded_saved: bool,
                       form: Dict[str, str],
                       current: Optional[Dict[str, str]]) -> MergeResult:
    """Lay the operator's changed fields over the record as it is on disk now.

    ``loaded`` is the row the form was filled from (the saved row, or a new
    record's starting row), ``loaded_saved`` whether it was a saved row, and
    ``current`` the same record re-read at save time (None if absent). Fields
    the operator did not change keep their current values, so another editor's
    edit to a different field survives. A field both changed to different
    values is a conflict and nothing is written.

    A new record is compared with a blank row, so its prefilled values count
    as the operator's: if the record was created meanwhile, a blank cell is
    filled and a different value is a conflict. The row keeps the key it is
    stored under (an alias stays an alias); only edited schedule and method
    cells are rewritten in their canonical form.
    """
    if loaded_saved and current is None:
        return MergeResult(problem=(
            f"The saved record for {loaded.get('animal_id')} on "
            f"{loaded.get('date')} is no longer in daily_log.csv. Reload "
            "and check the file before saving."))
    reference = (loaded if loaded_saved else
                 _clean({"animal_id": loaded.get("animal_id", ""),
                         "date": loaded.get("date", "")}))
    base = _clean(current if current is not None else reference)
    conflicts = []
    changes = form_changes(reference, form)
    for change in changes:
        f = change.field
        if current is not None:
            theirs = comparable(f, current.get(f))
            if (theirs != comparable(f, reference.get(f))
                    and theirs != comparable(f, form.get(f))):
                conflicts.append(FieldConflict(
                    f, change.old, str(current.get(f, "") or "").strip(),
                    change.new))
                continue
        base[f] = change.new
    if conflicts:
        return MergeResult(conflicts=conflicts)
    key = current if current is not None else loaded
    base["animal_id"] = str(key.get("animal_id", "")).strip()
    base["date"] = str(key.get("date", "")).strip()
    edited = {c.field for c in changes}
    if "water_regime" in edited:
        base["water_regime"] = daily_log.normalize_regime(base.get("water_regime"))
    if "water_method" in edited:
        base["water_method"] = daily_log.normalize_method(base.get("water_method"))
    base["pct_baseline"] = daily_log.pct_str(base.get("weight_g"),
                                             base.get("baseline_g"))
    return MergeResult(row=base)


# --------------------------------------------------------------------------- #
# Words for the form and the history
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Weighing:
    """The weighing as entered, against the welfare threshold and the
    previous real weighing (unweighed days skipped)."""

    pct: Optional[float]
    below: bool
    previous_date: str
    previous_g: Optional[float]
    change_g: Optional[float]

    def pct_text(self) -> str:
        if self.pct is None:
            return "\u2014"
        text = f"{self.pct * 100:.1f}%"
        if self.below:
            text += f" \u2014 below {dashboard.THRESHOLD_LABEL} of baseline"
        return text

    def previous_text(self) -> str:
        if self.previous_g is None:
            return "No earlier weighing recorded."
        return f"Previous weighing {self.previous_g:g} g on {self.previous_date}."

    def change_text(self) -> str:
        return "\u2014" if self.change_g is None else f"{self.change_g:+.1f}"


def weighing(log: daily_log.DailyLog, animal_id: str, date: str,
             weight_text: str, baseline_text: str) -> Weighing:
    pct = daily_log.compute_pct_baseline(weight_text, baseline_text)
    prev = dashboard.previous_weighing(log, animal_id, date)
    try:
        this = float(str(weight_text).strip())
    except ValueError:
        this = None
    change = (round(this - prev[1], 1)
              if this is not None and prev is not None else None)
    return Weighing(pct=pct, below=dashboard.below_threshold(pct),
                    previous_date=prev[0] if prev else "",
                    previous_g=prev[1] if prev else None, change_g=change)


def record_status(row: Optional[Dict[str, str]]) -> str:
    """A day's record in words: no record, ad lib, or no weight."""
    if row is None:
        return "No daily record"
    if daily_log.is_ad_lib(row):
        return "Ad lib"
    if not daily_log.row_has_weight(row):
        return "Weight not recorded"
    return ""
