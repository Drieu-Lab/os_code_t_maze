"""
spatial_ribbon_view.py - the camera-led Rig view's spatial trial ribbon.

Draws ``spatial_ribbon.ribbon_columns`` on a canvas: one column per trial, rows
Trial / cue / Right / Left / Score / Probe. A ring marks the cued side, a dot
the choice; dashed rings and "?" probe tags are provisional. It shows a window
of 21 (wide) or 11 (compact) trials of the full plan, follows the current trial
until the operator browses (arrows, slider, Shift+wheel), and returns with
Current. Clicking a column inspects it; the owner shows the detail line.
See docs/decisions/0330.

Module contract: widget(), apply(info) (no-op), close() (stops the poll).
"""

from __future__ import annotations

import sys
import tkinter as tk
from tkinter import ttk
from typing import Callable, Iterable, List, Optional

from tmaze.core.phase3 import spatial_ribbon as sr
from tmaze.core.phase3.phase3_log import Phase3StateSnapshot
from tmaze.core.session.rig_readouts import cue_mapping
from tmaze.ui.trial_ribbon_view import progress_signature

try:
    from tmaze.ui.tooltips import tip
except Exception:  # pragma: no cover
    def tip(*_a, **_k):  # type: ignore
        return None

POLL_MS = 100
LABEL_W = 64                 # left column with the row names
ROW_H = 22
ROWS = ("Trial", "cue", "Right", "Left", "Score", "Probe")
DETAIL_HINT = ("Select a trial for its details. Left/Right arrows or "
               "Shift+wheel browse.")

_BG = "#ffffff"
_RIGHT_BG = "#f1f3f5"        # the Right lane, so the two sides read apart
_GRID = "#d0d4d9"
_MUTED = "#6b7280"
_INK = "#1f2328"
_CURRENT_BG = "#1f5fbf"      # the live trial's number
_SELECTED_BG = "#e3e8ef"
_RING_DONE = "#6b7280"
_RING_PLANNED = "#1f5fbf"
_CORRECT = "#1a7f37"
_ERROR = "#b3261e"
_PROBE = "#075950"
_DRAW = "#763d00"
_PROBE_FILL = "#dff3ef"
_CORRECTIVE = "#8a2be2"


