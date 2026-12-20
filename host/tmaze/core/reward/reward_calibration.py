"""
reward_calibration.py - measured reward-volume calibration: liquids, math, file IO.

The rig dispenses reward by opening a valve for a set time; the volume delivered
depends on the pulse width AND on the liquid (viscosity), so it must be measured
rather than assumed. This pure core owns the *data* side of that calibration:

- the canonical set of reward liquids (:data:`KNOWN_LIQUIDS` + :func:`normalize_liquid`),
  shared by the measurement tool and the GUI so a free-typed name keys consistently;
- the per-pulse volume math (:func:`ul_per_pulse`, :func:`ml_to_ul`);
- a :class:`CalibrationPoint` row and read/write of the on-disk CSV table
  (``host/reward_calibration.csv``), keyed by ``(port, valve, liquid,
  pulse_ms)``. A row without a valve is the task valve R2 (ADR-0306).

The lookup/interpolation that turns this table into a volume for an arbitrary
pulse width lives next door in :mod:`reward_volume`; see docs/decisions/0091
(supersedes 0019) for why volume is measured directly (with a graduated syringe),
per liquid, and stored in a data file instead of a single in-code constant.

Pure standard library (no Tk/serial/OpenCV), so it is headless-testable like the
rest of ``core``.
"""

from __future__ import annotations

import csv
import datetime as _dt
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from tmaze.paths import host_dir
from tmaze.core.rig_config import SOLENOID_PORTS

# Bump when the reward_calibration.csv layout changes so an offline reader can
# branch (mirrors the records CSVs' leading "# schema_version=N" convention).
# v2 (ADR-0306): adds the ``valve`` column; a v1 row (no valve) is R2.
SCHEMA_VERSION = 2

# The three liquid valves of each port (SOLENOID_TABLE columns 0-2; drain and
# rinse are columns 3-4). The task always rewards from R2
# (REWARD_SOLENOID_INDEX in rig_config.h); only R2 curves size rewards.
VALVES: Tuple[str, ...] = ("R1", "R2", "R3")
TASK_VALVE = "R2"
# Both the task and Setup flush use this zero-based wire column (ADR-0339).
TASK_SOL = VALVES.index(TASK_VALVE)

# The reward liquid assumed when a caller doesn't name one - the current reward
# liquid on the rig (see docs/decisions/0091). Lives here (the low-level data
# core) rather than in reward_volume.py so both can share it without a circular
# import; reward_volume re-exports it for its existing callers.
DEFAULT_REWARD_LIQUID = "sucrose_10pct"

# Canonical reward-liquid tokens -> human display label. This is the single
# source shared by the calibration tool's --liquid arg and the Session-panel
# "Reward" combobox, so the token that keys a curve and the label a human sees
# never drift. 10% sucrose is the current reward liquid (see DEFAULT_REWARD_LIQUID
# in reward_volume.py); water is kept for comparison / other tasks.
KNOWN_LIQUIDS: Dict[str, str] = {
    "sucrose_10pct": "10% sucrose",
    "water": "water",
}

# Extra spellings a human might type/paste, mapped to a canonical token. The
# normalizer also strips/lowercases and collapses punctuation, so this only needs
# the genuinely ambiguous forms.
_LIQUID_ALIASES: Dict[str, str] = {
    "10% sucrose": "sucrose_10pct",
    "10%sucrose": "sucrose_10pct",
    "10 sucrose": "sucrose_10pct",
    "10pct sucrose": "sucrose_10pct",
    "10percent sucrose": "sucrose_10pct",
    "sucrose 10%": "sucrose_10pct",
    "sucrose": "sucrose_10pct",
    "suc": "sucrose_10pct",
    "h2o": "water",
    "di water": "water",
    "tap water": "water",
}

# CSV column order (the header written after the schema-version comment line).
FIELDNAMES: Tuple[str, ...] = (
    "port", "valve", "liquid", "pulse_ms", "volume_ul",
    "n_pulses", "measured_ul", "date", "operator", "notes",
)


