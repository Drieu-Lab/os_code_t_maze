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
    Session panel (the session_id + manifest). Only an unprofiled launch
    accepts the firmware `ANIMAL` handshake as a default (ADR-0343).
  - Only the selected controller is shown. Session Start can enable
    only that controller, after recording is confirmed (ADR-0299).
  - The Procedure list also sets the SESSION MODE (docs/decisions/0245): a
    shaping phase records Rules Shaping, a cued procedure Phase 3 Cued. It
    cannot be changed while a session is recording, so a bundle is one kind
    of session from Start to Stop. "Free recording" is a recording with no
    task: both workers stay closed (docs/decisions/0284). Nothing is chosen
    at first, and the choice clears on a change of animal and after Stop
    (docs/decisions/0332).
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

import os
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, List, Optional, Tuple

from tmaze import paths
from tmaze.core import runtime_errors
from tmaze.core.records import RecordsFileError, animals
from tmaze.core.session.session_meta import MODE_FREE, MODE_PHASE3, MODE_RULES
from tmaze.core.session.session_start import NO_ANIMAL, session_mode_label
from tmaze.core.session.task_interface import shutdown_pending
from tmaze.ui.camera_task_view import CameraTask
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


CHOOSE_TEXT = (
    "Choose the procedure for this session above.\n\n"
    "Nothing is chosen for you: not the roster's assignment and not the last "
    "session's procedure. The choice clears when the animal changes and when "
    "a session stops, even before another run with the same animal. Start "
    "session (Rig view) stays disabled until you choose.")
NO_PROCEDURE = "No procedure is chosen for this session."
STANDARD_CUED = "Cued: Standard (phase3.json)"
FREE_CHOICE = "Free recording"


class ChoosePanel(FreeRecordingPanel):
    """What the Task tab shows before a procedure is chosen (ADR-0332)."""

    def __init__(self, parent: tk.Misc):
        self.frame = ttk.Frame(parent)
        ttk.Label(self.frame, text=CHOOSE_TEXT, padding=24,
                  justify="left", wraplength=520).pack(
            side=tk.TOP, anchor="nw", fill=tk.X)


