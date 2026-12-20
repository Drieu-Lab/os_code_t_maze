"""
daily_water.py - the one daily water calculation for an animal (pure core).

Design §7: "Today for this animal" counts each experimental session ID once,
across tasks, relaunches and archives, adds the bottle water and supplements
already given once per daily record, credits 10% sucrose 1:1, and shows the
estimated remaining supplement as target minus total, never below zero. With
no target or incomplete evidence it shows the known amounts and says why the
estimate is unavailable: an unreadable session is not zero and minutes are not
millilitres. The Records Manager, the dashboard and the audit read this
module, so no screen has its own arithmetic (docs/decisions/0312).

Inputs are the session registry rows (``session_registry.csv``), the animal's
daily-table row, the roster's daily target, and optionally the identity
corrections (``identity_corrections``). Nothing is written and no bundle is
read: closed recordings stay as recorded and the day is recomputed from them.

What is not known is reported as a *gap*, never as zero:

``task_water_unknown`` / ``manual_water_unknown``  the registry has no figure
    (no summary, or the registry withheld it, ``history_flag`` ``water_unknown``)
``unknown_volume_deliveries``  valve commands sent with no volume estimate
``uncertain_deliveries``       writes that failed part-way (valve may have opened)
``liquid_unknown`` / ``liquid_not_credited``  the liquid is not stated, or is
    neither 10% sucrose nor water, so it is not credited toward the target
``supplement_unsplit`` / ``unreadable_cell``   the daily row's cell cannot be
    read as mL
``access_volume_unknown``  timed bottle access (minutes, or the timed_access
    method) with no volume written down
``identity_disputed`` / ``conflicting_copies``  the session's owner or numbers
    are in doubt
``correction_session_missing``  an identity correction involves this animal
    on this date but its session is not among the rows read
``no_target`` / ``evidence_incomplete``  nothing to measure against, or the
    caller knows a root was unreachable

Headless: python -m unittest tests.test_daily_water
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from tmaze.core.records import daily_log, identity_corrections as ic
from tmaze.core.reward import reward_calibration

# Only these count toward the target: 10% sucrose 1:1 (design §7) and water.
CREDITED_LIQUIDS = ("sucrose_10pct", "water")
_NO_TASK_MODES = ("free", "passive")
_AMOUNT_SLACK_ML = 0.01

_SESSION_FIELDS = ("animal", "date", "task_reward_ml", "manual_reward_ml",
                   "delivered_liquids", "unknown_deliveries",
                   "uncertain_deliveries", "history_flag", "reward_type",
                   "session_mode")


@dataclass(frozen=True)
class Gap:
    """One thing the calculation could not establish."""
    code: str
    detail: str = ""

    def text(self) -> str:
        return f"{self.code}: {self.detail}" if self.detail else self.code


@dataclass(frozen=True)
class DayWater:
    """One animal's water for one date (all volumes in mL, known amounts only)."""
    animal: str
    date: str
    task_ml: float
    manual_ml: float
    bottle_ml: float
    supplemental_ml: float
    uncredited_ml: float
    total_ml: float
    target_ml: Optional[float]
    supplement_ml: Optional[float]
    unknown_deliveries: int
    uncertain_deliveries: int
    session_ids: Tuple[str, ...]
    gaps: Tuple[Gap, ...] = field(default=())

    @property
    def complete(self) -> bool:
        return not self.gaps

    @property
    def partial_gaps(self) -> Tuple[Gap, ...]:
        """The gaps that leave an amount out of the total: all but a missing
        daily target, which affects the supplement only (docs/decisions/0337)."""
        return tuple(g for g in self.gaps if g.code != "no_target")

    @property
    def partial(self) -> bool:
        """Whether the total is known amounts only."""
        return bool(self.partial_gaps)

    def sources(self) -> Dict[str, float]:
        """The four channels :func:`dashboard.collect_water` has always shown."""
        return {"task": self.task_ml, "manual": self.manual_ml,
                "supplemental": self.supplemental_ml, "bottle": self.bottle_ml}

    def explain(self) -> str:
        """Why the supplement is not shown (or "" when it is)."""
        if self.supplement_ml is not None:
            return ""
        return "; ".join(g.text() for g in self.gaps) or "no estimate"

    def reasons(self) -> List[str]:
        """The gaps in plain words for an operator (one entry per gap; the
        codes stay in :meth:`explain` for logs and tests). Water on/off clock
        times are never mentioned or used: only a volume counts (DC11b-WATER-
        TIMES, option B)."""
        return [gap_words(g) for g in self.gaps]

    def display_lines(self) -> List[str]:
        """The two operator-facing lines every screen shows for this day: what
        is known (each channel, the total against the target) and the
        estimated remaining supplement, or why there is none."""
        known = (f"task {self.task_ml:.2f} + manual {self.manual_ml:.2f} + "
                 f"bottle {self.bottle_ml:.2f} + supplement given "
                 f"{self.supplemental_ml:.2f}")
        if self.uncredited_ml:
            known += f" - not credited {self.uncredited_ml:.2f}"
        goal = (f" of {self.target_ml:g} mL target"
                if self.target_ml is not None else "")
        lines = [f"Water today, {self.animal} {self.date}: {known} = "
                 f"{self.total_ml:.2f} mL{goal} (known amounts only)"]
        if self.supplement_ml is not None:
            lines.append("Estimated remaining supplement: "
                         f"{self.supplement_ml:.2f} mL")
        else:
            lines.append("Estimated remaining supplement: not shown - "
                         + "; ".join(self.reasons()))
        return lines

    def short_text(self) -> str:
        """One line for a status bar."""
        if self.supplement_ml is not None:
            return (f"today {self.total_ml:.2f} mL"
                    + (f" of {self.target_ml:g}" if self.target_ml else "")
                    + f", supplement still to give ~{self.supplement_ml:.2f} mL")
        return (f"today {self.total_ml:.2f} mL known; supplement not shown "
                f"({len(self.gaps)} gap{'s' if len(self.gaps) != 1 else ''}"
                "; see the session notes / Records Manager)")


