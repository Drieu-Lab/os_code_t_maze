"""
trial_control_bar.py - operator trial-control buttons for the Rig view.

A small Tk widget: a vertical column of buttons the operator uses to steer a live
host-owned Phase 3 run (docs/decisions/0046) without leaving the Rig view - Skip,
Repeat, Back, +Trials, and Pause/Resume (no Restart: Stop, then Start). It fills the empty right-hand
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
from typing import Callable, Dict, Optional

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
    ("repeat", "Repeat trial", "phase3.repeat"),
    ("back", "Back", "phase3.back"),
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
                 text: str = "Trial controls"):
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

        self._frame = ttk.LabelFrame(parent, text=text)
        tip(self._frame, "phase3.controls")
        self._buttons: Dict[str, ttk.Button] = {}
        for row, (key, label, tkey) in enumerate(_BUTTONS):
            b = ttk.Button(self._frame, text=label, width=12,
                           command=self._make_handler(key))
            b.grid(row=row, column=0, sticky="ew", padx=6,
                   pady=(6 if row == 0 else 3, 3))
            tip(b, tkey)
            self._buttons[key] = b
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
        Pause label. Skip/Repeat/Back/Extend/Pause need a live (armed) session;
        Back additionally needs a trial to go back to.
        Repeat/Back are additionally DISABLED while an intervention or probe block
        is running, so a re-scored trial can't change the block's length
        (docs/decisions/0187).
        """
        try:
            state = self._state_getter() if self._state_getter else None
        except Exception:
            state = None
        has_state = state is not None
        armed = bool(has_state and state.armed)
        current = state.current_index if has_state else 0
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
        probe_active = bool(has_state
                            and getattr(state, "probe_state", "NORMAL") == "ACTIVE")
        # Hand Repeat/Back are DISABLED while a closed-loop scheduler block is
        # actually running - an intervention block (side-bias / de-alternation) or a
        # probe block. Re-running a SCORED trial would feed the scheduler a second
        # outcome for that index, and inside a block that also perturbs the
        # 3-correct exit counter, changing the block's LENGTH (the sensitive case).
        # We only guard the ACTIVE-block window: in NORMAL the edit is still allowed
        # and any bias-window drift is surfaced by the ADR-0119 note in
        # _supersede_trial. See docs/decisions/0187 (and FW-0044 for a fuller
        # rollback, deferred). Steer an active block with the block overrides / Skip.
        editing_locked = in_block or probe_active
        enabled = {
            "skip": armed,
            "repeat": armed and not editing_locked,
            "back": armed and current > 0 and not editing_locked,
            "extend": armed,
            "pause": armed or self._rules_pausable(),
            "debias": armed and debias_on,
            "alt": armed and alt_on,
            "probe": (armed and probe_enabled and self._probe_override_allowed is not None
                      and self._probe_override_allowed()),
        }
        for key, b in self._buttons.items():
            b.configure(state=("normal" if enabled.get(key) else "disabled"))
        if self._paused_getter is not None:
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