class TaskControlView:
    """Tk module: the Task tab - a shared Animal ID field + one procedure
    list over the Phase 3 and Rules controllers and Free Recording, chosen
    afresh for every session (docs/decisions/0332)."""

    def __init__(self, parent: tk.Misc, *, tracker=None, camera=None,
                 pipeline=None, send=None, dispatcher=None, phase3_cls=None,
                 rules_cls=None,
                 session_active: Optional[Callable[[], bool]] = None,
                 roster_path: Optional[str] = None,
                 open_rig: Optional[Callable[[], None]] = None):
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
        # None until the first panel is shown; "" is the choose prompt.
        self._current_label: Optional[str] = None

        self._animal_var = tk.StringVar(value="")
        self._profile = paths.active_experimenter_profile_name()
        self.overview = CameraTask(self, open_rig) if open_rig else None
        if self.overview:
            header = self.overview.prepare
            self._liquids_row = self.overview.liquids
            self._body = self.overview.details
        else:
            header = ttk.Frame(self.frame)
            header.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(6, 2))
            ttk.Label(header, text="Animal ID:").pack(side=tk.LEFT)
            self._liquids_row = ttk.Frame(self.frame)
            self._liquids_row.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(0, 2))
            self._body = ttk.Frame(self.frame)
            self._body.pack(side=tk.BOTTOM, fill=tk.BOTH, expand=True,
                            padx=2, pady=2)
        if self._profile:
            self._animal_box = ttk.Combobox(
                header, width=12, state="readonly", textvariable=self._animal_var,
                postcommand=self._fill_animals)
        else:
            self._animal_box = ttk.Entry(header, width=12, textvariable=self._animal_var)
        if not self.overview:
            self._animal_box.pack(side=tk.LEFT, padx=(4, 12))
        tip(self._animal_box, "task.animal")
        # The reward-valve liquids row, filled by bind_liquids (ADR-0306).
        self.liquids: Optional[LiquidsReadout] = None

        # Build the children into the body (dependency-injected classes). Phase 3
        # gets the shared animal-id getter; Rules needs the tracker.
        self.phase3 = None
        self.rules = None
        if phase3_cls is not None:
            self.phase3 = phase3_cls(
                self._body, camera=camera, pipeline=pipeline, send=send,
                dispatcher=dispatcher, animal_id=self.animal_id,
                **({"camera_task": self.overview} if self.overview else {}))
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

        # One procedure list, nothing chosen at first (docs/decisions/0332).
        # Each child gives up its own selector and file default to it.
        for child in (self.phase3, self.rules):
            adopt = getattr(child, "adopt_procedure_choice", None)
            if adopt is not None:
                adopt()
        self._choice: Optional[Tuple[str, str]] = None
        # The rat the choice was made for: an alias moved to another rat is a
        # change of animal too.
        self._choice_animal = ""
        self._roster_path = roster_path
        self._roster_stamp = self._registry = None
        self._choices: dict = {}
        self._choose_panel = ChoosePanel(self._body)
        if not self.overview:
            ttk.Label(header, text="Procedure:").pack(side=tk.LEFT)
        self._selector_var = tk.StringVar(value=self._label_for(None))
        self._selector = ttk.Combobox(
            header, width=44, state="readonly", textvariable=self._selector_var,
            postcommand=self._fill_choices)
        if not self.overview:
            self._selector.pack(side=tk.LEFT, padx=4)
        self._selector.bind("<<ComboboxSelected>>", self._on_select)
        tip(self._selector, "task.controller")
        if self._profile:
            self._roster_status = ttk.Label(header, foreground="#9C0006", wraplength=320)
            if not self.overview:
                self._roster_status.pack(side=tk.LEFT, padx=6)
        if self.overview:
            self.overview.bind_controls()
        if self._profile:
            self._fill_animals()
        self._fill_choices()
        self._animal_var.trace_add("write", self._animal_changed)
        self._show_panel(None)

    # ------------------------------------------------------------ module API
    def widget(self) -> tk.Widget:
        return self.frame

    def apply(self, info) -> None:
        """Auto-fill the shared Animal ID from the firmware ANIMAL handshake when
        the field is empty (the field wins once the user types), then fan the
        pre-parsed line (docs/decisions/0056) out to both controllers so each
        keeps its own firmware-mode / lick state regardless of which is shown."""
        if info.animal and not self._profile:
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
                self._show(session_mode_label(MODE_PHASE3), recovery=True)

    def bind_liquids(self, declarations) -> None:
        """Show the selected task's reward valve and the Liquids... button
        (ADR-0306). The Session panel owns the declarations."""
        if self.liquids is None:
            self.liquids = LiquidsReadout(self._liquids_row, declarations, self.reward_valves)
            self.liquids.frame.pack(side=tk.LEFT, fill=tk.X, expand=True)
            if self.overview:
                self.overview.bind_liquids(self.liquids)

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
    def _fill_animals(self) -> None:
        """Read the saved roster on opening, never pick a rat or change a run.

        This list is a convenience, not authorization. Session Start checks
        the current owner again, including after dialogs (ADR-0319, 0343).
        """
        if self._session_is_active():
            self._animal_box.configure(values=())
            return
        try:
            records = animals.load_records_for_write(self._roster_path)
            owned = set(animals.experimenter_ids(records, self._profile) or ())
            ids = [a for a in animals.active_ids(records) if a in owned and a != "000"]
            message = "" if ids else f"No active animals for {self._profile}. Check Animal roster."
        except (RecordsFileError, OSError, ValueError) as exc:
            ids = []
            message = "Roster unreadable. Check Animal roster."
            runtime_errors.report("animal_list", exc)
        self._animal_box.configure(values=[*ids, "000"])
        self._roster_status.configure(text=message)
        if self.overview:
            self.overview.roster_status()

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
        With nothing chosen, the first controller, as before (Start is
        refused then anyway, docs/decisions/0332)."""
        first = self._panels[0][0] if self._panels else ""
        return self._mode_by_label.get(self._current_label,
                                       self._mode_by_label.get(first, MODE_PHASE3))

    def _session_is_active(self) -> bool:
        if self._session_active is None:
            return False
        try:
            return bool(self._session_active())
        except Exception:
            return False

    # ------------------------------------------- fresh procedure choice (0332)
    def _fill_choices(self) -> None:
        """List every procedure, grouped by stage; read the files each time
        the list opens so a saved edit appears."""
        choices = {}

        def add(text, mode, key):
            # Two procedures may share a label; the key keeps both entries.
            while text in choices or text in (STANDARD_CUED, FREE_CHOICE):
                text = f"{text} ({key})"
            choices[text] = (mode, key)

        if self.rules is not None:
            for key, label in self._ask_choices(self.rules):
                add(f"Shaping: {label}", MODE_RULES, key)
        if self.phase3 is not None:
            choices[STANDARD_CUED] = (MODE_PHASE3, "")
            for key, label in self._ask_choices(self.phase3):
                add(f"Cued: {label}", MODE_PHASE3, key)
        choices[FREE_CHOICE] = (MODE_FREE, "")
        self._choices = choices
        try:
            self._selector.configure(values=list(choices))
        except tk.TclError:
            pass

    @staticmethod
    def _ask_choices(child) -> list:
        lister = getattr(child, "procedure_choices", None)
        if lister is None:
            return []
        try:
            return list(lister())
        except Exception as exc:
            runtime_errors.report("procedure_list", exc)
            return []

    def _label_for(self, choice) -> str:
        # Display text only, never a list item or a choice (ADR-0349).
        if choice is None and self.overview:
            return "Choose a procedure…"
        for label, value in self._choices.items():
            if value == choice:
                return label
        return ""

    def choice(self) -> Optional[Tuple[str, str]]:
        """``(mode, key)`` chosen for the next session, or None."""
        return self._choice

    def procedure_problem(self) -> Optional[str]:
        """Why Start has no procedure, or None once one is chosen. A
        controller that lost its own choice (a new animal, an alias moved,
        a reload without that phase) clears the list too."""
        if self._choice is None:
            return NO_PROCEDURE
        if (self._profile or self._choice[0] == MODE_FREE) and not self.animal_id().strip():
            return NO_ANIMAL
        if not self._child_has_choice() or self._animal_now() != self._choice_animal:
            self.clear_procedure()
            return NO_PROCEDURE
        return None

    def _animal_now(self) -> str:
        """The rat the Animal ID names now: its roster id, else the text."""
        text = self.animal_id().strip()
        path = (self._roster_path or getattr(self.phase3, "_roster_path", None)
                or animals.animals_json_path())
        try:
            st = os.stat(path)
            stamp = (str(path), st.st_mtime_ns, st.st_size)
        except (OSError, TypeError, ValueError):
            stamp = None
        if stamp != self._roster_stamp or self._registry is None:
            self._roster_stamp = stamp
            self._registry = animals.load_registry(str(path))
        return self._registry.normalize(text) or text

    def _child_has_choice(self) -> bool:
        child = {MODE_PHASE3: self.phase3, MODE_RULES: self.rules}.get(
            self._choice[0]) if self._choice else None
        chosen = getattr(child, "procedure_chosen", None)
        return chosen is None or bool(chosen())

    def choose(self, mode: str, key: str = "") -> bool:
        """Choose ``(mode, key)`` as the operator would; False if refused."""
        self._fill_choices()
        label = self._label_for((mode, key))
        if not label:
            return False
        self._selector_var.set(label)
        return self._on_select()

    def clear_procedure(self) -> None:
        """Nothing chosen: after Stop and on a change of animal. The choice
        is cleared even when the old controller cannot be released yet (a
        cue still to silence); its panel then stays in view until it can."""
        if self._session_is_active() or self._choice is None:
            return
        self._choice = None
        self._selector_var.set(self._label_for(None))
        self._tell_children(None)
        # Quietly: this also runs from the Session panel's poll.
        if not self._show("", quiet=True) and self.overview:
            self.overview.display(recovery=True)

    def _animal_changed(self, *_):
        self.clear_procedure()
        if self.overview:
            self.overview.identity()

    def _on_select(self, _evt=None) -> bool:
        choice = self._choices.get(self._selector_var.get())
        if choice is None or (choice == self._choice and self._child_has_choice()):
            return choice is not None
        if self._session_is_active():
            # The procedure is fixed from Start to Stop: switching would disarm
            # the controller the session is recording (docs/decisions/0245).
            self._selector_var.set(self._label_for(self._choice))
            messagebox.showinfo(
                "Procedure",
                "Stop the session first.\n\nThe procedure can't be changed "
                "while a session is recording: the session is saved as one "
                "kind (Phase 3 Cued, Rules Shaping or Free Recording) from "
                "Start to Stop.")
            return False
        if self.is_stopping():
            self._selector_var.set(self._label_for(self._choice))
            messagebox.showinfo("Quit paused", "Confirm silence and retry Quit before training.")
            return False
        return self._apply_choice(choice)

    def _apply_choice(self, choice) -> bool:
        """Show the chosen controller and give it the key."""
        animal = self._animal_now()
        if not self._show_panel(choice[0]):
            self._selector_var.set(self._label_for(self._choice))
            return False
        self._choice = choice
        self._choice_animal = animal
        self._selector_var.set(self._label_for(choice))
        self._tell_children(choice)
        if self.overview:
            self.overview.display()
            if self.liquids:
                self.liquids.refresh()
        return True

    def _tell_children(self, choice) -> None:
        for mode, child in ((MODE_PHASE3, self.phase3), (MODE_RULES, self.rules)):
            pick = getattr(child, "choose_procedure", None)
            if pick is None:
                continue
            try:
                pick(choice[1] if choice and choice[0] == mode else None)
            except Exception as exc:
                runtime_errors.report("procedure_choice", exc)

    def _show_panel(self, mode: Optional[str]) -> bool:
        return self._show(session_mode_label(mode) if mode else "")

    def _show(self, label: str, *, recovery=False, quiet=False) -> bool:
        """Switch previews. Only Session Start can activate a task (ADR-0299).
        A blank label shows the prompt to choose a procedure. ``quiet``: a
        controller that cannot be released yet just stays in view."""
        if label == self._current_label:
            return True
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
                if quiet:
                    return False
                messagebox.showerror(
                    "Controller switch stopped",
                    "The previous controller has not finished. Keep the rat off "
                    "the maze, confirm silence and use Quit rig before training.")
                return False
        self._current_label = label
        for name, module in (*self._panels, ("", self._choose_panel)):
            widget = module.widget()
            if name == label:
                widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=True,
                            padx=2, pady=2)
            else:
                widget.pack_forget()
        if self.liquids is not None:
            self.liquids.refresh()
        if self.overview and (not label or recovery):
            self.overview.display(recovery=recovery)
        return True
