"""
task_interface.py - what the Session panel asks of a task tab (pure core).

The Session panel (``ui/session_controller``) records a session; the task it
records is run by a task tab - today the Phase 3 Cued tab or the Rules
Shaping tab; a Free Recording runs no task and :class:`FreeTask` answers for
it (docs/decisions/0284). :class:`SessionTask` is the one written list of what the panel
asks a task, so both tabs answer the same questions and the panel no longer
checks "does this tab have a method of that name?" before each call
(docs/decisions/0265). A tab with nothing to say gives an empty answer (None,
``{}``, ``[]``). :class:`NoTask` answers for a tab that is not there
(headless use, or a window built without the Task tab).

Both tasks stop before the camera closes (ADR-0287). Rules is tied to the
recording right after the session file is made and Phase 3 after the camera
starts (the panel calls ``set_session_context`` at those two moments).

Errors: an error raised inside a tab's answer at Start or Stop is caught by
the panel, counted on the red error badge (``runtime_errors``) and noted on
the session; Start or Stop then finishes (docs/decisions/0265). A tab whose
answer is made of several independent parts reports a failing part through
:func:`collect_parts` and keeps the others.

Pure stdlib; headless tests: python -m unittest tests.test_task_interface
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Protocol, Tuple

if TYPE_CHECKING:
    from tmaze.core.session.session_preview import Preview

from tmaze.core import runtime_errors
from tmaze.core.session import task_summary
from tmaze.core.session import settings_used as settings_used_record
from tmaze.core.session.session_meta import MODE_FREE, MODE_PHASE3, MODE_RULES
from tmaze.core.session.session_start import FREE_STAGE, RULES_STAGE_FALLBACK

# The badge source each tab's errors are counted under (runtime_errors).
TASK_ERROR_SOURCE = {MODE_PHASE3: "phase3_task", MODE_RULES: "rules_task",
                     MODE_FREE: "free_task"}


def shutdown_pending(*tabs) -> bool:
    """A closing tab blocks both tasks' shared sender, even before Start.

    Also called at the socket: read only flags, never widgets or logs.
    Missing panels have no worker to wait for (ADR-0287).
    """
    for tab in tabs:
        stopping = getattr(tab, "is_stopping", None)
        if stopping is not None and stopping() is True:
            return True
    return False


@dataclass(frozen=True)
class StartChecks:
    """What Start checks with the task before recording: the files read at
    arm that changed on disk since (docs/decisions/0248, 0263), whether a
    re-arm has not yet begun its fresh run (Phase 3 only, docs/decisions/0262),
    the Animal ID box as it was when the reward was sized at the tick of
    Arm (Phase 3 only, docs/decisions/0270; None when not armed).
    """
    files_changed: List[str] = field(default_factory=list)
    rearm_pending: bool = False
    reward_sized_for: Optional[str] = None
    prepared: Optional[Preview] = None  # frozen for recording, ADR-0293


@dataclass(frozen=True)
class SummaryContext:
    """What a task needs from the panel to give its summary inputs at Stop:
    the session start's ISO time, the session folder, and the behavior
    panel's locomotor snapshot getter (called only by the task that uses it).
    """
    t0_iso: Optional[str]
    session_dir: Optional[str]
    locomotor: Callable[[], Any]


class SessionTask(Protocol):
    """The questions the Session panel asks a task tab (docs/decisions/0265).

    Called on the Tk thread. ``mode`` is the session mode the task records
    (``session_meta.MODE_PHASE3`` / ``MODE_RULES`` / ``MODE_FREE``)."""

    mode: str

    def is_armed(self) -> Optional[bool]:
        """Whether the task's Arm box is ticked; None = no task to ask (Start
        then neither refuses nor asks)."""

    def armed_animal(self) -> Optional[str]:
        """The rat the task was armed for, or None when nothing was armed for
        a rat (docs/decisions/0261, 0263)."""

    def armed_registry(self):
        """The roster copy the task read at its last arm, or None; Start
        checks the typed id against it (docs/decisions/0265)."""

    def start_checks(self) -> StartChecks:
        """See :class:`StartChecks`."""

    def preview_matches(self, shown: Preview) -> bool:
        """Recheck the displayed plan against fresh inputs, without activating it."""

    def hold_for_start(self) -> bool:
        """Stop admitting work and hand the run to Session for file creation."""

    def recording_ready(self) -> None:
        """Return the run to its worker after the recording is ready."""

    def set_session_context(self, session_id: str = "", out_dir: str = "",
                            session_t0: Optional[dict] = None) -> None:
        """Create this recording's task files synchronously, or raise on
        failure. No arguments releases the files (ADR-0297)."""

    def withdraw_permission(self, cutoff: dict) -> None:
        """Block new automatic actions and freeze time at Stop's clock snapshot."""

    def finish_pending(self) -> bool:
        """Seal task inputs and confirm all previously captured evidence is in."""

    def release_for_switch(self, *, review: bool = False) -> bool:
        """Withdraw an unbound run. On review refresh the draft instead of resetting it."""

    def on_stop(self) -> Optional[str]:
        """Silence and disarm before camera close; retain final summary inputs."""

    def silence_pending(self) -> bool:
        """Whether the task still needs to send a cue stop after disarming."""

    def after_stop(self) -> None:
        """Called once the bundle is written."""

    def stream_paths(self) -> Dict[str, Optional[str]]:
        """``{manifest stream key: file path or None}`` of the task's data
        files, in the order to record them."""

    def manifest_provenance(self) -> Dict[str, Any]:
        """Blocks to add to the manifest's provenance (key -> value)."""

    def config_copy(self) -> Optional[Tuple[str, Any]]:
        """``(file name, contents)`` the bundle's config/ copy of the task's
        settings file is replaced with - a JSON object, or the file's exact
        bytes as the tab loaded it (docs/decisions/0277) - or None for a plain
        copy."""

    def config_files(self) -> Dict[str, str]:
        """``{file name: path}`` of extra settings files to copy into the
        bundle's config/ folder for this run, e.g. the cued presets file of a
        rat with a preset (docs/decisions/0275); ``{}`` for none."""

    def settings_used(self) -> Optional[Dict[str, Any]]:
        """``{"settings_from": ..., "settings": [{setting, value, source}]}``
        the session runs with, for the bundle's
        ``config/session_settings_used.json`` (docs/decisions/0277; the panel
        adds the header), or None to write no record."""

    def stage_label(self) -> str:
        """The training stage this task records (docs/decisions/0079)."""

    def current_trial_index(self) -> Optional[int]:
        """The 0-based trial in progress, or None (no trials)."""

    def limit_reached(self) -> Optional[dict]:
        """The session limit that fired, or None (docs/decisions/0190)."""

    def pre_start_rewards(self) -> list:
        """``(port, pulse_ms)`` of reward the task gave between arming and
        Start, which no session counts (docs/decisions/0245)."""

    def summary_inputs(self, ctx: SummaryContext) -> Dict[str, Any]:
        """The task's keyword arguments for ``session_summary.build_summary``."""

    def set_intervention_sink(self, cb: Optional[Callable[[dict], None]]) -> None:
        """Where the task hands its automatic session events (docs/decisions/0111)."""


