"""
task_view.py - the "Task" tab for experiment_control.py.

A thin container that groups the host-owned task controllers - Phase 3
(`phase3_controller.py`, the host-owned cued task) and Rules
(`rules_view.py`, the position-based reward-shaping engine) - under one
top-level tab with an exclusive controller selector, and owns the SINGLE
host-side Animal ID field (see docs/decisions/0053 phase 4, docs/future-work.md
FW-0005).

Why this exists:
  - Before, the Rules and Phase 3 controllers were two separate top-level tabs,
    and the animal id was entered in two unrelated places (the Phase 3 tab and
    the Session panel) with two copies of the same slug helper, which could even
    disagree. This tab collapses them: its Animal ID field is the one host-side
    id source, read by Phase 3 (its data-file name + log header) and by the
    Session panel (the session_id + manifest), and auto-filled from the firmware
    `ANIMAL` handshake.
  - Only the selected controller is shown. Session Start can enable
    only that controller, after recording is confirmed (ADR-0299).
  - The selector is also the SESSION MODE (docs/decisions/0245): "Phase 3
    Cued" or "Rules Shaping" is what Session Start records. It cannot be
    changed while a session is recording, so a bundle is one kind of session
    from Start to Stop. A third entry, "Free Recording", is a recording with
    no task: both workers stay closed (docs/decisions/0284).
  - Under the Animal ID, a one-line readout of the selected task's reward
    valve and its declared liquid, with the "Liquids..." button for the
    whole valve grid (docs/decisions/0306).

This module holds no task logic; it composes the two child controllers (built
by dependency injection - the class objects are passed in by experiment_control,
keeping a single guarded-import site there) and forwards the module contract:

    widget() -> a Tk widget to place in its tab
    apply(line: str) -> None   auto-fill the animal id + fan out to both children
    close() -> None            close both children

It also exposes:
    animal_id() -> str         the current shared animal-id text (callers slug it)
    session_mode() -> str      "phase3", "rules" or "free": the selected entry
                               as the session label Start writes (ADR-0245,
                               ADR-0284)
    .phase3                    the Phase 3 controller instance (or None), so the
                               Session panel + behavior readout can reach it as
                               before (docs/decisions/0048, 0050).
    .rules                     the Rules controller instance (or None), for the
                               Session panel's Rules Shaping sessions (ADR-0245).
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, List, Optional, Tuple

from tmaze.core import runtime_errors
from tmaze.core.session.session_meta import MODE_FREE, MODE_PHASE3, MODE_RULES
from tmaze.core.session.session_start import session_mode_label
from tmaze.core.session.task_interface import shutdown_pending
from tmaze.ui.valve_liquids_view import LiquidsReadout

try:
    from tmaze.ui.tooltips import tip
except Exception:  # pragma: no cover
    def tip(*_a, **_k):  # type: ignore
        return None

FREE_RECORDING_TEXT = (
    "Free Recording: no cue and no automatic reward.\n\n"
    "Start records the camera, the rig's messages and the settings files, "
    "with no rules and no Phase 3. The only water is what you give with the "
    "Solenoid test button (Rig view); each press is counted in the bundle.\n\n"
    "Start needs the rig in Free Roam. Pick Phase 3 Cued or Rules Shaping "
    "for a task session.")


class FreeRecordingPanel:
    """The Task tab's panel for a Free Recording (docs/decisions/0284): a
    plain explanation, no controls. It runs nothing, so it has nothing to
    disarm."""

    def __init__(self, parent: tk.Misc):
        self.frame = ttk.Frame(parent)
        ttk.Label(self.frame, text=FREE_RECORDING_TEXT, padding=24,
                  justify="left", wraplength=520).pack(
            side=tk.TOP, anchor="nw", fill=tk.X)

    def widget(self) -> tk.Widget:
        return self.frame

    def apply(self, info) -> None:
        return None

    def close(self) -> None:
        return None


class TaskControlView:
    """Tk module: the Task tab - a shared Animal ID field + an exclusive
    controller selector over the Phase 3 and Rules controllers."""

    def __init__(self, parent: tk.Misc, *, tracker=None, camera=None,
                 pipeline=None, send=None, dispatcher=None, phase3_cls=None,
                 rules_cls=None,
                 session_active: Optional[Callable[[], bool]] = None):
        self.frame = ttk.Frame(parent)
        self._closed = False
        # Whether a session is recording (the Session panel's is_active). While
        # it is, the selector is locked (docs/decisions/0245). None -> never.
        self._session_active = session_active
        # (label, module) in selector order; the shared Animal ID var must exist
        # before the children are built so Phase 3 can read it via animal_id().
        self._panels: List[Tuple[str, object]] = []
        # The session mode each selector label stands for (docs/decisions/0245).
        self._mode_by_label: dict = {}
        self._current_label = ""

        header = ttk.Frame(self.frame)
        header.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(6, 2))

        ttk.Label(header, text="Animal ID:").pack(side=tk.LEFT)
        self._animal_var = tk.StringVar(value="")
        animal = ttk.Entry(header, width=12, textvariable=self._animal_var)
        animal.pack(side=tk.LEFT, padx=(4, 12))
        tip(animal, "task.animal")
        # The reward-valve liquids row, filled by bind_liquids (ADR-0306).
        self._liquids_row = ttk.Frame(self.frame)
        self._liquids_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(0, 2))
        self.liquids: Optional[LiquidsReadout] = None

        self._body = ttk.Frame(self.frame)
        # The selector is built after the children so it can list only the ones
        # whose deps were available; pack the body first so it sits below it.
        self._body.pack(side=tk.BOTTOM, fill=tk.BOTH, expand=True,
                        padx=2, pady=2)

        # Build the children into the body (dependency-injected classes). Phase 3
        # gets the shared animal-id getter; Rules needs the tracker.
        self.phase3 = None
        self.rules = None
        if phase3_cls is not None:
            self.phase3 = phase3_cls(
                self._body, camera=camera, pipeline=pipeline, send=send,
                dispatcher=dispatcher, animal_id=self.animal_id)
            self._add_panel(MODE_PHASE3, self.phase3)
            if hasattr(self.phase3, "selection_changed"):
                # A -> B -> A must discard A's edits even between polls (ADR-0291).
                self._animal_var.trace_add("write", lambda *_: self.phase3.selection_changed())
        if rules_cls is not None:
            self.rules = rules_cls(
                self._body, tracker=tracker, camera=camera, pipeline=pipeline,
                send=send, dispatcher=dispatcher, animal_id=self.animal_id)
            self._add_panel(MODE_RULES, self.rules)
            if hasattr(self.rules, "animal_changed"):
                self._animal_var.trace_add("write", self.rules.animal_changed)
        # A Free Recording needs no controller, so it is always offered; picking
        # it disarms both tabs above (docs/decisions/0284).
        self.free = FreeRecordingPanel(self._body)
        self._add_panel(MODE_FREE, self.free)

        # Controller selector (only when there is a real choice to make).
        if len(self._panels) > 1:
            ttk.Label(header, text="Controller:").pack(side=tk.LEFT)
            self._selector_var = tk.StringVar()
            selector = ttk.Combobox(
                header, width=14, state="readonly",
                values=[label for label, _ in self._panels],
                textvariable=self._selector_var)
            selector.pack(side=tk.LEFT, padx=4)
            selector.bind("<<ComboboxSelected>>", self._on_select)
            tip(selector, "task.controller")

        # Default to the first controller (Phase 3 when present; Free Recording
        # alone when no task controller loaded).
        first = self._panels[0][0]
        if len(self._panels) > 1:
            self._selector_var.set(first)
        self._show(first)

    # ------------------------------------------------------------ module API
    def widget(self) -> tk.Widget:
        return self.frame

    def apply(self, info) -> None:
        """Auto-fill the shared Animal ID from the firmware ANIMAL handshake when
        the field is empty (the field wins once the user types), then fan the
        pre-parsed line (docs/decisions/0056) out to both controllers so each
        keeps its own firmware-mode / lick state regardless of which is shown."""
        if info.animal:
            try:
                if not self._animal_var.get().strip():
                    self._animal_var.set(info.animal)
            except tk.TclError:
                pass
        for _, module in self._panels:
            try:
                module.apply(info)
            except Exception:
                pass

    def is_stopping(self) -> bool:
        """Both children share one sender, even without the Session panel."""
        return shutdown_pending(self.phase3, self.rules)

    def prepare_shutdown(self) -> bool:
        """Session already withdrew permission before closing either worker."""
        ready = False
        try:
            if self.phase3 is not None and not self.phase3.prepare_shutdown():
                return False
            ready = self.rules is None or self.rules.prepare_shutdown()
            return ready
        finally:
            if not ready and self.phase3 is not None:
                # A failed Quit blocks the shared sender. Leave only the
                # closing panel visible and disarm any other controller.
                label = session_mode_label(MODE_PHASE3)
                self._selector_var.set(label)
                self._show(label, recovery=True)

    def bind_liquids(self, declarations) -> None:
        """Show the selected task's reward valve and the Liquids... button
        (ADR-0306). The Session panel owns the declarations."""
        if self.liquids is None:
            self.liquids = LiquidsReadout(self._liquids_row, declarations, self.reward_valves)
            self.liquids.frame.pack(side=tk.LEFT, fill=tk.X, expand=True)

    def reward_valves(self):
        """``None`` for a Free Recording, else the selected task's answer."""
        module = dict(self._panels).get(self._current_label)
        if module is None or self.session_mode() == MODE_FREE:
            return None
        return module.reward_valves()

    def close(self) -> None:
        self._closed = True
        if self.liquids is not None:
            self.liquids.close()
        for _, module in self._panels:
            closer = getattr(module, "close", None)
            if callable(closer):
                try:
                    closer()
                except Exception:
                    pass

    # ------------------------------------------------------ shared animal id
    def animal_id(self) -> str:
        """Current shared Animal ID text (unslugged; callers apply
        protocol.sanitize_animal_id). Empty string if the tab is unavailable."""
        try:
            return self._animal_var.get()
        except tk.TclError:
            return ""

    # --------------------------------------------------------- selector
    def _add_panel(self, mode: str, module) -> None:
        """Register a controller under the label of the session mode it runs."""
        label = session_mode_label(mode)
        self._panels.append((label, module))
        self._mode_by_label[label] = mode

    def session_mode(self) -> str:
        """The selected controller as a session label: ``"phase3"``,
        ``"rules"`` (docs/decisions/0245) or ``"free"`` (docs/decisions/0284).
        Phase 3 when nothing is selectable."""
        return self._mode_by_label.get(self._current_label, MODE_PHASE3)

    def _session_is_active(self) -> bool:
        if self._session_active is None:
            return False
        try:
            return bool(self._session_active())
        except Exception:
            return False

    def _on_select(self, _evt=None) -> None:
        label = self._selector_var.get()
        if label == self._current_label:
            return
        if self._session_is_active():
            # The mode is fixed from Start to Stop: switching would disarm the
            # controller the session is recording (docs/decisions/0245).
            self._selector_var.set(self._current_label)
            messagebox.showinfo(
                "Controller",
                "Stop the session first.\n\nThe controller can't be changed "
                "while a session is recording: the session is saved as one "
                "kind (Phase 3 Cued, Rules Shaping or Free Recording) from "
                "Start to Stop.")
            return
        if self.is_stopping():
            self._selector_var.set(self._current_label)
            messagebox.showinfo("Quit paused", "Confirm silence and retry Quit before training.")
            return
        self._show(label)

    def _show(self, label: str, *, recovery=False) -> None:
        """Switch previews. Only Session Start can activate a task (ADR-0299)."""
        if label == self._current_label:
            return
        # Hiding a panel is not enough: an earlier frame can still be
        # deciding a reward. A failed Quit already owns both workers and
        # only changes which panel is visible for recovery (ADR-0287).
        if self._current_label and not recovery and self.session_mode() != MODE_FREE:
            outgoing = dict(self._panels)[self._current_label]
            try:
                ready = outgoing.release_for_switch()
            except Exception as exc:
                runtime_errors.report("controller_switch", exc)
                ready = False
            if not ready:
                self._selector_var.set(self._current_label)
                messagebox.showerror(
                    "Controller switch stopped",
                    "The previous controller has not finished. Keep the rat off "
                    "the maze, confirm silence and use Quit rig before training.")
                return
        self._current_label = label
        for name, module in self._panels:
            widget = module.widget()
            if name == label:
                widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=True,
                            padx=2, pady=2)
            else:
                widget.pack_forget()
        if self.liquids is not None:
            self.liquids.refresh()
