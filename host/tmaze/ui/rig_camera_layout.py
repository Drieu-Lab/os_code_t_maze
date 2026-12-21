"""
rig_camera_layout.py - the parts of the camera-led Rig view (docs/decisions/0330).

Three Tk modules, each with the usual contract (``widget()``, ``apply(info)``,
``close()``), built by ``experiment_control`` when it is launched with
``--layout camera``. They read state; none of them starts, stops or changes a
session, so the two layouts drive the rig through the same controllers.

    RigHeader    one line: animal, stage, profile, trainer, Start time,
                 Experimental/Bench, the session state, behavior and video
                 saving, and the training clock against its limit.
    PortSignals  Center licks and Valve pulses over the bottom of the camera
                 preview, each flashing when it counts
                 (:mod:`tmaze.core.session.port_counts`).
    RigReadouts  the stage's large figures beside the camera: choice
                 performance for a cued session, reward acquisition for a
                 shaping recording (:mod:`tmaze.core.session.rig_readouts`).
"""

from __future__ import annotations

import sys
import time
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from tmaze.core.phase3 import phase3_stats
from tmaze.core.phase3.spatial_ribbon import probe_status
from tmaze.core.session import rig_readouts as rr
from tmaze.core.session.port_counts import PortCounts
from tmaze.core.session.session_meta import MODE_FREE, MODE_PHASE3, MODE_RULES
from tmaze.core.session.session_start import session_mode_label
from tmaze.ui.trial_ribbon_view import progress_signature

try:
    from tmaze.ui.tooltips import tip
except Exception:  # pragma: no cover
    def tip(*_a, **_k):  # type: ignore
        return None

POLL_MS = 250
FLASH_MS = 600

MUTED = "#5f6670"
INK = "#1f2328"
ACCENT = "#1f5fbf"
_SEVERITY_FG = {rr.OK: INK, rr.ATTENTION: "#8a5300", rr.ALERT: "#ffffff"}
_SEVERITY_BG = {rr.OK: None, rr.ATTENTION: None, rr.ALERT: "#b3261e"}

TITLE_FONT = ("TkDefaultFont", 12, "bold")
FIGURE_FONT = ("TkDefaultFont", 20, "bold")
VALUE_FONT = ("TkDefaultFont", 11, "bold")
SMALL_FONT = ("TkDefaultFont", 9)


def _safe(fn, default=None):
    if fn is None:
        return default
    try:
        return fn()
    except Exception:
        return default


_REPORTED: set = set()


def report_once(where: str, exc: BaseException) -> None:
    """Print a refresh error once per place, so a frozen readout is traceable
    without flooding the console four times a second."""
    key = (where, type(exc).__name__, str(exc))
    if key not in _REPORTED:
        _REPORTED.add(key)
        print(f"[rig view] {where}: {type(exc).__name__}: {exc}", file=sys.stderr)


