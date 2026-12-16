"""
valve_liquids.py - which liquid is loaded in each reward valve (ADR-0306).

Each port (left, right, center) has three liquid valves, R1-R3. The operator
declares the liquid in every valve, or none; empty is a declaration too. The
task always rewards from R2 of the port its procedure names (the firmware's
``REWARD_SOLENOID_INDEX``), so preparation reads the R2 column as the
port -> liquid map it has always used (``loaded``); older records that only
have that map mean R2.

The grid is saved on this PC (``rig_prefs.json``), checked at Start against
the preview, locked from Start to Stop and written into every bundle as
``config/valve_liquids.json``.

Pure standard library, headless-testable like the rest of ``core``.
"""

from __future__ import annotations

import json
from typing import Dict, Iterable, Mapping, Optional, Sequence, Tuple

from tmaze.core.reward.reward_calibration import (
    KNOWN_LIQUIDS, TASK_VALVE, VALVES, declared_liquid, liquid_label)
from tmaze.core.rig_config import SOLENOID_PORTS

SCHEMA_VERSION = 1
FILENAME = "valve_liquids.json"
STREAM_KEY = "valve_liquids"
PREFS_KEY = "valve_liquids"
# Display order: left, right, center (the firmware port order).
PORTS: Tuple[str, ...] = SOLENOID_PORTS

Cell = Tuple[str, str]


class ValveLiquids:
    """An immutable ``(port, valve) -> liquid token or None`` grid."""

    __slots__ = ("_cells",)

    def __init__(self, cells: Optional[Mapping[Cell, Optional[str]]] = None):
        grid = {(port, valve): None for port in PORTS for valve in VALVES}
        for (port, valve), liquid in (cells or {}).items():
            if (port, valve) not in grid:
                raise ValueError(f"unknown valve {port} {valve}")
            grid[(port, valve)] = None if liquid is None else declared_liquid(liquid)
        self._cells = grid

    def __eq__(self, other) -> bool:
        return isinstance(other, ValveLiquids) and self._cells == other._cells

    def __hash__(self) -> int:
        return hash(tuple(sorted(self._cells.items(), key=lambda kv: kv[0])))

    def __repr__(self) -> str:
        filled = {k: v for k, v in self._cells.items() if v}
        return f"ValveLiquids({filled!r})"

    def get(self, port: str, valve: str) -> Optional[str]:
        return self._cells[(port, valve)]

    def cells(self) -> Dict[Cell, Optional[str]]:
        return dict(self._cells)

    def with_cell(self, port: str, valve: str, liquid: Optional[str]) -> "ValveLiquids":
        cells = self.cells()
        cells[(port, valve)] = liquid
        return ValveLiquids(cells)

    def loaded_ports(self) -> Dict[int, str]:
        """The prepared plan's ``loaded``: firmware port index -> R2 liquid
        label, declared ports only."""
        return {i: liquid_label(self._cells[(port, TASK_VALVE)])
                for i, port in enumerate(PORTS) if self._cells[(port, TASK_VALVE)]}

    def center_label(self) -> str:
        """Center R2's label, or ``""`` when it is empty (session metadata)."""
        token = self._cells[("center", TASK_VALVE)]
        return liquid_label(token) if token else ""

    def to_json(self) -> dict:
        return {"schema_version": SCHEMA_VERSION,
                "valves": {port: {valve: self._cells[(port, valve)] for valve in VALVES}
                           for port in PORTS}}

    @classmethod
    def from_json(cls, data) -> "ValveLiquids":
        """Strict: every port and valve, each a known liquid token or null."""
        if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("unknown valve_liquids schema")
        valves = data.get("valves")
        if not isinstance(valves, dict) or set(valves) != set(PORTS):
            raise ValueError("valve_liquids must list left, right and center")
        cells = {}
        for port in PORTS:
            row = valves[port]
            if not isinstance(row, dict) or set(row) != set(VALVES):
                raise ValueError(f"valve_liquids {port} must list R1, R2 and R3")
            for valve in VALVES:
                value = row[valve]
                if value is not None and value not in KNOWN_LIQUIDS:
                    raise ValueError(f"unknown liquid {value!r} at {port} {valve}")
                cells[(port, valve)] = value
        return cls(cells)

    @classmethod
    def from_loaded(cls, loaded: Mapping) -> "ValveLiquids":
        """A record's port -> liquid map (port index or name), read as R2.
        A blank entry (older Rules records) is an empty valve."""
        cells = {}
        for port, liquid in loaded.items():
            name = PORTS[int(port)] if str(port).isdigit() else str(port)
            cells[(name, TASK_VALVE)] = liquid if liquid != "" else None
        return cls(cells)