def normalize_liquid(name: Optional[str]) -> str:
    """Canonical liquid token for a free-typed/spelled name.

    Lowercases, trims, collapses inner whitespace, and consults the alias table,
    so "10% Sucrose", "10% sucros" (a common typo), and "sucrose" all map to
    ``"sucrose_10pct"``. An unknown non-empty name is returned in a normalized
    (lowercased, underscore-joined) form so it still keys consistently even
    though no curve is measured for it yet; an empty name falls back to the
    default reward liquid.
    """
    if not name:
        return DEFAULT_REWARD_LIQUID
    key = " ".join(str(name).strip().lower().split())
    if not key:
        return DEFAULT_REWARD_LIQUID
    if key in KNOWN_LIQUIDS:
        return key
    if key in _LIQUID_ALIASES:
        return _LIQUID_ALIASES[key]
    # A "10% sucros"-style typo: catch a leading "10" + a "sucros" stem.
    compact = key.replace("%", " ")
    if "sucros" in compact and "10" in compact:
        return "sucrose_10pct"
    if compact in ("water", "waters"):
        return "water"
    # Unknown liquid: keep it, but as a stable token ('%' -> 'pct', spaces -> _).
    token = "_".join(key.replace("%", "pct").split())
    return token or DEFAULT_REWARD_LIQUID


def declared_liquid(name: str) -> str:
    """Experimental inputs must identify the liquid, including concentration.
    Keep the permissive aliases above for historical estimates (ADR-0289)."""
    if isinstance(name, str):
        text = " ".join(name.lower().split())
        for token, label in KNOWN_LIQUIDS.items():
            if text in (token, label.lower()):
                return token
    raise ValueError(f"Declare the exact reward liquid, got {name!r}")


def normalize_valve(name: Optional[str]) -> str:
    """``R1``/``R2``/``R3`` for a calibration row. A blank or absent valve is
    R2, the only valve measured before the column existed (ADR-0306)."""
    key = "" if name is None else str(name).strip().upper()
    if not key:
        return TASK_VALVE
    if key not in VALVES:
        raise ValueError(f"invalid valve {name!r}")
    return key


def _measured_rows(data: bytes):
    """``(port, valve, liquid, ms, ul)`` per measured row, strictly checked.
    Do not let the tolerant reader invent a port, valve, liquid or point."""
    rows = (line for line in data.decode("utf-8").splitlines()
            if not line.lstrip().startswith("#"))
    table = csv.DictReader(rows)
    seen = set()
    for row in table:
        try:
            port = row["port"].strip().lower()
            if port not in SOLENOID_PORTS:
                raise ValueError("invalid port")
            valve = normalize_valve(row.get("valve"))
            liquid = declared_liquid(row["liquid"])
            count = int(row["n_pulses"])
            if count == 0:
                continue
            ms, ul = int(row["pulse_ms"]), float(row["volume_ul"])
            key = (port, valve, liquid, ms)
            if count < 0 or ms <= 0 or not math.isfinite(ul) or ul <= 0 or key in seen:
                raise ValueError("invalid or duplicate measurement")
            seen.add(key)
        except (AttributeError, KeyError, ValueError, TypeError) as exc:
            raise ValueError(f"reward_calibration.csv row {table.line_num}: {exc}") from exc
        yield port, valve, liquid, ms, ul


def measured_curves(data: bytes, valve: str = TASK_VALVE
                    ) -> Dict[Tuple[str, str], Dict[int, float]]:
    """Read the actual measurements of one valve for preparation, never cached
    or seed values. Every row is checked, whichever valve it names."""
    curves: Dict[Tuple[str, str], Dict[int, float]] = {}
    for port, row_valve, liquid, ms, ul in _measured_rows(data):
        if row_valve == valve:
            curves.setdefault((port, liquid), {})[ms] = ul
    return curves


def measured_valves(data: bytes) -> set:
    """``{(port, valve, liquid)}`` with at least one measured point."""
    return {row[:3] for row in _measured_rows(data)}


