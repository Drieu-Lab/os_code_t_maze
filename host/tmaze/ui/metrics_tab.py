"""
metrics_tab.py - the Metrics tab: a live session strip above the session plots.

Builds the Metrics tab (docs/decisions/0338) from two parts:

    MetricsSessionStrip  one row an operator can act from without leaving the
                         plots: the session state (red on a fault or the
                         session limit, by the camera-led header's rules in
                         ``rig_readouts``), the training clock, video saving,
                         Mark moment, Pause/Resume, Stop session and Back to Rig
                         view, with the Session panel's status line below. It
                         acts only through the Session panel and the trial-control
                         callbacks, so Stop, Pause refusals and notes behave as
                         on the Rig view. It never starts a session.
    MetricsTab           the strip's slot, then the session traces stacked above
                         the trial-by-trial choice raster on one ``TrialAxis``:
                         one trial axis, one rolling window, one probe shading
                         switch and one inspected trial for both plots.

Hiding the tab leaves both plots and their viewport as they were, so returning
from the Rig view resumes the same browsing. Faults stay visible from here: the
strip turns red, and the window's error badge and status bar sit outside the
tabs.

Module contract (so experiment_control registers it like any other module):
    widget() -> the Tk widget to place
    apply(info) -> None   no-op (the parts read published state)
    close() -> None       cancel every part's self-poll
"""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk
from typing import Callable, List, Optional

from tmaze.core.phase3.trial_axis import TrialAxis
from tmaze.core.session import rig_readouts as rr
from tmaze.ui.phase3_choice_raster_view import Phase3ChoiceRasterView
from tmaze.ui.phase3_traces_view import Phase3TracesView
from tmaze.ui.rig_camera_layout import (
    MUTED, SMALL_FONT, VALUE_FONT, _SEVERITY_BG, _SEVERITY_FG, _Polling, _safe,
    session_header_state)

try:
    from tmaze.ui.tooltips import tip
except Exception:  # pragma: no cover
    def tip(*_a, **_k):  # type: ignore
        return None

# Starting canvas heights; the grid weights then share the tab's height 4:1
# between the traces (six subplots) and the raster, shrinking both on a short
# screen.
TRACES_CANVAS_H = 320
RASTER_CANVAS_H = 130
TRACES_WEIGHT = 4
RASTER_WEIGHT = 1