def default_grid(center: str = "") -> ValveLiquids:
    """Center R2 holds the remembered Reward choice; every other valve is
    empty. An unrecognised remembered value leaves center R2 empty too."""
    try:
        return ValveLiquids({("center", TASK_VALVE): declared_liquid(center)})
    except ValueError:
        return ValveLiquids()


def from_prefs(prefs: Mapping, fallback_center: str = "") -> ValveLiquids:
    """The grid saved on this PC, else :func:`default_grid`."""
    try:
        return ValveLiquids.from_json(prefs.get(PREFS_KEY))
    except ValueError:
        return default_grid(fallback_center)


def render(grid: ValveLiquids, *, session_id: str, task_valves: Iterable[str]) -> str:
    """``config/valve_liquids.json``: the grid locked at Start and the valves
    the task rewards from (``center R2``; none for a Free Recording)."""
    body = dict(grid.to_json(), session_id=session_id,
                task_valves=[{"port": p, "valve": TASK_VALVE} for p in task_valves])
    return json.dumps(body, indent=2) + "\n"


def parse(text: str) -> Tuple[ValveLiquids, list]:
    """Read a bundle's ``valve_liquids.json``: the grid and its task ports."""
    data = json.loads(text)
    grid = ValveLiquids.from_json({k: data.get(k) for k in ("schema_version", "valves")})
    ports = []
    for item in data.get("task_valves", []):
        if (not isinstance(item, dict) or item.get("port") not in PORTS
                or item.get("valve") != TASK_VALVE):
            raise ValueError("invalid task_valves entry")
        ports.append(item["port"])
    return grid, ports


def is_measured(measured: set, port: str, valve: str, liquid: Optional[str]) -> bool:
    return bool(liquid) and (port, valve, liquid) in measured


def readout(grid: ValveLiquids, ports: Optional[Sequence[str]], measured: set,
            liquid: Optional[str] = None) -> Tuple[str, bool]:
    """The Task tab's one line and whether it is fine to Start.

    ``ports`` = the selected task's reward ports (always R2); ``None`` = a Free
    Recording (manual rewards only). ``liquid`` = the procedure's liquid token
    when a preview exists, so a mismatch shows before Start.
    """
    if ports is None:
        token = grid.get("center", TASK_VALVE)
        state = (f"{liquid_label(token)} · "
                 f"{'calibrated' if is_measured(measured, 'center', TASK_VALVE, token) else 'uncalibrated'}"
                 if token else "empty")
        return f"Manual only · center {TASK_VALVE} {state}{_others(grid, ())}", True
    if not ports:
        return "Task reward: no reward valve in this procedure", True
    parts, ok = [], True
    for port in ports:
        token = grid.get(port, TASK_VALVE)
        if not token:
            parts.append(f"{port} {TASK_VALVE} · not declared")
            ok = False
        elif liquid and token != liquid:
            parts.append(f"{port} {TASK_VALVE} · {liquid_label(token)} · "
                         f"procedure needs {liquid_label(liquid)}")
            ok = False
        elif not is_measured(measured, port, TASK_VALVE, token):
            parts.append(f"{port} {TASK_VALVE} · {liquid_label(token)} · uncalibrated")
            ok = False
        else:
            parts.append(f"{port} {TASK_VALVE} · {liquid_label(token)} · calibrated")
    used = tuple((p, TASK_VALVE) for p in ports)
    return "Task reward: " + "; ".join(parts) + _others(grid, used), ok


def _others(grid: ValveLiquids, used: Iterable[Cell]) -> str:
    skip = set(used) | ({("center", TASK_VALVE)} if not used else set())
    n = sum(1 for cell, token in grid.cells().items() if token and cell not in skip)
    return f" (+{n} other loaded valve{'s' if n != 1 else ''})" if n else ""