def liquid_label(token: str) -> str:
    """Human display label for a canonical liquid token (falls back to the token)."""
    return KNOWN_LIQUIDS.get(token, token)


def ml_to_ul(ml: float) -> float:
    """Convert millilitres to microlitres."""
    return float(ml) * 1000.0


def ul_per_pulse(measured_ul: float, n_pulses: int) -> float:
    """Dispensed volume per single pulse (uL) from a measured total.

    The bench measures the total volume aspirated after firing ``n_pulses``
    identical pulses (many pulses so a readable syringe volume accumulates); this
    divides it back to a per-pulse figure. Raises ``ValueError`` for a
    non-positive pulse count.
    """
    n = int(n_pulses)
    if n <= 0:
        raise ValueError("n_pulses must be positive")
    return float(measured_ul) / n


def today_str() -> str:
    """Today's date as ISO ``YYYY-MM-DD`` (for a point's provenance)."""
    return _dt.date.today().isoformat()


@dataclass(frozen=True)
class CalibrationPoint:
    """One measured (port, valve, liquid, pulse_ms) -> volume row, with provenance.

    ``volume_ul`` is the per-pulse dispensed volume (what the lookup uses);
    ``n_pulses`` / ``measured_ul`` record how it was obtained so a reader can
    recompute or sanity-check it, and ``date`` / ``operator`` / ``notes`` say
    when/who/anything odd.
    """
    port: str
    liquid: str
    pulse_ms: int
    volume_ul: float
    n_pulses: int = 0
    measured_ul: float = 0.0
    date: str = ""
    operator: str = ""
    notes: str = ""
    valve: str = TASK_VALVE

    def key(self) -> Tuple[str, str, str, int]:
        """Upsert key: one row per (port, valve, liquid, pulse_ms)."""
        return (self.port, self.valve, self.liquid, self.pulse_ms)


def default_calibration_path() -> Path:
    """Canonical location of the calibration table: ``host/reward_calibration.csv``
    (beside the package, like ``rules.json`` / ``rig_scale.json``)."""
    return host_dir() / "reward_calibration.csv"


def read_points(path) -> List[CalibrationPoint]:
    """Read all calibration rows from ``path``.

    Tolerant like the other core readers: a missing file yields an empty list,
    and comment lines (``# ...``, including the schema-version line) and blank or
    unparseable rows are skipped rather than raising
    (:func:`count_skipped_rows` reports how many).
    """
    return _parse_points(path)[0]


def count_skipped_rows(path) -> int:
    """How many data rows of ``path`` :func:`read_points` could not use (0 for
    a missing file). Phase 3 warns at arm when this is not 0, because a skipped
    row silently changes the curve (docs/decisions/0248)."""
    return _parse_points(path)[1]


def read_points_counted(path) -> Tuple[List[CalibrationPoint], int]:
    """:func:`read_points` and :func:`count_skipped_rows` from ONE read of
    ``path``, so the count describes the rows the curve was built from
    (docs/decisions/0266)."""
    return _parse_points(path)


def _parse_points(path) -> Tuple[List[CalibrationPoint], int]:
    p = Path(path)
    if not p.exists():
        return [], 0
    with p.open("r", encoding="utf-8", newline="") as fh:
        return points_from_lines(fh)


def points_from_lines(lines: Iterable[str]) -> Tuple[List[CalibrationPoint], int]:
    """The same reporting reader for disk and already prepared bytes (ADR-0293)."""
    points: List[CalibrationPoint] = []
    skipped = 0
    rows = [ln for ln in lines if not ln.lstrip().startswith("#")]
    reader = csv.DictReader(rows)
    for row in reader:
        try:
            port = normalize_port(row.get("port", ""))
            valve = normalize_valve(row.get("valve"))
            liquid = normalize_liquid(row.get("liquid", ""))
            pulse_ms = int(float(row["pulse_ms"]))
            volume_ul = float(row["volume_ul"])
        except (KeyError, TypeError, ValueError):
            skipped += 1
            continue
        points.append(CalibrationPoint(
            port=port, valve=valve, liquid=liquid, pulse_ms=pulse_ms, volume_ul=volume_ul,
            n_pulses=_int_or(row.get("n_pulses"), 0),
            measured_ul=_float_or(row.get("measured_ul"), 0.0),
            date=(row.get("date") or "").strip(),
            operator=(row.get("operator") or "").strip(),
            notes=(row.get("notes") or "").strip(),
        ))
    return points, skipped