class SpatialRibbonView:
    """The spatial trial ribbon (see the module docstring)."""

    def __init__(self, parent: tk.Misc, *,
                 state_getter: Callable[[], Optional[Phase3StateSnapshot]],
                 marks_getter: Optional[Callable[[], Iterable[int]]] = None,
                 on_detail: Optional[Callable[[str], None]] = None,
                 on_width: Optional[Callable[[bool], None]] = None,
                 wide: bool = True, poll_ms: int = POLL_MS) -> None:
        self._state_getter = state_getter
        self._marks_getter = marks_getter
        self._on_detail = on_detail
        self._on_width = on_width
        self._wide = wide
        self._poll_ms = poll_ms
        self._center: Optional[int] = None      # None = follow the current trial
        self._selected: Optional[int] = None
        self._last_error = None
        self._reveal = tk.BooleanVar(value=True)
        self._state: Optional[Phase3StateSnapshot] = None
        self._columns: List[sr.RibbonColumn] = []
        self._marks: set = set()
        self._sig = object()
        self._job: Optional[str] = None
        self._closed = False
        self._setting_slider = False

        self._frame = ttk.Frame(parent)
        self._mapping = ttk.Label(self._frame, font=("TkDefaultFont", 9, "bold"))
        self._mapping.pack(side=tk.TOP, fill=tk.X)
        bar = ttk.Frame(self._frame)
        bar.pack(side=tk.TOP, fill=tk.X)
        self._status = ttk.Label(bar, text="", width=18,
                                 font=("TkDefaultFont", 9, "bold"))
        self._status.pack(side=tk.LEFT)
        self._prev = ttk.Button(bar, text="\u2039", width=2,
                                command=lambda: self._step(-1))
        self._prev.pack(side=tk.LEFT)
        self._slider = ttk.Scale(bar, orient="horizontal", from_=1, to=2,
                                 command=self._on_slider)
        self._slider.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
        self._next = ttk.Button(bar, text="\u203a", width=2,
                                command=lambda: self._step(1))
        self._next.pack(side=tk.LEFT)
        self._legend = ttk.Label(
            bar, text="Ring: target \u00b7 Dot: choice \u00b7 Dashed: provisional",
            foreground=_MUTED, font=("TkDefaultFont", 8))
        self._width_btn = ttk.Button(bar, width=9, command=self._toggle_width)
        self._width_btn.pack(side=tk.RIGHT, padx=(4, 0))
        tip(self._width_btn, "ribbon.width")
        self._current_btn = ttk.Button(bar, text="Current", width=8,
                                       command=self.follow)
        self._current_btn.pack(side=tk.RIGHT, padx=(4, 0))
        tip(self._current_btn, "ribbon.current")
        self._probe_btn = ttk.Button(bar, text="Probe", width=6,
                                     command=self._jump_probe)
        self._probe_btn.pack(side=tk.RIGHT, padx=(4, 0))
        tip(self._probe_btn, "ribbon.probe")
        reveal = ttk.Checkbutton(bar, text="Show current & upcoming cues",
                                 variable=self._reveal, command=self._redraw)
        reveal.pack(side=tk.RIGHT, padx=(8, 0))
        tip(reveal, "ribbon.reveal")

        self._canvas = tk.Canvas(self._frame, height=ROW_H * len(ROWS) + 2,
                                 bg=_BG, highlightthickness=0, takefocus=1)
        self._canvas.pack(side=tk.TOP, fill=tk.X, pady=(2, 0))
        tip(self._canvas, "ribbon.grid")
        self._detail = ttk.Label(self._frame, text=DETAIL_HINT, anchor="w",
                                 foreground=_MUTED)
        self._detail.pack(side=tk.TOP, fill=tk.X)
        self._canvas.bind("<Configure>", lambda _e: self._draw())
        self._canvas.bind("<Button-1>", self._on_click)
        self._canvas.bind("<Left>", lambda _e: self._step(-1))
        self._canvas.bind("<Right>", lambda _e: self._step(1))
        self._canvas.bind("<Shift-MouseWheel>", self._on_wheel)
        self._apply_width_ui()
        self._poll()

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

    # ---------------------------------------------------------------- public
    @property
    def wide(self) -> bool:
        return self._wide

    def set_wide(self, wide: bool) -> None:
        """Switch width, keeping an inspected trial in view."""
        if wide == self._wide:
            return
        self._wide = wide
        if self._selected is not None:
            first, last = self._window()
            if not first <= self._selected <= last:
                self._center = self._selected
        self._apply_width_ui()
        self._draw()

    def follow(self) -> None:
        """Back to following the current trial, with nothing inspected."""
        self._center = None
        self._select(None)
        self._draw()

    # --------------------------------------------------------------- polling
    def _poll(self) -> None:
        if self._closed:
            return
        try:
            state = self._state_getter()
            marks = tuple(sorted(self._marks_getter())) if self._marks_getter else ()
            mapping = cue_mapping(state)
            sig = (progress_signature(state), marks, mapping)
            if sig != self._sig:
                self._sig = sig
                self._state = state
                self._marks = set(marks)
                self._mapping.configure(text=f"Mapping: {mapping}" if mapping else "")
                self._redraw()
        except tk.TclError:
            self._job = None
            return
        except Exception as exc:  # keep following; report once
            self._sig = None
            self._mapping.configure(text="")
            self._state = None
            self._redraw()
            key = (type(exc).__name__, str(exc))
            if key != self._last_error:
                self._last_error = key
                print(f"[rig view] SpatialRibbonView: {key[0]}: {key[1]}",
                      file=sys.stderr)
        try:
            self._job = self._frame.after(self._poll_ms, self._poll)
        except tk.TclError:
            self._job = None

    def _redraw(self) -> None:
        self._columns = sr.ribbon_columns(self._state,
                                          reveal_upcoming=self._reveal.get())
        if self._selected is not None:
            self._show_detail()
        self._draw()

    def _show_detail(self) -> None:
        col = self._column(self._selected) if self._selected is not None else None
        text = col.detail if col else ""
        self._detail.configure(text=text or DETAIL_HINT)
        if self._on_detail is not None:
            self._on_detail(text)

    # ---------------------------------------------------------------- window
    def _width_trials(self) -> int:
        return sr.WIDE_TRIALS if self._wide else sr.COMPACT_TRIALS

    def _current_trial(self) -> int:
        for c in self._columns:
            if c.is_current:
                return c.trial
        return 1

    def _window(self):
        center = self._center if self._center is not None else self._current_trial()
        return sr.window(len(self._columns), center, self._width_trials())

    def _column(self, trial: int) -> Optional[sr.RibbonColumn]:
        if 1 <= trial <= len(self._columns):
            return self._columns[trial - 1]
        return None

    def _step(self, delta: int) -> None:
        if not self._columns:
            return
        first, last = self._window()
        radius = self._width_trials() // 2
        total = len(self._columns)
        self._center = max(1 + radius, min(max(1 + radius, total - radius),
                                           first + radius + delta))
        self._draw()

    def _on_slider(self, value) -> None:
        if self._setting_slider or not self._columns:
            return
        self._center = int(round(float(value)))
        self._draw()

    def _on_wheel(self, event) -> str:
        self._step(-1 if event.delta > 0 else 1)
        return "break"

    def _jump_probe(self) -> None:
        state = self._state
        if state is None:
            return
        fired = [t for t in getattr(state, "probe_fired_trials", ()) if t]
        starts = [t for t in getattr(state, "probe_start_trials", ()) if t]
        if fired:
            self._center = fired[-1] + self._width_trials() // 4
        elif starts:
            self._center = starts[0]
        else:
            return
        self._draw()

    def _toggle_width(self) -> None:
        self.set_wide(not self._wide)
        if self._on_width is not None:
            self._on_width(self._wide)

    def _apply_width_ui(self) -> None:
        self._width_btn.configure(text="Compact" if self._wide else "Wide")
        if self._wide:
            self._legend.pack(side=tk.LEFT, padx=(8, 0), after=self._next)
        else:
            self._legend.pack_forget()

    # ------------------------------------------------------------- selection
    def _select(self, trial: Optional[int]) -> None:
        self._selected = trial
        self._show_detail()

    def _on_click(self, event) -> None:
        self._canvas.focus_set()
        first, last = self._window()
        n = last - first + 1
        width = self._canvas.winfo_width() - LABEL_W
        if n <= 0 or width <= 0 or event.x < LABEL_W:
            return
        trial = first + min(n - 1, int((event.x - LABEL_W) * n / width))
        self._select(None if trial == self._selected else trial)
        self._draw()

    # ------------------------------------------------------------------ draw
    def _draw(self) -> None:
        c = self._canvas
        try:
            c.delete("all")
            w = c.winfo_width()
        except tk.TclError:
            return
        for r, name in enumerate(ROWS):
            label = sr.cue_unit(self._state) if name == "cue" else name
            c.create_text(4, r * ROW_H + ROW_H / 2, text=label, anchor="w",
                          fill=_MUTED, font=("TkDefaultFont", 8))
        if not self._columns:
            self._status.configure(text="No trial plan")
            c.create_text(LABEL_W + 8, ROW_H * 2.5, anchor="w", fill=_MUTED,
                          text="No trial plan to display.")
            self._sync_bar(1, 1, 1)
            return
        first, last = self._window()
        n = last - first + 1
        col_w = max(1.0, (w - LABEL_W) / max(1, n))
        c.create_rectangle(LABEL_W, 2 * ROW_H, w, 3 * ROW_H, fill=_RIGHT_BG,
                           outline="")
        marks = self._marks
        for k in range(n):
            col = self._columns[first - 1 + k]
            x0 = LABEL_W + k * col_w
            x1 = x0 + col_w
            xm = (x0 + x1) / 2
            if col.trial == self._selected:
                c.create_rectangle(x0, 0, x1, ROW_H * len(ROWS),
                                   fill=_SELECTED_BG, outline="")
            c.create_line(x0, 0, x0, ROW_H * len(ROWS), fill=_GRID)
            # Trial number, filled for the live trial.
            if col.is_current:
                c.create_rectangle(x0 + 1, 1, x1 - 1, ROW_H - 1,
                                   fill=_CURRENT_BG, outline="")
            fg = "#ffffff" if col.is_current else (
                _CORRECTIVE if col.corrective else _INK)
            num = ("\u2022 " if col.trial in marks else "") + str(col.trial)
            c.create_text(xm, ROW_H / 2, text=num, fill=fg,
                          font=("TkDefaultFont", 9, "bold"))
            c.create_text(xm, ROW_H * 1.5, text=col.cue or "\u2013",
                          fill=_INK if col.resolved else _MUTED,
                          font=("TkDefaultFont", 8))
            for lane, side in ((2, "RIGHT"), (3, "LEFT")):
                ym = ROW_H * lane + ROW_H / 2
                rad = min(ROW_H / 2 - 3, col_w / 2 - 3)
                if col.target == side:
                    c.create_oval(xm - rad, ym - rad, xm + rad, ym + rad,
                                  outline=_RING_DONE if col.resolved else _RING_PLANNED,
                                  width=2, dash=() if col.resolved else (3, 2))
                if col.chosen == side:
                    d = max(2.0, rad * 0.55)
                    c.create_oval(xm - d, ym - d, xm + d, ym + d, fill=_INK,
                                  outline="")
            score_fg = {sr.SCORE_CORRECT: _CORRECT, sr.SCORE_ERROR: _ERROR}.get(
                col.score, _MUTED)
            big = col.score in (sr.SCORE_CORRECT, sr.SCORE_ERROR)
            c.create_text(xm, ROW_H * 4.5, text=col.score, fill=score_fg,
                          font=("TkDefaultFont", 11 if big else 7, "bold"))
            y = ROW_H * 5
            if col.probe_band:
                done = col.probe_band == sr.BAND_DONE
                if done:
                    c.create_rectangle(x0 + 1, y, x1, y + ROW_H, fill=_PROBE_FILL,
                                       outline="")
                c.create_line(x0, y + 1, x1, y + 1, fill=_PROBE, width=2,
                              dash=() if done else (4, 3))
            if col.probe_tag:
                c.create_text(xm, y + ROW_H / 2, text=col.probe_tag,
                              fill=_PROBE if col.probe_band else _DRAW,
                              font=("TkDefaultFont", 9, "bold"))
        c.create_line(LABEL_W, ROW_H * len(ROWS), w, ROW_H * len(ROWS), fill=_GRID)
        center = first + n // 2
        if self._center is None:
            self._status.configure(text=f"Following {self._current_trial()}")
        else:
            self._status.configure(text=f"Browsing {first}\u2013{last}")
        self._sync_bar(len(self._columns), center, n)

    def _sync_bar(self, total: int, center: int, n: int) -> None:
        radius = n // 2
        lo, hi = 1 + radius, max(1 + radius, total - radius)
        self._setting_slider = True
        try:
            self._slider.configure(from_=lo, to=hi if hi > lo else lo + 1)
            self._slider.set(center)
        finally:
            self._setting_slider = False
        first, last = (center - radius, center + radius)
        self._prev.state(["disabled"] if first <= 1 else ["!disabled"])
        self._next.state(["disabled"] if last >= total else ["!disabled"])
        following = self._center is None and self._selected is None
        self._current_btn.state(["disabled"] if following else ["!disabled"])
        has_probe = bool(self._state is not None and getattr(
            self._state, "probe_enabled", False))
        self._probe_btn.state(["!disabled"] if has_probe else ["disabled"])