# Every name of the list, in its order (tests check both tabs answer each).
TASK_METHODS = (
    "is_armed", "armed_animal", "armed_registry", "start_checks", "preview_matches",
    "hold_for_start", "recording_ready", "set_session_context",
    "withdraw_permission", "finish_pending", "release_for_switch",
    "on_stop", "silence_pending", "after_stop", "stream_paths",
    "manifest_provenance", "config_copy", "config_files", "settings_used",
    "stage_label",
    "current_trial_index", "limit_reached", "pre_start_rewards",
    "summary_inputs", "set_intervention_sink")


class NoTask:
    """A missing task cannot confirm its recording. Only Free needs no task."""

    def __init__(self, mode: str):
        self.mode = mode

    def is_armed(self) -> Optional[bool]:
        return None

    def armed_animal(self) -> Optional[str]:
        return None

    def armed_registry(self):
        return None

    def start_checks(self) -> StartChecks:
        return StartChecks()

    def preview_matches(self, shown: Preview) -> bool:
        return False

    def hold_for_start(self) -> bool:
        return self.mode == MODE_FREE

    def recording_ready(self) -> None:
        return None

    def set_session_context(self, session_id: str = "", out_dir: str = "",
                            session_t0: Optional[dict] = None) -> None:
        return None

    def withdraw_permission(self, cutoff: dict) -> None:
        return None

    def finish_pending(self) -> bool:
        return True

    def silence_pending(self) -> bool:
        return False

    def release_for_switch(self, *, review: bool = False) -> bool:
        return True

    def on_stop(self) -> Optional[str]:
        return None

    def after_stop(self) -> None:
        return None

    def stream_paths(self) -> Dict[str, Optional[str]]:
        return {}

    def manifest_provenance(self) -> Dict[str, Any]:
        return {}

    def config_copy(self) -> Optional[Tuple[str, Any]]:
        return None

    def config_files(self) -> Dict[str, str]:
        return {}

    def settings_used(self) -> Optional[Dict[str, Any]]:
        return None

    def stage_label(self) -> str:
        # A Rules session still names its stage; a Phase 3 one with no tab
        # leaves it for the operator's override (docs/decisions/0079).
        if self.mode == MODE_FREE:
            return FREE_STAGE
        return RULES_STAGE_FALLBACK if self.mode == MODE_RULES else ""

    def current_trial_index(self) -> Optional[int]:
        return None

    def limit_reached(self) -> Optional[dict]:
        return None

    def pre_start_rewards(self) -> list:
        return []

    def summary_inputs(self, ctx: SummaryContext) -> Dict[str, Any]:
        if self.mode == MODE_FREE:
            return task_summary.free_summary_kwargs()
        if self.mode == MODE_RULES:
            return task_summary.rules_summary_kwargs([])
        return task_summary.phase3_summary_kwargs(
            snapshot=None, t0_iso=ctx.t0_iso, locomotor=ctx.locomotor(),
            params=task_summary.task_params_from_bundle(ctx.session_dir, current=True))

    def set_intervention_sink(self, cb) -> None:
        return None