class MetricsSessionStrip(_Polling):
    """Session state and the session actions on the Metrics tab."""

    def __init__(self, parent: tk.Misc, *, session_getter, progress_getter,
                 limit_getter, camera_getter, on_rig_view: Callable[[], None],
                 make_pause: Optional[Callable[[tk.Misc], object]] = None):
        super().__init__(ttk.Frame(parent))
        self._session_getter = session_getter
        self._progress_getter = progress_getter
        self._limit_getter = limit_getter
        self._camera_getter = camera_getter
        self.pause_bar = None
        f = self._frame
        row = ttk.Frame(f)
        row.pack(side=tk.TOP, fill=tk.X)
        self._status = tk.Label(row, font=("TkDefaultFont", 12, "bold"), padx=8)
        self._status.pack(side=tk.LEFT, padx=(2, 10), pady=2)
        tip(self._status, "metrics.status")
        self._plain_bg = self._status.cget("background")
        self._clock = ttk.Label(row, font=VALUE_FONT)
        self._clock.pack(side=tk.LEFT, padx=(0, 12))
        tip(self._clock, "rig.clock")
        self._video = tk.Label(row, font=SMALL_FONT, padx=4)
        self._video.pack(side=tk.LEFT)

        back = ttk.Button(row, text="Back to Rig view", command=on_rig_view)
        back.pack(side=tk.RIGHT, padx=(10, 4))
        tip(back, "metrics.rig_view")
        self.stop_btn = ttk.Button(row, text="Stop session", command=self._stop)
        self.stop_btn.pack(side=tk.RIGHT, padx=(6, 0))
        tip(self.stop_btn, "metrics.stop")
        if make_pause is not None:
            self.pause_bar = make_pause(row)
            self.pause_bar.widget().pack(side=tk.RIGHT)
        self.mark_btn = ttk.Button(row, text="Mark moment", command=self._mark)
        self.mark_btn.pack(side=tk.RIGHT, padx=(0, 6))
        tip(self.mark_btn, "session.mark")

        self._line = ttk.Label(f, foreground=MUTED, anchor="w", justify="left")
        self._line.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(0, 2))
        f.bind("<Configure>", lambda e: self._line.configure(
            wraplength=max(300, e.width - 20)))
        self._start()

    def _stop(self) -> None:
        stop = getattr(self._session_getter(), "request_stop", None)
        if stop is not None:
            stop()

    def _mark(self) -> None:
        mark = getattr(self._session_getter(), "mark_moment", None)
        if mark is not None:
            mark()

    def refresh(self) -> None:
        session = self._session_getter()
        hs = session_header_state(session)
        text, sev = rr.header_status(hs, bool(_safe(self._limit_getter)))
        self._paint(self._status, text, sev)
        progress = (_safe(self._progress_getter)
                    if not hs.get("unavailable") and (hs.get("active") or hs.get("stop_ts"))
                    else None)
        self._clock.configure(text=rr.header_clock(hs, progress))
        camera = _safe(self._camera_getter)
        health = _safe(getattr(camera, "health", None), {}) if camera else {}
        vtext, vsev = rr.video_text(hs, health, time.monotonic())
        self._paint(self._video, vtext, vsev)
        # Stop retries a Stop that did not finish, as the Session panel does.
        self.stop_btn.state(["!disabled" if hs.get("active") else "disabled"])
        self.mark_btn.state(["!disabled" if session is not None else "disabled"])
        # Keep the controls' row available for Stop even at small widths.
        # The wrapping line names the recording that owns the plots (ADR-0342).
        identity = ""
        if hs.get("animal"):
            prefix = "Last: " if not hs.get("active") else ""
            kind = "Bench" if hs.get("bench") else "Experimental"
            identity = f"{prefix}{hs['animal']} · {kind}"
        lines = [t for t in (identity, rr.behavior_text(hs),
                             _safe(getattr(session, "status_text", None), ""),
                             _safe(getattr(session, "mark_text", None), ""))
                 if t]
        line = " \u00b7 ".join(lines)
        if self._line.cget("text") != line:
            self._line.configure(text=line)

    def _paint(self, label: tk.Label, text: str, sev: str) -> None:
        bg = _SEVERITY_BG.get(sev) or self._plain_bg
        if (label.cget("text"), label.cget("background")) != (text, bg):
            label.configure(text=text, foreground=_SEVERITY_FG.get(sev),
                            background=bg)


class MetricsTab:
    """The Metrics tab: a slot for the session strip, then the traces above
    the choice raster on one shared trial axis."""

    def __init__(self, parent: tk.Misc, *, state_getter,
                 animal_getter: Optional[Callable[[], str]] = None):
        self._frame = ttk.Frame(parent)
        self._parts: List[object] = []
        # Filled by add_strip once the Session panel exists.
        self.strip_slot = ttk.Frame(self._frame)
        self.strip_slot.pack(side=tk.TOP, fill=tk.X)
        ttk.Separator(self._frame).pack(side=tk.TOP, fill=tk.X)

        plots = ttk.Frame(self._frame)
        plots.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.axis = TrialAxis()
        self.traces = Phase3TracesView(
            plots, state_getter=state_getter, animal_getter=animal_getter,
            axis=self.axis, canvas_height=TRACES_CANVAS_H)
        self.raster = Phase3ChoiceRasterView(
            plots, state_getter=state_getter, axis=self.axis,
            axis_controls=False, canvas_height=RASTER_CANVAS_H)
        self.traces.widget().grid(row=0, column=0, sticky="nsew", padx=2, pady=2)
        self.raster.widget().grid(row=1, column=0, sticky="nsew", padx=2, pady=2)
        plots.rowconfigure(0, weight=TRACES_WEIGHT)
        plots.rowconfigure(1, weight=RASTER_WEIGHT)
        plots.columnconfigure(0, weight=1)
        self._parts += [self.traces, self.raster]

    def add_strip(self, strip: MetricsSessionStrip) -> None:
        """Place a strip built in ``strip_slot``; closed with the tab."""
        strip.widget().pack(side=tk.TOP, fill=tk.X)
        self._parts.append(strip)

    # ------------------------------------------------------- module contract
    def widget(self) -> tk.Widget:
        return self._frame

    def apply(self, _info) -> None:
        return None

    def close(self) -> None:
        for part in self._parts:
            try:
                part.close()
            except Exception:
                pass