class _Polling:
    """A module that refreshes itself every ``POLL_MS`` until closed."""

    def __init__(self, frame: tk.Misc) -> None:
        self._frame = frame
        self._job: Optional[str] = None
        self._closed = False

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

    def _start(self) -> None:
        self._tick()

    def _tick(self) -> None:
        if self._closed:
            return
        try:
            self.refresh()
        except tk.TclError:
            return
        except Exception as exc:  # keep polling: a stale header hides faults
            report_once(type(self).__name__, exc)
        try:
            self._job = self._frame.after(POLL_MS, self._tick)
        except tk.TclError:
            self._job = None

    def refresh(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError


def session_header_state(session) -> dict:
    """An unreadable session is neither idle nor safe to relabel (ADR-0342)."""
    hs = _safe(getattr(session, "header_state", None), {}) or {}
    if session is not None and "active" not in hs:
        # Preserve the Metrics Stop button whenever Session says it is active.
        return {"unavailable": True,
                "active": bool(_safe(getattr(session, "is_active", None)))}
    return hs


class RigHeader(_Polling):
    """The Rig view's top line (see the module docstring)."""

    def __init__(self, parent: tk.Misc, *, animal_getter, session_getter,
                 progress_getter, limit_getter, camera_getter,
                 profile: str = "", on_quit: Optional[Callable[[], None]] = None):
        super().__init__(ttk.Frame(parent))
        self._animal_getter = animal_getter
        self._session_getter = session_getter
        self._progress_getter = progress_getter
        self._limit_getter = limit_getter
        self._camera_getter = camera_getter
        self._profile = profile
        f = self._frame
        self._animal = ttk.Label(f, font=("TkDefaultFont", 16, "bold"))
        self._animal.pack(side=tk.LEFT, padx=(6, 14))
        self._stage = ttk.Label(f, font=VALUE_FONT)
        self._stage.pack(side=tk.LEFT, padx=(0, 14))
        self._meta = ttk.Label(f, foreground=MUTED)
        self._meta.pack(side=tk.LEFT)
        if on_quit is not None:
            quit_btn = ttk.Button(f, text="Quit rig", command=on_quit)
            quit_btn.pack(side=tk.RIGHT, padx=(12, 4))
            tip(quit_btn, "quit.rig")
        self._clock = ttk.Label(f, font=VALUE_FONT)
        self._clock.pack(side=tk.RIGHT, padx=(14, 0))
        tip(self._clock, "rig.clock")
        self._video = tk.Label(f, font=SMALL_FONT, padx=4)
        self._video.pack(side=tk.RIGHT, padx=(14, 0))
        self._behavior = ttk.Label(f, font=SMALL_FONT)
        self._behavior.pack(side=tk.RIGHT, padx=(14, 0))
        self._status = tk.Label(f, font=("TkDefaultFont", 14, "bold"), padx=8)
        self._status.pack(side=tk.TOP, pady=2)
        self._plain_bg = self._status.cget("background")
        self._start()

    def refresh(self) -> None:
        session = self._session_getter()
        hs = session_header_state(session)
        if hs.get("unavailable"):
            self._animal.configure(text="ID unknown")
            self._meta.configure(text="")
            self._stage.configure(text="")
            self._clock.configure(text="")
            self._paint(self._status, *rr.header_status(hs, False))
            self._behavior.configure(text=rr.behavior_text(hs))
            self._paint(self._video, *rr.video_text(hs, None, time.monotonic()))
            return
        # The Task field can change while a recording still belongs to the
        # animal accepted at Start. Only use that field for setup (ADR-0342).
        animal = (hs.get("animal") if hs.get("active") or hs.get("stop_ts")
                  else _safe(self._animal_getter, ""))
        last = "Last: " if hs.get("stop_ts") and not hs.get("active") else ""
        self._animal.configure(text=last + ((animal or "").strip() or "No animal"))
        mode_label = (session_mode_label(hs["mode"]) if hs.get("mode")
                      else "No procedure chosen" if hs else "")
        stage = hs.get("stage", "")
        names = [mode_label] + ([stage] if stage and stage != mode_label else [])
        self._stage.configure(text=" \u00b7 ".join(n for n in names if n))
        parts = [f"Profile {self._profile}" if self._profile else "No profile"]
        if hs.get("trainer"):
            parts.append(f"Trainer {hs['trainer']}")
        if hs.get("start_ts"):
            parts.append("started " + time.strftime(
                "%H:%M", time.localtime(hs["start_ts"])))
        parts.append("Bench / Test Run" if hs.get("bench") else "Experimental")
        self._meta.configure(text=" \u00b7 ".join(parts))
        limit_hit = bool(_safe(self._limit_getter))
        text, sev = rr.header_status(hs, limit_hit)
        self._paint(self._status, text, sev)
        self._behavior.configure(text=rr.behavior_text(hs))
        camera = _safe(self._camera_getter)
        health = _safe(getattr(camera, "health", None), {}) if camera else {}
        vtext, vsev = rr.video_text(hs, health, time.monotonic())
        self._paint(self._video, vtext, vsev)
        progress = _safe(self._progress_getter) if hs.get("active") or hs.get(
            "stop_ts") else None
        self._clock.configure(text=rr.header_clock(hs, progress))

    def _paint(self, label: tk.Label, text: str, sev: str) -> None:
        bg = _SEVERITY_BG.get(sev) or self._plain_bg
        if (label.cget("text"), label.cget("background")) != (text, bg):
            label.configure(text=text, foreground=_SEVERITY_FG.get(sev, INK),
                            background=bg)


class PortSignals:
    """Center licks / Valve pulses counters drawn over the camera preview."""

    def __init__(self, over: tk.Misc, counts: PortCounts, *,
                 session_active: Callable[[], bool]):
        self._over = over
        self._counts = counts
        self._session_active = session_active
        self._was_active = False
        self._closed = False
        self._job: Optional[str] = None
        self._shown = tk.BooleanVar(value=True)
        self._cells = {}
        for key, label, relx, anchor, tkey in (
                ("lick", "Center licks", 0.03, "sw", "rig.center_licks"),
                ("pulse", "Valve pulses", 0.97, "se", "rig.valve_pulses")):
            cell = tk.Frame(over, bg="#ffffff", padx=8, pady=3,
                            highlightthickness=1, highlightbackground="#c8ccd2")
            dot = tk.Label(cell, text="\u25cf", fg="#c8ccd2", bg="#ffffff",
                           font=("TkDefaultFont", 11))
            dot.pack(side=tk.LEFT)
            tk.Label(cell, text=label, bg="#ffffff", fg=INK,
                     font=("TkDefaultFont", 10)).pack(side=tk.LEFT, padx=(4, 10))
            value = tk.Label(cell, text="0", bg="#ffffff", fg=INK,
                             font=("TkDefaultFont", 12, "bold"))
            value.pack(side=tk.LEFT)
            tip(cell, tkey)
            self._cells[key] = (cell, dot, value, relx, anchor)
        self.set_shown(True)
        self._render()
        self._poll()

    @property
    def shown_var(self) -> tk.BooleanVar:
        return self._shown

    def set_shown(self, shown: bool) -> None:
        for cell, _dot, _value, relx, anchor in self._cells.values():
            if shown:
                cell.place(in_=self._over, relx=relx, rely=1.0, y=-12,
                           anchor=anchor)
                cell.lift()
            else:
                cell.place_forget()

    def widget(self) -> tk.Widget:
        return self._over

    def apply(self, info) -> None:
        if not self._sync_session():
            return               # counts cover Start to Stop only
        kind = self._counts.add(info)
        if kind:
            self._render()
            self._flash(kind)

    def _sync_session(self) -> bool:
        """Whether a session is recording; resets the counts as one starts."""
        active = bool(_safe(self._session_active, False))
        if active and not self._was_active:
            self._counts.reset()
            self._render()
        self._was_active = active
        return active

    def close(self) -> None:
        self._closed = True
        if self._job is not None:
            try:
                self._over.after_cancel(self._job)
            except tk.TclError:
                pass

    def _poll(self) -> None:
        if self._closed:
            return
        try:
            self._sync_session()
        except Exception as exc:
            report_once("PortSignals", exc)
        try:
            self._job = self._over.after(POLL_MS, self._poll)
        except tk.TclError:
            self._job = None

    def _render(self) -> None:
        try:
            self._cells["lick"][2].configure(text=str(self._counts.licks))
            self._cells["pulse"][2].configure(text=str(self._counts.pulses))
        except tk.TclError:
            pass

    def _flash(self, kind: str) -> None:
        dot = self._cells[kind][1]
        try:
            dot.configure(fg=ACCENT)
            dot.after(FLASH_MS, lambda: _safe(lambda: dot.configure(fg="#c8ccd2")))
        except tk.TclError:
            pass


class _Figure:
    """A large value over a small caption."""

    def __init__(self, parent: tk.Misc, title: str, tkey: str = "") -> None:
        self.frame = ttk.Frame(parent)
        self.title = ttk.Label(self.frame, text=title, foreground=MUTED)
        self.title.pack(anchor="w")
        self.value = ttk.Label(self.frame, text=rr.DASH, font=FIGURE_FONT)
        self.value.pack(anchor="w")
        self.caption = ttk.Label(self.frame, text="", foreground=MUTED,
                                 font=SMALL_FONT)
        self.caption.pack(anchor="w")
        if tkey:
            tip(self.frame, tkey)

    def set(self, title: str, figure) -> None:
        value, caption = figure
        for lbl, text in ((self.title, title), (self.value, value),
                          (self.caption, caption)):
            if lbl.cget("text") != text:
                lbl.configure(text=text)


class _Datum:
    """One ``name ........ value`` row."""

    def __init__(self, parent: tk.Misc, row: int, column: int, tkey: str = ""):
        self.name = ttk.Label(parent, foreground=MUTED)
        self.name.grid(row=row, column=column, sticky="w", padx=(0, 8), pady=2)
        self.value = ttk.Label(parent, font=VALUE_FONT)
        self.value.grid(row=row, column=column + 1, sticky="e", padx=(0, 18),
                        pady=2)
        if tkey:
            tip(self.name, tkey)

    def set(self, name: str, value: str) -> None:
        if self.name.cget("text") != name:
            self.name.configure(text=name)
        if self.value.cget("text") != value:
            self.value.configure(text=value)


class RigReadouts(_Polling):
    """The stage's large figures beside the camera (see the module docstring)."""

    def __init__(self, parent: tk.Misc, *, mode_getter, state_getter,
                 behavior_getter, progress_getter, session_getter):
        super().__init__(ttk.Frame(parent, padding=(8, 4)))
        self._mode_getter = mode_getter
        self._state_getter = state_getter
        self._behavior_getter = behavior_getter
        self._progress_getter = progress_getter
        self._session_getter = session_getter
        self._sig = object()
        self._stats = phase3_stats.compute(None)
        f = self._frame
        f.columnconfigure(0, weight=1)

        self._title = ttk.Label(f, font=TITLE_FONT)
        self._title.grid(row=0, column=0, sticky="w")

        figs = ttk.Frame(f)
        figs.grid(row=1, column=0, sticky="ew", pady=(6, 6))
        self._figures = []
        for i, key in enumerate(("completed", "overall", "recent", "limit")):
            fig = _Figure(figs, "", f"rig.fig.{key}")
            fig.frame.grid(row=0, column=i, sticky="w", padx=(0, 10))
            figs.columnconfigure(i, weight=1, uniform="fig")
            self._figures.append(fig)

        ttk.Separator(f).grid(row=2, column=0, sticky="ew")
        cues = ttk.Frame(f)
        cues.grid(row=3, column=0, sticky="ew", pady=6)
        cues.columnconfigure(1, weight=1)
        cues.columnconfigure(3, weight=1)
        self._cue_rows = [_Datum(cues, 0, 0, "rig.bycue"),
                          _Datum(cues, 0, 2, "rig.bycue")]
        ttk.Separator(f).grid(row=4, column=0, sticky="ew")

        groups = ttk.Frame(f)
        groups.grid(row=5, column=0, sticky="ew", pady=(8, 6))
        groups.columnconfigure(1, weight=1)
        groups.columnconfigure(3, weight=1)
        ttk.Label(groups, text="Excursions", font=TITLE_FONT).grid(
            row=0, column=0, columnspan=2, sticky="w")
        self._right_title = ttk.Label(groups, font=TITLE_FONT)
        self._right_title.grid(row=0, column=2, columnspan=2, sticky="w")
        self._left = [_Datum(groups, r, 0, f"rig.exc.{k}") for r, k in enumerate(
            ("stem", "nonstem", "through", "run", "rate", "distance"), start=1)]
        self._right = [_Datum(groups, r, 2) for r in range(1, 7)]

        ttk.Separator(f).grid(row=6, column=0, sticky="ew")
        water = ttk.Frame(f)
        water.grid(row=7, column=0, sticky="ew", pady=(6, 2))
        water.columnconfigure(0, weight=1)
        wt = ttk.Label(water, text="Estimated session water",
                       font=TITLE_FONT)
        wt.grid(row=0, column=0, sticky="w")
        tip(wt, "rig.water")
        self._water = ttk.Label(water, font=TITLE_FONT)
        self._water.grid(row=0, column=1, sticky="e")
        self._water_split = ttk.Label(water, foreground=MUTED, font=SMALL_FONT,
                                      justify="left")
        self._water_split.grid(row=1, column=0, sticky="nw")
        ttk.Label(water, text="Estimate, not measured intake",
                  foreground=MUTED, font=SMALL_FONT).grid(row=1, column=1,
                                                          sticky="ne")
        self._probe = ttk.Label(f, font=VALUE_FONT, wraplength=700,
                                justify="left")
        self._probe.grid(row=8, column=0, sticky="w", pady=(6, 0))
        tip(self._probe, "rig.probe")
        self._start()

    def refresh(self) -> None:
        mode = _safe(self._mode_getter, MODE_PHASE3)
        # A cued choice alone is not a recording. Qualify the whole set of
        # figures together; water has its own last-animal label (ADR-0345).
        state = _safe(self._state_getter) if mode == MODE_PHASE3 else None
        progress = (_safe(self._progress_getter)
                    if state is not None or mode == MODE_RULES else None)
        behavior = _safe(self._behavior_getter) if state is not None else None
        exc = rr.excursion_lines(behavior)
        for row, (name, key) in zip(self._left, (
                ("Stem-gated", "stem"), ("Non-stem", "nonstem"),
                ("Through stem", "through"), ("Same-side run", "run"),
                ("Stem trips / min", "rate"), ("Distance", "distance"))):
            row.set(name, exc[key])
        # Read the task/manual split even when the camera or an echo is
        # missing. The diagnostic port counters cannot supply it (ADR-0339).
        session = _safe(self._session_getter)
        readout = _safe(getattr(session, "reward_readout", None), (None, ""))
        ml, split = rr.water_lines(*readout)
        self._water.configure(text=ml)
        self._water_split.configure(text=split)
        if mode == MODE_PHASE3:
            self._refresh_cued(state, progress)
        else:
            self._refresh_shaping(mode, progress)

    def _refresh_cued(self, state, progress) -> None:
        sig = (state.arm_mono, progress_signature(state)) if state is not None else None
        if sig != self._sig:
            self._sig = sig
            self._stats = phase3_stats.compute(state)
        f = rr.cued_figures(self._stats, state, progress)
        if state is None:
            title = "Choice performance \u00b7 not started"
        else:
            title = rr.cued_title(state, self._stats)
        self._title.configure(text=title)
        for fig, (name, key) in zip(self._figures, (
                ("Completed", "completed"), ("Overall", "overall"),
                ("Recent", "recent"), ("Trial limit", "limit"))):
            fig.frame.grid()
            fig.set(name, f[key])
        cues = f["cues"] or [("High cue", rr.DASH), ("Low cue", rr.DASH)]
        for row, (name, value) in zip(self._cue_rows, cues):
            row.set(name, value)
        self._right_title.configure(text="Choice patterns")
        for row, (name, value) in zip(self._right, (
                ("Chosen left / right", f["left_right"]),
                ("Win-stay", f["win_stay"]), ("Lose-shift", f["lose_shift"]),
                ("Alternation (cue-aware)", f["alternation"]), ("", ""), ("", ""))):
            row.set(name, value)
        self._probe.configure(text=probe_status(state) if state is not None else "")

    def _refresh_shaping(self, mode, progress) -> None:
        self._title.configure(text=("Reward acquisition" if mode == MODE_RULES
                                    else session_mode_label(mode or MODE_FREE)))
        f = rr.shaping_figures(progress if mode == MODE_RULES else None)
        for fig, (name, key) in zip(self._figures, (
                ("Reward events", "earned"), ("Event limit", "limit"),
                ("Benchmark", "benchmark"))):
            fig.frame.grid()
            fig.set(name, f[key])
        self._figures[3].frame.grid_remove()
        if mode == MODE_RULES:
            self._cue_rows[0].set("Training time", rr.clock_text(progress) or rr.DASH)
        else:
            self._cue_rows[0].set("", "")
        self._cue_rows[1].set("", "")
        self._right_title.configure(text="")
        for row in self._right:
            row.set("", "")
        self._probe.configure(text="")
