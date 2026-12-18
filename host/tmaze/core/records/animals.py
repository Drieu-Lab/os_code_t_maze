"""
animals.py - canonical animal identity + the resources-repo path resolver (pure core).

Session recordings are joined to husbandry data by animal id + date. Historically
that id was whatever free text the operator typed into the Task tab, slugged by
``protocol.sanitize_animal_id`` - so "Rat 600", "600 " and a typo like "60O" all
produced *different* keys, and a mistyped id quietly minted an orphan recording.

This core gives identity a single source of truth: a small canonical list
(``records/animal/animals.json`` in the sibling ``os_code_t_maze_resources`` repo)
of the lab's rat ids plus aliases. At Session Start the entered id is normalized
against it (see docs/decisions/0075). Matching is *loose* - case-, space- and
punctuation-insensitive - so "Rat 600" resolves to the canonical "600".

Both repos are always checked out on the rig, but the rig must still run if the
resources repo is missing/renamed: every read here is best-effort and
:func:`load_registry` returns an empty (``available == False``) registry rather
than raising, so the caller falls back to the old slug behaviour.

This module also owns the one **resources-repo path resolver** (:func:`resources_root`)
that the later workstreams reuse to find the daily husbandry table, etc.

Pure stdlib (``json`` / ``os``), no Tk/serial, headlessly testable.

Headless tests: python -m unittest test_animals.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
from typing import Dict, List, Optional

from tmaze.core.records import NO_MTIME_CHECK, RecordsFileError, check_unchanged
from tmaze.paths import is_worktree_checkout, repo_root

# Environment override for the sibling resources repo location; when unset we use
# the default sibling folder next to this repo (both are checked out together on
# the rig PC). See docs/decisions/0075.
RESOURCES_ENV = "OS_CODE_T_MAZE_RESOURCES"

# The resources repo is the code-repo root's sibling. Find that root by landmark
# search (tmaze.paths.repo_root) rather than counting ".." from this file, so it
# is unaffected by this module's depth in the package (see docs/decisions/0083).
_DEFAULT_RESOURCES = os.path.join(
    os.path.dirname(str(repo_root())), "os_code_t_maze_resources")


def resources_root() -> str:
    """Absolute path to the sibling ``os_code_t_maze_resources`` repo.

    Honours the ``OS_CODE_T_MAZE_RESOURCES`` env override, else the default
    sibling folder. Returns the path whether or not it exists - callers read
    best-effort and degrade gracefully when it's absent (docs/decisions/0075).

    Raises RuntimeError in a git worktree without the override: the default
    sibling of the dev worktree is the LIVE records repo (docs/decisions/0260).
    """
    override = os.environ.get(RESOURCES_ENV)
    if override:
        return override
    problem = dev_isolation_problem()
    if problem:
        raise RuntimeError(problem)
    return _DEFAULT_RESOURCES


def dev_isolation_problem() -> Optional[str]:
    """A message when this code runs from a git worktree (the dev copy) without
    ``OS_CODE_T_MAZE_RESOURCES`` set, i.e. without ``host/dev_preflight.ps1``;
    else None. The live checkout is a normal clone and always gets None
    (docs/decisions/0260)."""
    if os.environ.get(RESOURCES_ENV) or not is_worktree_checkout():
        return None
    return (f"This is the dev copy of the code ({repo_root()}), started without "
            f"its isolation settings, so it would use the LIVE records in "
            f"{_DEFAULT_RESOURCES}. Open PowerShell in {repo_root()}, run "
            f"'. .\\host\\dev_preflight.ps1' and start the program from that window.")


def animals_json_path() -> str:
    """Path to the canonical animal-id list inside the resources repo."""
    return os.path.join(resources_root(), "records", "animal", "animals.json")


def _key(value: object) -> str:
    """Loose match key: lower-case alphanumerics only (spaces/punctuation
    dropped), so ``Rat 600``, ``600 `` and ``rat600`` collapse together."""
    return "".join(ch for ch in str(value).strip().lower() if ch.isalnum())


class AnimalRegistry:
    """The canonical ids + their aliases, with loose normalization.

    Single-threaded like the other cores. ``available`` is False for an empty
    registry (e.g. the list wasn't found) so the caller can tell "unknown id"
    apart from "couldn't validate" and only warn in the former case.
    """

    def __init__(self, animals: Optional[List[Dict[str, object]]] = None) -> None:
        self._ids: List[str] = []
        self._by_key: Dict[str, str] = {}
        self._dob: Dict[str, str] = {}
        # Per-animal cue->side mapping, only stored for animals that set it as a
        # real bool; an unset / non-bool cell is simply absent here (v3, ADR-0186).
        self._high_tone: Dict[str, bool] = {}
        # Per-animal water budget (v4, ADR-0191): an explicit per-reward volume
        # (uL) that wins when set, and the daily water target (mL) the reward is
        # derived from otherwise (and the supplement readout measured against
        # either way). Stored only when a real positive number; blank / null /
        # non-numeric == unset.
        self._daily_water: Dict[str, float] = {}
        self._reward_ul: Dict[str, float] = {}
        # Cohort label + retired rats (v5, ADR-0242). Retired rats stay in the
        # registry so old sessions and dlc_offline still resolve them.
        self._cohort: Dict[str, str] = {}
        self._retired: set = set()
        # The rat's cued preset by name (v6, ADR-0274); only non-blank text.
        self._task_preset: Dict[str, str] = {}
        # The rat's experimenter initials (v7, ADR-0319); only non-blank text.
        self._experimenter: Dict[str, str] = {}
        for rec in (animals or []):
            aid = str(rec.get("id", "")).strip()
            if not aid or aid in self._ids:
                continue
            self._ids.append(aid)
            dob = str(rec.get(DOB_FIELD, "") or "").strip()
            if dob:
                self._dob[aid] = dob
            htl = rec.get(HIGH_TONE_FIELD, None)
            if isinstance(htl, bool):
                self._high_tone[aid] = htl
            dw = _positive_number(rec.get(DAILY_WATER_FIELD))
            if dw is not None:
                self._daily_water[aid] = dw
            ru = _positive_number(rec.get(REWARD_UL_FIELD))
            if ru is not None:
                self._reward_ul[aid] = ru
            cohort = rec.get(COHORT_FIELD)
            if isinstance(cohort, str) and cohort.strip():
                self._cohort[aid] = cohort.strip()
            if marked_retired(rec):
                self._retired.add(aid)
            # Any non-blank cell names a preset, whatever its JSON type, so a
            # hand-typed 700 is never read as "no preset" (ADR-0274).
            preset = coerce_task_preset(rec.get(TASK_PRESET_FIELD))
            if preset not in (None, ""):
                text = str(preset).strip()
                if text:
                    self._task_preset[aid] = text
            owner = rec.get(EXPERIMENTER_FIELD)
            if isinstance(owner, str) and owner.strip():
                self._experimenter[aid] = owner.strip()
            # The canonical id always maps to itself; aliases fill in only if they
            # don't collide with an already-claimed key (first entry wins).
            self._by_key[_key(aid)] = aid
            aliases = rec.get("aliases") or []
            if isinstance(aliases, list):
                for alias in aliases:
                    k = _key(alias)
                    if k:
                        self._by_key.setdefault(k, aid)

    @property
    def available(self) -> bool:
        """Whether the registry holds at least one canonical id (i.e. loaded)."""
        return bool(self._ids)

    def ids(self) -> List[str]:
        """The canonical ids, in file order."""
        return list(self._ids)

    def normalize(self, raw: str) -> Optional[str]:
        """The canonical id for ``raw`` (matched by id or alias, loosely), or
        None when it isn't recognized / is blank."""
        k = _key(raw)
        if not k:
            return None
        return self._by_key.get(k)

    def is_known(self, raw: str) -> bool:
        return self.normalize(raw) is not None

    def date_of_birth(self, raw: str) -> Optional[str]:
        """The animal's ``YYYY-MM-DD`` date of birth (schema v2, ADR-0161), or
        None when unknown / not recorded / the id isn't recognised. Returned
        as the stored string; use :meth:`age_days` for arithmetic."""
        aid = self.normalize(raw)
        if aid is None:
            return None
        return self._dob.get(aid)

    def high_tone_is_left(self, raw: str) -> Optional[bool]:
        """The animal's cue->side mapping (schema v3, ADR-0186): True = HIGH tone
        means LEFT, False = HIGH means RIGHT, or None when unset / the id isn't
        recognised. None is the signal to fall back to the rig default in
        phase3.json - it is NOT the same as False."""
        aid = self.normalize(raw)
        if aid is None:
            return None
        return self._high_tone.get(aid)

    def daily_water_ml(self, raw: str) -> Optional[float]:
        """The animal's daily water target (mL; schema v4, ADR-0191): what the
        earned-water / supplement readout is measured against, and what the rig
        derives the reward from when no explicit ``reward_ul`` is set. None when
        unset / the id isn't recognised."""
        aid = self.normalize(raw)
        if aid is None:
            return None
        return self._daily_water.get(aid)

    def reward_ul(self, raw: str) -> Optional[float]:
        """The animal's explicit per-correct-trial reward volume (uL; schema v4,
        ADR-0191); when set it overrides the volume derived from
        ``daily_water_ml``. None when unset / the id isn't recognised."""
        aid = self.normalize(raw)
        if aid is None:
            return None
        return self._reward_ul.get(aid)

    def cohort(self, raw: str) -> str:
        """The animal's cohort label (v5), or "" when unset / unrecognised."""
        aid = self.normalize(raw)
        return self._cohort.get(aid, "") if aid is not None else ""

    def task_preset(self, raw: str) -> str:
        """The name of the animal's cued preset (v6, ADR-0274), or "" when it
        has none / the id isn't recognised. "" means the rat runs on
        phase3.json alone. A non-text cell is returned as its text (a whole
        number such as 700 -> "700"), never as "" - an odd value is then
        refused at arm as an unknown preset rather than silently ignored."""
        aid = self.normalize(raw)
        return self._task_preset.get(aid, "") if aid is not None else ""

    def experimenter(self, raw: str) -> str:
        """The initials of the rat's experimenter (v7, ADR-0319), or "" when
        unassigned / the id isn't recognised."""
        aid = self.normalize(raw)
        return self._experimenter.get(aid, "") if aid is not None else ""

    def is_retired(self, raw: str) -> bool:
        """True only for a recognised animal marked ``active: false`` (v5,
        ADR-0242). An unknown id or an older file without the field is not
        retired."""
        aid = self.normalize(raw)
        return aid is not None and aid in self._retired

    def age_days(self, raw: str, on_date) -> Optional[int]:
        """Whole days from the animal's date of birth to ``on_date`` (a
        ``datetime.date`` or ISO string), or None when either is unusable.
        Negative if ``on_date`` precedes the birth date (a data error the
        audit reports; this method just does the arithmetic)."""
        dob = _parse_iso(self.date_of_birth(raw))
        on = on_date if isinstance(on_date, _dt.date) else _parse_iso(on_date)
        if dob is None or on is None:
            return None
        return (on - dob).days

    def __len__(self) -> int:
        return len(self._ids)


def _parse_iso(value) -> Optional[_dt.date]:
    """``YYYY-MM-DD`` -> date, else None (blank / malformed)."""
    try:
        return _dt.date.fromisoformat(str(value or "").strip())
    except (TypeError, ValueError):
        return None


def _positive_number(value) -> Optional[float]:
    """A strictly positive float from a JSON/GUI cell, else None (blank, null,
    zero, negative, or non-numeric - the registry reads all of those as unset;
    :func:`validate_records` is what flags a bad hand edit before a write)."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0.0 else None


def parse_registry(text: str) -> AnimalRegistry:
    """Build a registry from ``animals.json`` text, tolerating a malformed file
    (anything unparseable yields an empty, unavailable registry). v1..v4 files
    all load; an older entry simply has no date of birth / cue mapping / water
    numbers (all unset)."""
    try:
        raw = json.loads(text)
    except ValueError:
        return AnimalRegistry()
    if not isinstance(raw, dict):
        return AnimalRegistry()
    animals = raw.get("animals")
    if not isinstance(animals, list):
        return AnimalRegistry()
    return AnimalRegistry([a for a in animals if isinstance(a, dict)])


def load_registry(path: Optional[str] = None) -> AnimalRegistry:
    """Load the canonical registry best-effort (default: the resources repo).

    Returns an empty (``available == False``) registry if the file is missing or
    malformed, so the rig runs - and Session Start still works - without the
    resources repo present (docs/decisions/0075).
    """
    p = path or animals_json_path()
    try:
        with open(p, "r", encoding="utf-8") as fh:
            return parse_registry(fh.read())
    except (OSError, ValueError):
        return AnimalRegistry()


# --------------------------------------------------------------------------- #
# Roster editing (Records Manager GUI). animals.json is the single source of
# truth for identity, so the writer validates before it touches disk and never
# drops the human-readable ``_schema`` note.
# --------------------------------------------------------------------------- #

# Kept in step with animals.json's own ``schema_version``. v1 (ADR-0075):
# {id, aliases}. v2 (ADR-0161): adds an optional ``date_of_birth``
# (``YYYY-MM-DD`` or "") per animal so age can be derived for every session and
# welfare row instead of living only in the paper protocol records. v3 (ADR-0186):
# adds an optional per-animal ``high_tone_is_left`` (the cue->side mapping), a
# TRI-STATE - true / false / null (unset = use the rig default in phase3.json), so
# a bundle self-certifies the mapping that animal ran under and a future mixed
# cohort can be expressed. v4 (ADR-0191): adds two optional per-animal water
# numbers - ``reward_ul`` (an explicit per-reward volume; when set it wins) and
# ``daily_water_ml`` (the daily target: the rig derives the reward from it under
# the session cap, ADR-0190, when ``reward_ul`` is unset, and reports earned /
# supplement against it either way); each a positive number or ``null`` (unset
# = fall back to the next source, ending at phase3.json). v5 (ADR-0242): adds
# ``cohort`` (a label, "" = unset) and ``active`` (false = retired: kept for old
# joins but left out of the daily alarms and dropdowns), and reserves
# ``implanted`` / ``tracker_profile`` for the ephys block. v6 (ADR-0274): adds
# ``task_preset``, the name of the rat's cued preset in host/phase3_presets.json
# ("" = no preset: the rat runs on phase3.json as before). v7 (ADR-0319): adds
# ``experimenter``, the initials of the person the rat belongs to ("" =
# unassigned); a rig launched with an experimenter profile starts only that
# person's rats. An older file still loads (missing field == its default); a
# write stamps the current version.
ANIMALS_SCHEMA_VERSION = 7
DOB_FIELD = "date_of_birth"
# The per-animal cue->side mapping (v3, ADR-0186): True = HIGH tone means LEFT,
# False = HIGH means RIGHT, None = unset (fall back to phase3.json's value).
HIGH_TONE_FIELD = "high_tone_is_left"
# The per-animal water budget (v4, ADR-0191). Priority at arm: reward_ul
# (explicit) -> daily_water_ml (derived volume) -> phase3.json / GUI pulse width.
DAILY_WATER_FIELD = "daily_water_ml"
REWARD_UL_FIELD = "reward_ul"
# The v5 fields (ADR-0242) and the value a missing / blank cell takes.
COHORT_FIELD = "cohort"
ACTIVE_FIELD = "active"
IMPLANTED_FIELD = "implanted"
TRACKER_PROFILE_FIELD = "tracker_profile"
V5_DEFAULTS: Dict[str, object] = {
    COHORT_FIELD: "", ACTIVE_FIELD: True,
    IMPLANTED_FIELD: False, TRACKER_PROFILE_FIELD: None}
# The v6 field (ADR-0274): the rat's cued preset by name, "" = none.
TASK_PRESET_FIELD = "task_preset"
V6_DEFAULTS: Dict[str, object] = {TASK_PRESET_FIELD: ""}
# The v7 field (ADR-0319): the initials of the rat's experimenter, "" = none.
EXPERIMENTER_FIELD = "experimenter"
V7_DEFAULTS: Dict[str, object] = {EXPERIMENTER_FIELD: ""}
# The ordered, human-facing set of optional per-animal fields (for the Roster
# editor + the writer); ``id`` and ``aliases`` are always present.
OPTIONAL_FIELDS = (DOB_FIELD, HIGH_TONE_FIELD, DAILY_WATER_FIELD,
                   REWARD_UL_FIELD) + tuple(V5_DEFAULTS) + tuple(V6_DEFAULTS) \
    + tuple(V7_DEFAULTS)
# Every per-animal key this code understands. Any OTHER key (e.g. a field a newer
# schema added) is carried through a read -> write untouched, so an older copy of
# the code saving the Roster never deletes it (see docs/decisions/0242).
KNOWN_FIELDS = ("id", "aliases") + OPTIONAL_FIELDS
# The fields the Records Manager's Roster form edits. Editing a rat there keeps
# every other field of its entry (the reserved ephys fields, unknown keys).
# ``task_preset`` joined with its Roster column (docs/decisions/0275).
ROSTER_FORM_FIELDS = ("id", "aliases", DOB_FIELD, HIGH_TONE_FIELD,
                      DAILY_WATER_FIELD, REWARD_UL_FIELD, COHORT_FIELD,
                      ACTIVE_FIELD, TASK_PRESET_FIELD, EXPERIMENTER_FIELD)


def experimenter_key(value: object) -> str:
    """How experimenter initials compare: trimmed and case-insensitive, so a
    roster ``gy`` matches the profile ``GY`` (ADR-0319)."""
    return str(value or "").strip().casefold()


def coerce_number(value: object) -> object:
    """Normalise a raw numeric cell (``daily_water_ml`` / ``reward_ul``): a
    number stays a float, ``None``/``""`` (unset) -> ``None``, and anything else
    (a bool, a non-numeric string) is passed through UNCHANGED so
    :func:`validate_records` rejects it before a write."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value  # not a number: kept for validate_records to flag
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return value  # not a number: kept for validate_records to flag


def coerce_high_tone(value: object) -> Optional[bool]:
    """Normalise a raw ``high_tone_is_left`` cell to the tri-state (ADR-0186):
    a real bool stays, ``None``/``""`` (unset) -> ``None``, and anything else is
    passed through UNCHANGED so :func:`validate_records` can reject it before a
    write (rather than silently swallowing a typo like the string ``"true"``)."""
    if isinstance(value, bool):
        return value
    if value is None or value == "":
        return None
    return value  # not a bool: kept for validate_records to flag


def coerce_task_preset(value: object) -> object:
    """Normalise a raw ``task_preset`` cell (v6, ADR-0274): ``None`` / blank ->
    ``""``, text is trimmed, a whole number (not a bool) becomes its text so a
    hand-typed ``700`` names preset "700". Anything else is passed through
    UNCHANGED so :func:`validate_records` rejects it before a write."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return coerce_v5(value, "")


def marked_retired(rec: Dict[str, object]) -> bool:
    """Whether an animal entry says ``active: false``. A hand-typed text
    ``"false"`` / ``"no"`` / ``"0"`` or a number ``0`` counts too, so a typo
    still silences the daily alarms; :func:`validate_records` rejects those
    forms at the next save (ADR-0242)."""
    value = rec.get(ACTIVE_FIELD)
    if isinstance(value, str):
        return value.strip().lower() in ("false", "no", "0")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value == 0
    return value is False


def coerce_v5(value: object, default: object) -> object:
    """Normalise a raw v5 cell: ``None`` / ``""`` -> ``default``, a string is
    trimmed, anything else is passed through UNCHANGED so
    :func:`validate_records` can reject a wrong type before a write."""
    if value is None or value == "":
        return default
    if isinstance(value, str):
        return value.strip() or default
    return value

# The v1 note verbatim, so a write can recognise and refresh it rather than
# leaving a stale description in an upgraded file (a hand-edited note is kept).
_V1_NOTE = (
    "Canonical animal identity (ADR-0075). Each entry is {id, aliases}; the "
    "id is the lab's rat number used to key session recordings to husbandry "
    "records. Aliases match loosely (case-, space- and punctuation-"
    "insensitive), so 'Rat 600' resolves to '600'. This is the single source "
    "of truth for animal identity, read by the rig at Session Start and by "
    "the records builders."
)

# The v4 stock note verbatim (the live file carries it), refreshed the same way.
_V4_NOTE = (
        "Canonical animal identity (ADR-0075, ADR-0161, ADR-0186, ADR-0191). Each "
        "entry is {id, aliases, date_of_birth, high_tone_is_left, daily_water_ml, "
        "reward_ul}; the id is the lab's rat number used to key session recordings "
        "to husbandry records. Aliases match loosely (case-, space- and "
        "punctuation-insensitive), so 'Rat 600' resolves to '600'. date_of_birth "
        "is YYYY-MM-DD or \"\" when not yet recorded (the records audit lists "
        "those). high_tone_is_left is the cue->side mapping: true = HIGH tone "
        "means LEFT, false = HIGH means RIGHT, null = unset (the rig uses "
        "phase3.json's value). reward_ul is an explicit per-correct-trial reward "
        "volume (uL) - when set it is what the rig arms. daily_water_ml is the "
        "animal's daily water target (mL): when reward_ul is null the rig derives "
        "the reward from it under the Phase 3 session cap (uL = daily_water_ml*"
        "1000*water_at_chance_fraction/(max_trials*0.5)), and either way the "
        "Stop summary reports the water earned against it plus the supplement "
        "still owed. Both null = the rig uses phase3.json's pulse_ms. This is the "
        "single source of truth for animal identity, read by the rig at Session "
        "Start and by the records builders."
)

# The v5 stock note verbatim, refreshed the same way.
_V5_NOTE = (
        "Canonical animal identity (ADR-0075, ADR-0161, ADR-0186, ADR-0191, "
        "ADR-0242). Each entry is {id, aliases, date_of_birth, high_tone_is_left, "
        "daily_water_ml, reward_ul, cohort, active, implanted, tracker_profile}; "
        "the id is the lab's rat number used to key session recordings to "
        "husbandry records. Aliases match loosely (case-, space- and "
        "punctuation-insensitive), so 'Rat 600' resolves to '600'. date_of_birth "
        "is YYYY-MM-DD or \"\" when not yet recorded (the records audit lists "
        "those). high_tone_is_left is the cue->side mapping: true = HIGH tone "
        "means LEFT, false = HIGH means RIGHT, null = unset (the rig uses "
        "phase3.json's value). reward_ul is an explicit per-correct-trial reward "
        "volume (uL) - when set it is what the rig arms. daily_water_ml is the "
        "animal's daily water target (mL): when reward_ul is null the rig derives "
        "the reward from it under the Phase 3 session cap (uL = daily_water_ml*"
        "1000*water_at_chance_fraction/(max_trials*0.5)), and either way the "
        "Stop summary reports the water earned against it plus the supplement "
        "still owed. Both null = the rig uses phase3.json's pulse_ms. cohort is a "
        "free label (\"\" = unset). active = false marks a retired rat: it stays "
        "here so old sessions still resolve, but the daily alarms and dropdowns "
        "leave it out. implanted (default false) and tracker_profile (default "
        "null) are reserved for the ephys block. This is the single source of "
        "truth for animal identity, read by the rig at Session Start and by the "
        "records builders."
)
# The v6 stock note verbatim, refreshed the same way.
_V6_NOTE = (
        "Canonical animal identity (ADR-0075, ADR-0161, ADR-0186, ADR-0191, "
        "ADR-0242, ADR-0274). Each entry is {id, aliases, date_of_birth, "
        "high_tone_is_left, daily_water_ml, reward_ul, cohort, active, implanted, "
        "tracker_profile, task_preset}; "
        "the id is the lab's rat number used to key session recordings to "
        "husbandry records. Aliases match loosely (case-, space- and "
        "punctuation-insensitive), so 'Rat 600' resolves to '600'. date_of_birth "
        "is YYYY-MM-DD or \"\" when not yet recorded (the records audit lists "
        "those). high_tone_is_left is the cue->side mapping: true = HIGH tone "
        "means LEFT, false = HIGH means RIGHT, null = unset (the rig uses "
        "phase3.json's value). reward_ul is an explicit per-correct-trial reward "
        "volume (uL) - when set it is what the rig arms. daily_water_ml is the "
        "animal's daily water target (mL): when reward_ul is null the rig derives "
        "the reward from it under the Phase 3 session cap (uL = daily_water_ml*"
        "1000*water_at_chance_fraction/(max_trials*0.5)), and either way the "
        "Stop summary reports the water earned against it plus the supplement "
        "still owed. Both null = the rig uses phase3.json's pulse_ms. cohort is a "
        "free label (\"\" = unset). active = false marks a retired rat: it stays "
        "here so old sessions still resolve, but the daily alarms and dropdowns "
        "leave it out. implanted (default false) and tracker_profile (default "
        "null) are reserved for the ephys block. task_preset names the rat's "
        "cued preset in the code repo's host/phase3_presets.json (\"\" = none: "
        "the rig uses phase3.json alone). This is the single source of "
        "truth for animal identity, read by the rig at Session Start and by the "
        "records builders."
)
_STOCK_NOTES = (_V1_NOTE, _V4_NOTE, _V5_NOTE, _V6_NOTE)

# Restored if an existing file has no ``_schema`` block (or a stock note from an
# older version), so a GUI-written file stays self-documenting.
_DEFAULT_SCHEMA = {
    "note": (
        "Canonical animal identity (ADR-0075, ADR-0161, ADR-0186, ADR-0191, "
        "ADR-0242, ADR-0274, ADR-0319). Each entry is {id, aliases, "
        "date_of_birth, high_tone_is_left, daily_water_ml, reward_ul, cohort, "
        "active, implanted, tracker_profile, task_preset, experimenter}; "
        "the id is the lab's rat number used to key session recordings to "
        "husbandry records. Aliases match loosely (case-, space- and "
        "punctuation-insensitive), so 'Rat 600' resolves to '600'. date_of_birth "
        "is YYYY-MM-DD or \"\" when not yet recorded (the records audit lists "
        "those). high_tone_is_left is the cue->side mapping: true = HIGH tone "
        "means LEFT, false = HIGH means RIGHT, null = unset (the rig uses "
        "phase3.json's value). reward_ul is an explicit per-correct-trial reward "
        "volume (uL) - when set it is what the rig arms. daily_water_ml is the "
        "animal's daily water target (mL): when reward_ul is null the rig derives "
        "the reward from it under the Phase 3 session cap (uL = daily_water_ml*"
        "1000*water_at_chance_fraction/(max_trials*0.5)), and either way the "
        "Stop summary reports the water earned against it plus the supplement "
        "still owed. Both null = the rig uses phase3.json's pulse_ms. cohort is a "
        "free label (\"\" = unset). active = false marks a retired rat: it stays "
        "here so old sessions still resolve, but the daily alarms and dropdowns "
        "leave it out. implanted (default false) and tracker_profile (default "
        "null) are reserved for the ephys block. task_preset names the rat's "
        "cued preset in the code repo's host/phase3_presets.json (\"\" = none: "
        "the rig uses phase3.json alone). experimenter holds the initials of "
        "the person the rat belongs to (\"\" = unassigned): a rig or Records "
        "Manager started from that person's shortcut works only with their "
        "rats. This is the single source of "
        "truth for animal identity, read by the rig at Session Start and by the "
        "records builders."
    )
}


def load_records(path: Optional[str] = None) -> List[Dict[str, object]]:
    """The raw ``[{id, aliases, date_of_birth, high_tone_is_left}]`` roster
    (best-effort; [] if missing/malformed).

    Unlike :func:`load_registry`, this keeps each animal's aliases so the GUI can
    show and edit them. Each entry is normalised to ``{"id": str,
    "aliases": [str, ...], "date_of_birth": str, "high_tone_is_left":
    bool|None, "daily_water_ml": float|None, "reward_ul": float|None,
    "cohort": str, "active": bool, "implanted": bool, "tracker_profile":
    str|None, "task_preset": str}`` ("" / None / the v5 or v6 default when
    not recorded), plus any
    unknown keys the file holds.
    """
    p = path or animals_json_path()
    try:
        with open(p, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return []
    if not isinstance(raw, dict) or not isinstance(raw.get("animals"), list):
        return []
    return normalize_records(raw["animals"])


def roster_problem(path: Optional[str] = None) -> str:
    """Why the roster has no rats, for the operator: ``""`` when the file reads
    and lists at least one rat, else one line naming the file. The Records
    Manager shows it instead of guessing a roster (docs/decisions/0258)."""
    p = path or animals_json_path()
    if not os.path.exists(p):
        return f"animals.json not found at {p}: no rats listed"
    try:
        recs = load_records_for_write(p)
    except RecordsFileError:
        return f"animals.json could not be read at {p}: no rats listed"
    if not recs:
        return f"animals.json at {p} lists no rats"
    return ""


def load_records_for_write(path: Optional[str] = None) -> List[Dict[str, object]]:
    """Like :func:`load_records`, but distinguish "absent" from "unreadable".

    :func:`write_records` replaces the whole roster, so it must not treat an
    unreadable-but-present ``animals.json`` as an empty roster (saving on top of
    that would wipe the identity source of truth - see :class:`RecordsFileError`
    / bug #260810_RecordsIntegrity). A genuinely empty-but-valid file
    (``{"animals": []}``) reads as ``[]`` and is fine.

    - File absent -> ``[]``.
    - File present but not valid JSON with an ``animals`` list -> raise
      :class:`RecordsFileError`.
    """
    p = path or animals_json_path()
    if not os.path.exists(p):
        return []
    try:
        with open(p, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError) as exc:
        raise RecordsFileError(
            f"{p} exists but could not be read ({exc}); refusing to overwrite "
            "the animal roster.") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("animals"), list):
        raise RecordsFileError(
            f"{p} exists but is not a valid animals.json (no 'animals' list); "
            "refusing to overwrite the animal roster.")
    return normalize_records(raw["animals"])


def normalize_records(
        records: List[Dict[str, object]]) -> List[Dict[str, object]]:
    """Trim ids, drop blank/duplicate aliases, coerce the :data:`KNOWN_FIELDS`.

    Blank ids are dropped. Alias order is preserved (first occurrence wins).
    A missing ``date_of_birth`` (v1 file) becomes ``""``; a missing/blank
    ``high_tone_is_left`` (v1/v2 file) becomes ``None`` (unset). Neither VALUE
    is checked here - :func:`validate_records` does that.

    Keys outside :data:`KNOWN_FIELDS` are kept unchanged, after the known ones
    and in their original order (docs/decisions/0242).
    """
    out: List[Dict[str, object]] = []
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        aid = str(rec.get("id", "")).strip()
        if not aid:
            continue
        aliases: List[str] = []
        seen = set()
        raw_aliases = rec.get("aliases") or []
        if isinstance(raw_aliases, list):
            for alias in raw_aliases:
                a = str(alias).strip()
                if a and a not in seen:
                    seen.add(a)
                    aliases.append(a)
        entry: Dict[str, object] = {
            "id": aid, "aliases": aliases,
            DOB_FIELD: str(rec.get(DOB_FIELD, "") or "").strip(),
            HIGH_TONE_FIELD: coerce_high_tone(rec.get(HIGH_TONE_FIELD)),
            DAILY_WATER_FIELD: coerce_number(rec.get(DAILY_WATER_FIELD)),
            REWARD_UL_FIELD: coerce_number(rec.get(REWARD_UL_FIELD))}
        for key, default in V5_DEFAULTS.items():
            entry[key] = coerce_v5(rec.get(key), default)
        for key in V6_DEFAULTS:
            entry[key] = coerce_task_preset(rec.get(key))
        for key, default in V7_DEFAULTS.items():
            entry[key] = coerce_v5(rec.get(key), default)
        for key, value in rec.items():
            if key not in KNOWN_FIELDS:
                entry[key] = value
        out.append(entry)
    return out


def active_ids(records: List[Dict[str, object]],
               show_retired: bool = False) -> List[str]:
    """The ids for the daily views: every rat not marked ``active: false``,
    or every rat when ``show_retired`` (v5, ADR-0242). File order is kept."""
    return [str(r.get("id", "")) for r in records or []
            if str(r.get("id", "")).strip()
            and (show_retired or not marked_retired(r))]


def experimenter_ids(records: List[Dict[str, object]],
                     experimenter: str) -> Optional[List[str]]:
    """The ids of the rats assigned to ``experimenter`` (v7, ADR-0319), in file
    order; None when ``experimenter`` is blank, meaning no filter (a Records
    Manager started without a profile shows every rat)."""
    want = experimenter_key(experimenter)
    if not want:
        return None
    return [str(r.get("id", "")) for r in records or []
            if str(r.get("id", "")).strip()
            and experimenter_key(r.get(EXPERIMENTER_FIELD)) == want]


def carry_hidden_fields(existing: Dict[str, object],
                        edited: Dict[str, object]) -> Dict[str, object]:
    """``edited`` with every field of ``existing`` outside
    :data:`ROSTER_FORM_FIELDS` copied over.

    The Roster editor rebuilds an animal from its form boxes; this keeps the
    fields it does not show (the reserved ephys fields, keys a newer schema
    added) when one animal is edited (docs/decisions/0242)."""
    merged = dict(edited)
    for key, value in (existing or {}).items():
        if key not in ROSTER_FORM_FIELDS:
            merged[key] = value
    return merged


def apply_roster_edit(roster: List[Dict[str, object]], edited: Dict[str, object],
                      old_id: Optional[str] = None) -> List[Dict[str, object]]:
    """The roster with ``edited`` (one animal rebuilt from the Roster form)
    applied, sorted by id. Does not validate - :func:`validate_records` does.

    The entry it replaces is the one with ``old_id`` (the rat selected in the
    form) when that rat exists, else the one with ``edited``'s id. Its hidden
    fields are kept (:func:`carry_hidden_fields`). When the id changed, the old
    id is added to the aliases, so sessions recorded under it still resolve to
    this rat (docs/decisions/0242)."""
    new_id = str(edited.get("id", "")).strip()
    old_id = (old_id or "").strip()
    target = old_id if any(r.get("id") == old_id for r in roster or []) else new_id
    old = next((r for r in roster or [] if r.get("id") == target), None)
    merged = carry_hidden_fields(old, edited) if old is not None else dict(edited)
    if old is not None and target != new_id:
        aliases = list(merged.get("aliases") or [])
        if _key(target) not in {_key(a) for a in aliases}:
            aliases.append(target)
        merged["aliases"] = aliases
    out = [r for r in roster or [] if r.get("id") != target]
    out.append(merged)
    out.sort(key=lambda r: str(r.get("id", "")))
    return out


def validate_records(records: List[Dict[str, object]],
                     today: Optional[_dt.date] = None) -> List[str]:
    """Human-readable problems with a roster; [] means it's safe to write.

    Catches blank ids, duplicate/loosely-colliding ids (e.g. "600" and "Rat 600"
    as two separate animals), an alias that would resolve to a *different*
    animal than its owner (which would make normalization ambiguous), and a
    non-blank ``date_of_birth`` that isn't a real ``YYYY-MM-DD`` date or lies
    in the future (``today`` defaults to the current date), and a
    ``high_tone_is_left`` that isn't true / false / blank (schema v3, ADR-0186;
    blank == unset, the legitimate default). A BLANK date of birth is allowed -
    "not yet recorded" is legitimate and the records audit lists it - so a roster
    can be saved before every birth date is looked up.
    """
    errors: List[str] = []
    id_keys: Dict[str, str] = {}
    today_d = today or _dt.date.today()
    for i, rec in enumerate(records or []):
        aid = str(rec.get("id", "")).strip() if isinstance(rec, dict) else ""
        if not aid:
            errors.append(f"Animal #{i + 1}: blank id")
            continue
        dob_raw = str(rec.get(DOB_FIELD, "") or "").strip()
        if dob_raw:
            dob = _parse_iso(dob_raw)
            if dob is None:
                errors.append(
                    f"'{aid}': date of birth '{dob_raw}' must be YYYY-MM-DD")
            elif dob > today_d:
                errors.append(
                    f"'{aid}': date of birth {dob_raw} is in the future")
        # Cue->side mapping is tri-state: only true / false / blank(unset). A
        # coerced non-bool (e.g. the string "true") survives normalize so it is
        # flagged HERE rather than silently dropped (ADR-0186).
        htl = rec.get(HIGH_TONE_FIELD, None)
        if htl is not None and not isinstance(htl, bool):
            errors.append(
                f"'{aid}': high_tone_is_left must be true, false, or blank")
        # Water budget numbers (v4, ADR-0191): a positive number or blank. A
        # coerced non-number (a typo string, a bool) survives normalize so it is
        # flagged HERE; zero / negative make no sense as a target or a volume.
        for fld, unit in ((DAILY_WATER_FIELD, "mL"), (REWARD_UL_FIELD, "uL")):
            val = rec.get(fld, None)
            if val is None:
                continue
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                errors.append(f"'{aid}': {fld} must be a number ({unit}) or blank")
            elif not val > 0:
                errors.append(f"'{aid}': {fld} must be > 0 {unit} (or blank)")
        # v5 fields (ADR-0242); a wrong type survives normalize to be flagged here.
        if not isinstance(rec.get(COHORT_FIELD, ""), str):
            errors.append(f"'{aid}': cohort must be text or blank")
        for fld in (ACTIVE_FIELD, IMPLANTED_FIELD):
            if not isinstance(rec.get(fld, False), bool):    # missing = default
                errors.append(f"'{aid}': {fld} must be true or false")
        tp = rec.get(TRACKER_PROFILE_FIELD)
        if tp is not None and not isinstance(tp, str):
            errors.append(f"'{aid}': tracker_profile must be text or blank")
        if not isinstance(rec.get(TASK_PRESET_FIELD, ""), str):
            errors.append(f"'{aid}': task_preset must be text or blank")
        if not isinstance(rec.get(EXPERIMENTER_FIELD, ""), str):
            errors.append(f"'{aid}': experimenter must be initials or blank")
        k = _key(aid)
        if k in id_keys:
            other = id_keys[k]
            if other == aid:
                errors.append(f"Duplicate id '{aid}'")
            else:
                errors.append(
                    f"Ambiguous ids '{aid}' and '{other}' collapse to the "
                    "same key")
        id_keys[k] = aid

    # Alias collisions across the whole roster (an alias may only ever point at
    # its own animal). Seed the claim map with every canonical id first.
    claim: Dict[str, str] = {}
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        aid = str(rec.get("id", "")).strip()
        if aid:
            claim.setdefault(_key(aid), aid)
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        aid = str(rec.get("id", "")).strip()
        if not aid:
            continue
        for alias in rec.get("aliases") or []:
            k = _key(alias)
            if not k:
                continue
            owner = claim.get(k)
            if owner is None:
                claim[k] = aid
            elif owner != aid:
                errors.append(
                    f"Alias '{alias}' for '{aid}' collides with '{owner}'")
    return errors


def _read_meta(path: str) -> Dict[str, object]:
    """The ``_schema`` note to carry into a write: an existing hand-edited note
    is preserved; an older stock note (or no note) becomes the current default so
    an upgraded file describes its own layout. ``schema_version`` is the
    current :data:`ANIMALS_SCHEMA_VERSION` - a write produces a current-layout
    file, never a v1 file with v2 fields in it - unless the file already
    carries a HIGHER version: that is kept, because the newer fields survive
    the write (docs/decisions/0242) and the label must not claim otherwise."""
    schema = _DEFAULT_SCHEMA
    version = ANIMALS_SCHEMA_VERSION
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            existing = raw.get("_schema")
            if (isinstance(existing, dict)
                    and existing.get("note") not in _STOCK_NOTES):
                schema = existing
            old = raw.get("schema_version")
            if (isinstance(old, int) and not isinstance(old, bool)
                    and old > version):
                version = old
    except (OSError, ValueError):
        pass
    return {"_schema": schema, "schema_version": version}


def write_records(records: List[Dict[str, object]],
                  path: Optional[str] = None,
                  expect_mtime=NO_MTIME_CHECK) -> List[Dict[str, object]]:
    """Validate + write the roster to animals.json atomically; return it cleaned.

    Raises ``ValueError`` (without touching disk) if :func:`validate_records`
    finds a problem, so a bad edit can't corrupt the identity source of truth.
    Preserves a hand-edited ``_schema`` note of an existing file (refreshing the
    stock one) and stamps the current ``schema_version``, never lowering a newer
    one (see :func:`_read_meta`). Per-animal keys this code does not know are
    written back unchanged (:func:`normalize_records`; docs/decisions/0242).
    Writes to a temp file then ``os.replace``.

    ``expect_mtime``: the file's :func:`tmaze.core.records.file_mtime` when the
    caller read it; a changed file raises :class:`RecordsFileError` before
    anything is written (ADR-0155). The default skips the check.
    """
    cleaned = normalize_records(records)
    errors = validate_records(cleaned)
    if errors:
        raise ValueError("Invalid animal roster:\n  " + "\n  ".join(errors))

    p = path or animals_json_path()
    check_unchanged(p, expect_mtime)
    meta = _read_meta(p)
    doc = {
        "_schema": meta["_schema"],
        "schema_version": meta["schema_version"],
        "animals": cleaned,
    }
    parent = os.path.dirname(os.path.abspath(p))
    os.makedirs(parent, exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        json.dump(doc, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, p)
    return cleaned