class FreeTask(NoTask):
    """The answers for a Free Recording (docs/decisions/0284): no task runs,
    so nothing is armed, tied to the recording or counted as task reward.
    Unlike a missing tab it writes the settings record, with no rows (no
    setting was used); the stage ("Free") and the summary (only the mode and
    the hand-given water) are :class:`NoTask`'s answers for this mode."""

    def __init__(self):
        super().__init__(MODE_FREE)

    def settings_used(self) -> Optional[Dict[str, Any]]:
        return {"settings_from": settings_used_record.SETTINGS_FROM_FILES,
                "settings": []}


def is_no_task(task) -> bool:
    """True for the :class:`NoTask` stand-in (not a :class:`FreeTask`)."""
    return isinstance(task, NoTask) and not isinstance(task, FreeTask)


def collect_parts(mode: str, parts: List[Tuple[str, Callable[[], Any]]], *,
                  keep_failed: bool = False) -> Dict[str, Any]:
    """``{key: getter()}`` for each ``(key, getter)`` in order. A getter that
    raises is counted on the error badge under the task's source, so one
    broken part does not lose the others (docs/decisions/0265); its key is
    left out, or kept as None with ``keep_failed``."""
    out: Dict[str, Any] = {}
    for key, getter in parts:
        try:
            out[key] = getter()
        except Exception as exc:
            runtime_errors.report(TASK_ERROR_SOURCE.get(mode, mode), exc,
                                  prefix=f"{key}: ")
            if keep_failed:
                out[key] = None
    return out