_PLAIN = {
    "task_water_unknown": "task water of session {d} is unknown",
    "manual_water_unknown": "hand-given water of session {d} is unknown",
    "unknown_volume_deliveries":
        "{d} valve command(s) have no volume estimate (uncalibrated or "
        "non-centre valve)",
    "uncertain_deliveries":
        "{d} delivery write(s) failed part-way, so the valve may have opened",
    "liquid_unknown": "the liquid of session {d} is not stated",
    "liquid_not_credited": "{d} is not water or 10% sucrose, so it is not "
                           "credited",
    "supplement_unsplit": "the daily row's supplement is old free text, not a "
                          "volume",
    "unreadable_cell": "daily-table cell {d} is not a readable number",
    "access_volume_unknown":
        "timed bottle access was recorded without a volume (minutes and "
        "clock times are not millilitres)",
    "water_times_only":
        "water was recorded as on/off times without a volume, so its amount "
        "is unknown",
    "incomplete_delivery_record":
        "the delivery record of session {d} may be missing deliveries",
    "identity_disputed": "session {d} is disputed between animals",
    "correction_session_missing":
        "session {d} was corrected to or from this animal but is not in the "
        "folders read here (another experimenter's folder? add it to this "
        "profile's archives)",
    "conflicting_copies": "two copies of session {d} disagree",
    "daily_rows_conflict":
        "the daily table has rows for this day under several names of the "
        "animal ({d}) with different water; fix them in the Records Manager",
    "no_target": "no daily water target is recorded for this animal",
    "evidence_incomplete": "some records could not be read ({d})",
}


def gap_words(gap: Gap) -> str:
    """One gap in plain language (the code is the fallback)."""
    template = _PLAIN.get(gap.code)
    if template is None:
        return gap.text()
    return template.format(d=gap.detail or "?")


# ---------------------------------------------------------------- cells
def _num(value: Any) -> Optional[float]:
    """A finite number, else None: "nan" or "inf" is not a volume."""
    try:
        text = str(value).strip()
        number = float(text) if text else None
    except (TypeError, ValueError):
        return None
    return number if number is not None and math.isfinite(number) else None


def _blank(value: Any) -> bool:
    return value is None or not str(value).strip()


def _volume(value: Any) -> Tuple[Optional[float], bool]:
    """``(mL, bad)``: a blank cell is ``(None, False)``; a filled one that is
    not a finite, non-negative number is ``(None, True)``."""
    if _blank(value):
        return None, False
    number = _num(value)
    if number is None or number < 0:
        return None, True
    return number, False


def _count(value: Any) -> int:
    n = _num(value)
    return int(n) if n is not None and n > 0 else 0


def _liquids(text: Any) -> Optional[Dict[str, float]]:
    """``sucrose_10pct:0.140;water:0.070`` -> {liquid: mL}; None when blank or
    malformed."""
    if _blank(text):
        return None
    out: Dict[str, float] = {}
    for part in str(text).split(";"):
        name, _, ml = part.partition(":")
        value = _num(ml)
        if not name.strip() or value is None or value < 0:
            return None
        out[name.strip()] = out.get(name.strip(), 0.0) + value
    return out


