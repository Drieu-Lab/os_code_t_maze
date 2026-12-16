"""
valve_liquids_view.py - the Task tab's reward-valve liquids (ADR-0306).

- :class:`LiquidDeclarations`: the one grid the Session panel freezes at Start
  and both task tabs prepare from. Tk-free so the controllers can share it.
- :class:`LiquidsReadout`: the Task tab's one line (the selected task's reward
  valve only) and its "Liquids..." button.
- :class:`LiquidsDialog`: the 3 x 3 grid (left/right/center x R1-R3).

The grid model, its file and the readout text live in
``tmaze.core.reward.valve_liquids``.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, List, Optional

from tmaze import paths
from tmaze.core.reward import reward_volume, valve_liquids
from tmaze.core.reward.reward_calibration import (
    KNOWN_LIQUIDS, VALVES, liquid_label, measured_valves)
from tmaze.core.reward.valve_liquids import PORTS, ValveLiquids

try:
    from tmaze.ui.tooltips import tip
except Exception:  # pragma: no cover
    def tip(*_a, **_k):  # type: ignore
        return None

EMPTY_LABEL = "(empty)"
READOUT_POLL_MS = 1000
_OK_COLOR = "#1a6b1a"
_BAD_COLOR = "#b00020"


class LiquidDeclarations:
    """The declared grid, its listeners and the Start-to-Stop lock."""

    def __init__(self, grid: ValveLiquids):
        self._grid = grid
        self._locked = False
        self._listeners: List[Callable[[], None]] = []

    def get(self) -> ValveLiquids:
        return self._grid

    @property
    def locked(self) -> bool:
        return self._locked

    def lock(self, locked: bool) -> None:
        self._locked = bool(locked)

    def set(self, grid: ValveLiquids) -> None:
        if self._locked:
            raise RuntimeError("Stop the session before changing the liquids")
        if grid == self._grid:
            return
        self._grid = grid
        for listener in list(self._listeners):
            listener()

    def add_listener(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)


def read_measured(path=None) -> Optional[set]:
    """Measured ``(port, valve, liquid)`` from the calibration file now, or
    ``None`` when it cannot be read (then nothing counts as calibrated)."""
    try:
        with open(path or reward_volume.calibration_path(), "rb") as fh:
            return measured_valves(fh.read())
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def save_to_prefs(grid: ValveLiquids) -> bool:
    """Remember the grid on this PC; ``reward_type`` keeps center R2 for the
    Session metadata default."""
    return paths.write_prefs(**{valve_liquids.PREFS_KEY: grid.to_json(),
                                "reward_type": grid.center_label()})


class LiquidsDialog:
    """Edit the grid. Save applies it to the declarations and this PC."""

    def __init__(self, parent: tk.Misc, declarations: LiquidDeclarations,
                 measured: Callable[[], Optional[set]] = read_measured):
        self._decl = declarations
        self._measured = measured
        self.win = tk.Toplevel(parent)
        self.win.title("Reward valve liquids")
        self.win.transient(parent.winfo_toplevel())
        grid = declarations.get()
        ttk.Label(self.win, justify="left", wraplength=460, text=(
            "Declare the liquid in every reward valve, or leave it empty. The "
            "task rewards from R2 of its port; R1 and R3 are for hand-given "
            "liquid. The selected task needs a new preview after a change.")
        ).grid(row=0, column=0, columnspan=4, sticky="w", padx=8, pady=(8, 6))
        for col, valve in enumerate(VALVES, start=1):
            ttk.Label(self.win, text=valve + (" (task)" if valve == "R2" else "")).grid(
                row=1, column=col, padx=6)
        choices = [EMPTY_LABEL] + [liquid_label(t) for t in KNOWN_LIQUIDS]
        self.vars = {}
        self._status = {}
        for row, port in enumerate(PORTS, start=2):
            ttk.Label(self.win, text=port).grid(row=row * 2 - 2, column=0, sticky="w", padx=8)
            for col, valve in enumerate(VALVES, start=1):
                token = grid.get(port, valve)
                var = tk.StringVar(value=liquid_label(token) if token else EMPTY_LABEL)
                box = ttk.Combobox(self.win, textvariable=var, values=choices,
                                   state="readonly", width=12)
                box.grid(row=row * 2 - 2, column=col, padx=4, pady=(4, 0))
                status = ttk.Label(self.win, font=("TkDefaultFont", 8))
                status.grid(row=row * 2 - 1, column=col, padx=4)
                self.vars[(port, valve)] = var
                self._status[(port, valve)] = status
                var.trace_add("write", lambda *_: self._refresh_status())
        buttons = ttk.Frame(self.win)
        buttons.grid(row=2 * len(PORTS) + 2, column=0, columnspan=4, sticky="e",
                     padx=8, pady=8)
        ttk.Button(buttons, text="Save", command=self.save).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancel", command=self.win.destroy).pack(side="left")
        self._refresh_status()

    def grid(self) -> ValveLiquids:
        by_label = {liquid_label(t): t for t in KNOWN_LIQUIDS}
        return ValveLiquids({cell: by_label.get(var.get())
                             for cell, var in self.vars.items()})

    def _refresh_status(self) -> None:
        measured = self._measured()
        grid = self.grid()
        for (port, valve), label in self._status.items():
            token = grid.get(port, valve)
            if not token:
                text = ""
            elif measured is None:
                text = "calibration unreadable"
            else:
                text = ("calibrated" if valve_liquids.is_measured(measured, port, valve, token)
                        else "uncalibrated")
            label.configure(text=text, foreground=_OK_COLOR if text == "calibrated" else _BAD_COLOR)

    def save(self) -> bool:
        grid = self.grid()
        try:
            self._decl.set(grid)
        except RuntimeError as exc:
            messagebox.showinfo("Liquids", str(exc), parent=self.win)
            return False
        if not save_to_prefs(grid):
            messagebox.showwarning(
                "Liquids", "Applied to this session, but rig_prefs.json could not "
                "be written: the next launch will not remember it.", parent=self.win)
        self.win.destroy()
        return True


class LiquidsReadout:
    """One line for the selected task's reward valve, plus the dialog button.

    ``reward_valves()`` returns ``None`` for a Free Recording, a problem text
    while the procedure cannot be prepared, or ``(port names, liquid token)``.
    """

    def __init__(self, parent: tk.Misc, declarations: LiquidDeclarations,
                 reward_valves: Callable[[], object],
                 measured: Callable[[], Optional[set]] = read_measured):
        self._decl = declarations
        self._reward_valves = reward_valves
        self._measured = measured
        self._after = None
        self.dialog: Optional[LiquidsDialog] = None
        self.frame = ttk.Frame(parent)
        self.button = ttk.Button(self.frame, text="Liquids...", width=10,
                                 command=self.open_dialog)
        self.button.pack(side="left")
        tip(self.button, "task.liquids")
        self.text = tk.StringVar(value="")
        self.label = ttk.Label(self.frame, textvariable=self.text, anchor="w")
        self.label.pack(side="left", padx=(8, 0), fill="x", expand=True)
        tip(self.label, "task.liquids_readout")
        declarations.add_listener(self.refresh)
        self._poll()

    def open_dialog(self) -> None:
        if self._decl.locked:
            messagebox.showinfo("Liquids", "Stop the session before changing the liquids.")
            return
        if self.dialog is not None:
            try:
                if self.dialog.win.winfo_exists():
                    self.dialog.win.lift()
                    return
            except tk.TclError:
                pass
        self.dialog = LiquidsDialog(self.frame, self._decl, self._measured)

    def refresh(self) -> None:
        try:
            state = self._reward_valves()
        except Exception as exc:
            state = str(exc)
        measured = self._measured()
        grid = self._decl.get()
        if isinstance(state, str):
            text, ok = f"Task reward: not ready - {state or 'check the procedure preview'}", False
        elif measured is None:
            text, ok = "Task reward: reward_calibration.csv cannot be read", False
        elif state is None:
            text, ok = valve_liquids.readout(grid, None, measured)
        else:
            ports, liquid = state
            text, ok = valve_liquids.readout(grid, ports, measured, liquid)
        try:
            self.text.set(text)
            self.label.configure(foreground="" if ok else _BAD_COLOR)
            self.button.configure(state="disabled" if self._decl.locked else "normal")
        except tk.TclError:
            pass

    def _poll(self) -> None:
        self.refresh()
        try:
            self._after = self.frame.after(READOUT_POLL_MS, self._poll)
        except tk.TclError:
            self._after = None

    def close(self) -> None:
        if self._after is not None:
            try:
                self.frame.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