def write_points(path, points: Iterable[CalibrationPoint]) -> None:
    """Write ``points`` to ``path`` as the schema-versioned CSV, sorted by
    (port, valve, liquid, pulse_ms) for a stable, diffable file."""
    p = Path(path)
    ordered = sorted(points, key=lambda pt: (pt.port, pt.valve, pt.liquid, pt.pulse_ms))
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as fh:
        fh.write(f"# schema_version={SCHEMA_VERSION}\n")
        writer = csv.DictWriter(fh, fieldnames=list(FIELDNAMES))
        writer.writeheader()
        for pt in ordered:
            writer.writerow({
                "port": pt.port, "valve": pt.valve, "liquid": pt.liquid,
                "pulse_ms": pt.pulse_ms,
                "volume_ul": _trim(pt.volume_ul), "n_pulses": pt.n_pulses,
                "measured_ul": _trim(pt.measured_ul), "date": pt.date,
                "operator": pt.operator, "notes": pt.notes,
            })


def upsert_points(points: Iterable[CalibrationPoint],
                  new: Iterable[CalibrationPoint]) -> List[CalibrationPoint]:
    """Merge ``new`` into ``points``, replacing any row with the same
    (port, valve, liquid, pulse_ms) key (last write wins) and appending the rest."""
    by_key: Dict[Tuple[str, str, str, int], CalibrationPoint] = {
        pt.key(): pt for pt in points}
    for pt in new:
        by_key[pt.key()] = pt
    return list(by_key.values())


def to_lookup(
        points: Iterable[CalibrationPoint]
) -> Dict[Tuple[str, str], Dict[int, float]]:
    """Group R2 rows into ``{(port, liquid): {pulse_ms: volume_ul}}`` for the
    lookup. Another valve's row never sizes an R2 reward (ADR-0306)."""
    out: Dict[Tuple[str, str], Dict[int, float]] = {}
    for pt in points:
        if pt.valve != TASK_VALVE:
            continue
        out.setdefault((pt.port, pt.liquid), {})[pt.pulse_ms] = pt.volume_ul
    return out


def load_calibration(path=None) -> Dict[Tuple[str, str], Dict[int, float]]:
    """Read the calibration table and return the ``(port, liquid) -> curve`` map.

    Defaults to :func:`default_calibration_path`. Missing file -> ``{}`` so the
    caller can fall back to its in-code default.
    """
    return to_lookup(read_points(path or default_calibration_path()))


def normalize_port(name: Optional[str]) -> str:
    """Canonical port label ('center'/'left'/'right') for a free-typed name.

    Accepts the labels themselves, common synonyms ('start'/'central' -> center),
    or a numeric index in the firmware port order (0=left, 1=right, 2=center).
    Unknown names are lowercased/trimmed and returned as-is.
    """
    if name is None:
        return "center"
    key = str(name).strip().lower()
    if not key:
        return "center"
    _INDEX = {"0": "left", "1": "right", "2": "center"}
    if key in _INDEX:
        return _INDEX[key]
    if key in ("center", "centre", "central", "start"):
        return "center"
    if key in ("left", "l"):
        return "left"
    if key in ("right", "r"):
        return "right"
    return key


def _int_or(val, default: int) -> int:
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _float_or(val, default: float) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _trim(x: float) -> str:
    """Format a float without a trailing ``.0`` so the CSV stays tidy."""
    f = float(x)
    return str(int(f)) if f == int(f) else repr(f)