def rig_known_ml(registry_rows: Iterable[Mapping[str, Any]]) -> float:
    """Task + manual mL the registry knows for these rows, each session once.
    For checks that compare a hand-typed number with the rig's figure."""
    return round(_Day.collect(registry_rows).known_rig_ml, 3)


# ---------------------------------------------------------------- one day
class _Day:
    """Accumulates one day's sessions. Private: callers use the functions below."""

    def __init__(self) -> None:
        self.task = 0.0
        self.manual = 0.0
        self.uncredited = 0.0
        self.unknown_deliveries = 0
        self.uncertain_deliveries = 0
        self.ids: List[str] = []
        self.gaps: List[Gap] = []

    @property
    def known_rig_ml(self) -> float:
        return self.task + self.manual

    @classmethod
    def collect(cls, rows: Iterable[Mapping[str, Any]]) -> "_Day":
        day = cls()
        for sid, rs in _group(rows):
            day._add(sid, rs)
        return day

    def _add(self, sid: str, rows: List[Mapping[str, Any]]) -> None:
        first = rows[0]
        label = sid or "(no session id)"
        if sid and any(any(str(r.get(f, "") or "").strip()
                           != str(first.get(f, "") or "").strip()
                           for f in _SESSION_FIELDS) for r in rows[1:]):
            self.gaps.append(Gap("conflicting_copies", sid))
            return
        if sid:
            self.ids.append(sid)
        mode = str(first.get("session_mode") or "").strip().lower()
        no_task = mode in _NO_TASK_MODES
        flag = str(first.get("history_flag") or "")
        task, bad_task = _volume(first.get("task_reward_ml"))
        manual, bad_manual = _volume(first.get("manual_reward_ml"))
        if "water_unknown" in flag or bad_task or (task is None and not no_task):
            self.gaps.append(Gap("task_water_unknown", label))
        # A filled cell that is not a volume is a gap even beside good task
        # water; a blank one is an older recording with no manual figure.
        if bad_manual or (manual is None and (no_task or task is None)):
            self.gaps.append(Gap("manual_water_unknown", label))
        task_ml, manual_ml = task or 0.0, manual or 0.0
        self.task += task_ml
        self.manual += manual_ml
        self.unknown_deliveries += _count(first.get("unknown_deliveries"))
        self.uncertain_deliveries += _count(first.get("uncertain_deliveries"))
        check = str(first.get("delivery_check") or "").strip()
        if check:
            self.gaps.append(Gap("incomplete_delivery_record", f"{label} ({check})"))
        self._credit(label, first, task_ml + manual_ml)

    def _credit(self, label: str, row: Mapping[str, Any], total: float) -> None:
        """Which of this session's water counts toward the target."""
        if total <= 0:
            return
        by_liquid = _liquids(row.get("delivered_liquids"))
        if by_liquid is None or abs(sum(by_liquid.values()) - total) > _AMOUNT_SLACK_ML:
            kind = str(row.get("reward_type") or "").strip()
            if not kind:
                self.gaps.append(Gap("liquid_unknown", label))
                return
            by_liquid = {reward_calibration.normalize_liquid(kind): total}
        for liquid, ml in by_liquid.items():
            if liquid not in CREDITED_LIQUIDS:
                self.uncredited += ml
                self.gaps.append(Gap("liquid_not_credited", f"{label} {liquid}"))


def _group(rows: Iterable[Mapping[str, Any]]) -> List[Tuple[str, List[Mapping[str, Any]]]]:
    """Registry rows grouped by session id, order kept; a row with no id stands
    alone (it cannot be recognised as a repeat)."""
    order: List[Tuple[str, List[Mapping[str, Any]]]] = []
    seen: Dict[str, List[Mapping[str, Any]]] = {}
    for r in rows or []:
        sid = str(r.get("session_id") or "").strip()
        if sid and sid in seen:
            seen[sid].append(r)
            continue
        group = [r]
        order.append((sid, group))
        if sid:
            seen[sid] = group
    return order


