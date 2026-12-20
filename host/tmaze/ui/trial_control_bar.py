"""
trial_control_bar.py - operator trial-control buttons for the Rig view.

A small Tk widget: a vertical column of buttons the operator uses to steer a live
host-owned Phase 3 run (docs/decisions/0046) without leaving the Rig view - Skip,
+Trials, and Pause/Resume (no Restart: Stop, then Start). It fills the empty right-hand
area beside the trial ribbon and the live-stats panel (docs/decisions/0058).

It owns no task state: each button calls a callback wired to the live Phase 3
controller (``Phase3ControlView``), which routes the action through its actuation
thread (the sole task-state mutator). The bar only REFLECTS state - it self-polls
the published ``Phase3StateSnapshot`` (like the ribbon's pull mode, docs/decisions/
0057) to enable/disable each button and to switch the Pause button to Resume.

Module contract (so the Rig view registers it like any other module):
    widget() -> the Tk widget to place
    apply(info) -> None   no-op (it reads the snapshot, not serial lines)
    close() -> None       cancel the self-poll
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Dict, Optional, Tuple

from tmaze.core.phase3.phase3_log import Phase3StateSnapshot

try:
    from tmaze.ui.tooltips import tip
except Exception:  # pragma: no cover
    def tip(*_a, **_k):  # type: ignore
        return None

# Self-poll cadence for enable/disable + the Pause/Resume label; matches the
# ribbon / behavior panels so the whole right column refreshes in step.
POLL_INTERVAL_MS = 150

# Button spec: (key, label, tooltip_key). ``key`` indexes the callbacks dict and
# selects the enable rule in _refresh().
_BUTTONS = (
    ("skip", "Skip trial", "phase3.skip"),
    ("extend", "+Trials", "phase3.extend"),
    ("pause", "Pause", "phase3.pause"),
    # Manual override of the closed-loop debias scheduler (debias_blocks /
    # intervention_blocks generators): toggles a side-bias corrective block on/off.
    # Label + enable are set in _refresh from the published scheduler state (like
    # Pause/Resume). See debias.py.
    ("debias", "Start debias block", "phase3.debias_toggle"),
    # Manual override of the de-alternation block (intervention_blocks generator
    # only): toggles a corrective block that forces the last choice. See
    # alternation.py / intervention_stack.py.
    ("alt", "Start alt block", "phase3.alt_toggle"),
    # Unrewarded probe block (probe_blocks.py). There is NO manual start: a probe
    # fires automatically on the correct-choice window trigger (docs/decisions/0134).
    # This is a persistent On/Off toggle: it DISABLES/re-enables the trigger
    # mid-session (docs/decisions/0137; disabling also aborts a running block), so it
    # is live during recording if probes were built (under ANY generator - probes
    # are orthogonal to the closed-loop stack). Label + enable set in _refresh from
    # the published probe state.
    ("probe", "Disable probes", "phase3.probe_toggle"),
)


class TrialControlBar:
    """Tk widget: the vertical column of Phase 3 operator buttons."""

    def __init__(self, parent: tk.Misc, *,
                 callbacks: Dict[str, Callable[[], None]],
                 state_getter: Callable[[], Optional[Phase3StateSnapshot]],
                 paused_getter: Optional[Callable[[], bool]] = None,
                 pause_available: Optional[Callable[[], bool]] = None,
                 probe_override_allowed: Optional[Callable[[], bool]] = None,
                 poll_ms: int = POLL_INTERVAL_MS,
                 text: str = "Trial controls",
                 horizontal: bool = False,
                 keys: Optional[Tuple[str, ...]] = None):
        self._callbacks = callbacks
        self._state_getter = state_getter
        self._paused_getter = paused_getter
        # A Rules Shaping recording can be paused too (docs/decisions/0301);
        # it has no Phase 3 state, so its own getter enables the button.
        self._pause_available = pause_available
        self._probe_override_allowed = probe_override_allowed
        self._poll_ms = poll_ms
        self._closed = False
        self._job: Optional[str] = None

        # The camera-led Rig view lays the same buttons out in a row in its
        # action bar, Pause last beside Stop (docs/decisions/0330).
        if horizontal:
            self._frame = ttk.Frame(parent)
        else:
            self._frame = ttk.LabelFrame(parent, text=text)
        tip(self._frame, "phase3.controls")
        self._buttons: Dict[str, ttk.Button] = {}
        order = sorted(_BUTTONS, key=lambda b: b[0] == "pause") if horizontal \
            else _BUTTONS
        # A subset, e.g. Pause alone on the Metrics tab (docs/decisions/0338),
        # with the same enable rules as the full bar.
        if keys is not None:
            order = [b for b in order if b[0] in keys]
        for row, (key, label, tkey) in enumerate(order):
            b = ttk.Button(self._frame, text=label, width=12,
                           command=self._make_handler(key))
            if horizontal:
                b.configure(width=len("Start debias block") if key in (
                    "debias", "alt") else len("Disable probes") if key == "probe"
                    else 10)
                b.grid(row=0, column=row, padx=2)
            else:
                b.grid(row=row, column=0, sticky="ew", padx=6,
                       pady=(6 if row == 0 else 3, 3))
            tip(b, tkey)
            self._buttons[key] = b
        if not horizontal:
            self._frame.columnconfigure(0, weight=1)

        self._schedule_poll()

    # ------------------------------------------------------- module contract
    def widget(self) -> tk.Widget:
        return self._frame

    def apply(self, _info) -> None:
        return None

    def close(self) -> None:
        self._closed = True
        if self._job is not None:
            try:
                self._frame.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    # ------------------------------------------------------------ internals
    def _make_handler(self, key: str) -> Callable[[], None]:
        def handler() -> None:
            cb = self._callbacks.get(key)
            if cb is not None:
                try:
                    cb()
                except Exception:
                    pass
        return handler

    def _schedule_poll(self) -> None:
        if self._closed:
            return
        try:
            self._refresh()
        except tk.TclError:
            return
        try:
            self._job = self._frame.after(self._poll_ms, self._schedule_poll)
        except tk.TclError:
            self._job = None

    def _rules_pausable(self) -> bool:
        if self._pause_available is None:
            return False
        try:
            return bool(self._pause_available())
        except Exception:
            return False

    def _refresh(self) -> None:
        """Enable/disable each button from the published snapshot and switch the
        Pause label. Skip/Extend/Pause need a live (armed) session. There is
        no Repeat or Back (docs/decisions/0304, 0305).
        """
        try:
            state = self._state_getter() if self._state_getter else None
        except Exception:
            state = None
        has_state = state is not None
        armed = bool(has_state and state.armed)
        # The debias toggle is live under any closed-loop generator; the alt toggle
        # only under intervention_blocks (the snapshot carries the generator, the
        # current scheduler state, and which kind owns the active block).
        generator = getattr(state, "generator", "balanced") if has_state else "balanced"
        debias_on = bool(has_state and generator != "balanced")
        alt_on = bool(has_state and generator == "intervention_blocks")
        in_block = bool(has_state
                        and getattr(state, "debias_state", "NORMAL") == "INTERVENTION")
        active_kind = getattr(state, "active_kind", "") if has_state else ""
        # The toggle changes a live run, never the pre-Start plan (ADR-0295).
        probe_enabled = bool(has_state and getattr(state, "probe_enabled", False))
        probe_armed = bool(getattr(state, "probe_armed", True)) if has_state else True
        enabled = {
            "skip": armed,
            "extend": armed,
            "pause": armed or self._rules_pausable(),
            "debias": armed and debias_on,
            "alt": armed and alt_on,
            "probe": (armed and probe_enabled and self._probe_override_allowed is not None
                      and self._probe_override_allowed()),
        }
        for key, b in self._buttons.items():
            b.configure(state=("normal" if enabled.get(key) else "disabled"))
        if self._paused_getter is not None and "pause" in self._buttons:
            try:
                paused = bool(self._paused_getter())
            except Exception:
                paused = False
            self._buttons["pause"].configure(
                text="Resume" if paused else "Pause")
        # Toggle each intervention button's label to match the running block's kind,
        # so only the button whose kind is active reads "End ... block".
        if "debias" in self._buttons:
            db_active = in_block and active_kind in ("side_bias", "")
            self._buttons["debias"].configure(
                text="End debias block" if db_active else "Start debias block")
        if "alt" in self._buttons:
            alt_active = in_block and active_kind == "alternation"
            self._buttons["alt"].configure(
                text="End alt block" if alt_active else "Start alt block")
        # The probe button is a persistent On/Off toggle: "Disable probes" while
        # armed, "Enable probes" once the operator has turned it off (docs/decisions/
        # 0137).
        if "probe" in self._buttons:
            self._buttons["probe"].configure(
                text="Disable probes" if probe_armed else "Enable probes")