def _daily_cells(daily_row: Optional[Mapping[str, Any]]) -> Tuple[float, float, List[Gap]]:
    """(bottle mL, supplement mL, gaps) from the daily row. A blank cell is
    nothing given; a filled one that is not a volume is a gap, never zero."""
    gaps: List[Gap] = []
    row = daily_row or {}
    values = []
    for name in ("bottle_water_ml", "supp_water_ml"):
        raw = row.get(name)
        v = _num(raw)
        if _blank(raw):
            values.append(0.0)
        elif v is None or v < 0:
            gaps.append(Gap("unreadable_cell", f"{name}={str(raw).strip()!r}"))
            values.append(0.0)
        else:
            values.append(v)
    if daily_log.supp_unsplit(dict(row)):
        gaps.append(Gap("supplement_unsplit",
                        "legacy supplement text, not a volume"))
    # Water given by timed access, with no volume written down, is water of
    # unknown amount: minutes are not millilitres, and neither is silence.
    minutes = _num(row.get("supp_access_min"))
    if not _blank(row.get("supp_access_min")) and minutes is None:
        gaps.append(Gap("unreadable_cell", "supp_access_min"))
    timed = daily_log.normalize_method(row.get("water_method", "")) \
        == daily_log.METHOD_TIMED_ACCESS
    # Minutes belong with the supplement volume; the method alone needs any
    # volume at all.
    if ((minutes or 0) > 0 and not values[1]) or \
            (timed and not values[0] and not values[1]):
        gaps.append(Gap("access_volume_unknown",
                        "timed bottle access recorded without a volume"))
    # Water given at recorded clock times with no volume is water of unknown
    # amount (DC11b-WATER-TIMES, option B): say so, never show or read the times.
    elif any(not _blank(row.get(k)) for k in ("water_on", "water_off")) \
            and not values[0] and not values[1]:
        gaps.append(Gap("water_times_only"))
    return values[0], values[1], gaps


# ---------------------------------------------------------------- public
def known_sources(daily_row: Optional[Mapping[str, Any]],
                  registry_rows: Iterable[Mapping[str, Any]]) -> Dict[str, float]:
    """The four known channels for rows already chosen for one day (what
    :func:`dashboard.collect_water` returns), each session once."""
    day = _Day.collect(registry_rows)
    bottle, supp, _gaps = _daily_cells(daily_row)
    return {"task": round(day.task, 3), "manual": round(day.manual, 3),
            "supplemental": supp, "bottle": bottle}


def _norm(animal: Any) -> str:
    return str(animal or "").strip()


def _date_of_session(session_id: str) -> str:
    """The ISO date in ``<animal>_<YYYYMMDD>_<HHMMSS>``, or ""."""
    parts = session_id.rsplit("_", 2)
    if len(parts) == 3 and len(parts[1]) == 8 and parts[1].isdigit():
        ymd = parts[1]
        return f"{ymd[0:4]}-{ymd[4:6]}-{ymd[6:8]}"
    return ""


def select_rows(animal: str, date: str,
                registry_rows: Iterable[Mapping[str, Any]],
                corrections: Optional[Mapping[str, ic.Correction]] = None,
                normalize: Optional[Callable[[str], Optional[str]]] = None,
                ignored: Iterable[str] = ()
                ) -> Tuple[List[Mapping[str, Any]], List[Gap]]:
    """The registry rows that belong to ``(animal, date)`` once corrections are
    applied, and the identity gaps. A confirmed correction moves the session to
    its corrected animal; a disputed one counts for neither animal and is a
    gap for both. A correction of that date that would give this animal a
    session not among the rows (e.g. recorded under another experimenter's
    profile, whose folders are not read here) is a gap too: its water is not
    known (ADR-0319). ``ignored`` are session ids excluded on purpose.
    ``normalize`` (the roster's canonical id, e.g.
    ``AnimalRegistry.normalize``) makes "Rat 601" and "601" the same animal."""
    def who(value: Any) -> str:
        text = _norm(value)
        return (normalize(text) if normalize else None) or text

    animal, date = who(animal), _norm(date)
    corrections = corrections or {}
    chosen: List[Mapping[str, Any]] = []
    gaps: List[Gap] = []
    seen = set(_norm(s) for s in ignored or ())
    for r in registry_rows or []:
        seen.add(_norm(r.get("session_id")))
        if _norm(r.get("date")) != date:
            continue
        sid = _norm(r.get("session_id"))
        c = corrections.get(sid)
        recorded = who(r.get("animal"))
        if c is None:
            if recorded == animal:
                chosen.append(r)
        elif c.status == ic.CONFIRMED:
            if who(c.corrected_animal) == animal:
                chosen.append(r)
        elif animal in (recorded, who(c.original_animal),
                        who(c.corrected_animal)):
            gaps.append(Gap("identity_disputed", sid))
    for sid, c in corrections.items():
        if _norm(sid) in seen or _date_of_session(_norm(sid)) != date:
            continue
        if c.status == ic.CONFIRMED:
            involved = who(c.corrected_animal) == animal
        else:
            involved = animal in (who(c.original_animal), who(c.corrected_animal))
        if involved:
            gaps.append(Gap("correction_session_missing", sid))
    return chosen, gaps


# The daily-row cells _daily_cells reads, plus the legacy supplement text.
_WATER_CELLS = ("bottle_water_ml", "supp_water_ml", "supp_access_min",
                "water_method", "water_on", "water_off", "supp_water")


def daily_row_for(animal: str, date: str,
                  daily_rows: Iterable[Mapping[str, Any]] | daily_log.DailyLog,
                  normalize: Optional[Callable[[str], Optional[str]]] = None
                  ) -> Tuple[Optional[Mapping[str, Any]], List[Gap]]:
    """The daily row of ``(animal, date)`` under any of the animal's roster
    names (a Roster rename keeps the old id as an alias, and older rows keep
    it). Rows that agree on every water cell are one row; rows that disagree
    are a gap and no row, so the supplement is withheld rather than guessed
    (ADR-0321). Nothing is rewritten."""
    log = (daily_rows if isinstance(daily_rows, daily_log.DailyLog)
           else daily_log.DailyLog(list(daily_rows or []), normalize))
    animal = log.identity(animal)
    matches = log.matches(animal, date)
    # ADR-0344: a second spelling of this day is not zero outside water.
    if not daily_log.is_iso_date(date) or any(r.get("date") != date for r in matches):
        return None, [Gap("evidence_incomplete", log.conflict(animal, date))]
    if not matches:
        return None, []
    cells = {tuple(_norm(r.get(k)) for k in _WATER_CELLS) for r in matches}
    if len(cells) > 1:
        ids = ", ".join(sorted({_norm(r.get("animal_id")) for r in matches}))
        return None, [Gap("daily_rows_conflict", ids)]
    exact = [r for r in matches if _norm(r.get("animal_id")) == animal]
    return (exact or matches)[0], []


def day_water(animal: str, date: str,
              registry_rows: Iterable[Mapping[str, Any]],
              daily_row: Optional[Mapping[str, Any]] = None,
              target_ml: Any = None,
              corrections: Optional[Mapping[str, ic.Correction]] = None,
              evidence_incomplete: str = "",
              normalize: Optional[Callable[[str], Optional[str]]] = None,
              ignored: Iterable[str] = (),
              daily_gaps: Iterable[Gap] = ()
              ) -> DayWater:
    """One animal's water for one date, from ALL the registry rows (not
    pre-filtered by animal, so corrections can move a session).

    ``evidence_incomplete`` is a reason the caller knows part of the history is
    unavailable (an archive root that could not be read, or an identity
    corrections file that could not be used, see
    ``identity_corrections.load_checked``); it withholds the supplement
    estimate, never the known amounts. ``daily_gaps`` come from
    :func:`daily_row_for` (daily rows under several names that disagree)."""
    rows, gaps = select_rows(animal, date, registry_rows, corrections, normalize,
                             ignored)
    day = _Day.collect(rows)
    bottle, supp, cell_gaps = _daily_cells(daily_row)
    gaps = gaps + day.gaps + list(daily_gaps) + cell_gaps
    target = _num(target_ml)
    if target is None or target <= 0:
        target = None
        gaps.append(Gap("no_target", "no daily water target recorded"))
    if day.unknown_deliveries:
        gaps.append(Gap("unknown_volume_deliveries", str(day.unknown_deliveries)))
    if day.uncertain_deliveries:
        gaps.append(Gap("uncertain_deliveries", str(day.uncertain_deliveries)))
    if evidence_incomplete:
        gaps.append(Gap("evidence_incomplete", evidence_incomplete))
    total = round(day.task + day.manual - day.uncredited + bottle + supp, 3)
    supplement = (round(max(0.0, target - total), 2)
                  if target is not None and not gaps else None)
    return DayWater(
        animal=_norm(animal), date=_norm(date),
        task_ml=round(day.task, 3), manual_ml=round(day.manual, 3),
        bottle_ml=bottle, supplemental_ml=supp,
        uncredited_ml=round(day.uncredited, 3), total_ml=total,
        target_ml=target, supplement_ml=supplement,
        unknown_deliveries=day.unknown_deliveries,
        uncertain_deliveries=day.uncertain_deliveries,
        session_ids=tuple(day.ids), gaps=tuple(gaps))
