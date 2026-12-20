"""Setup -> Valves & cues: routine line flushing and a speaker check
(docs/decisions/0333).

**Flush line (center R2)** opens the task reward valve once for its own
width (default 5000 ms), never the Solenoid test's reward width. Load
sucrose to prime the line or 70% ethanol to clean it. It is locked from
Start to Stop, including Pause, so a flush can never be counted as the
rat's water, and outside a session nothing records it. Each press is one
activation; nothing repeats. A sent command is "commanded", not proof that
liquid flowed.

**Test cues** is the same speaker test as Rig diagnostics and, like it,
stays usable during a session. The full Solenoid test and audio cue test
remain in Rig diagnostics.
"""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from tmaze.core.reward.deliveries import PORT_NAMES
from tmaze.core.reward.reward_calibration import TASK_SOL
from tmaze.ui.tooltips import tip

FLUSH_PORT, FLUSH_SOL = PORT_NAMES.index("center"), TASK_SOL  # ADR-0339
FLUSH_DEFAULT_MS = 5000
FLUSH_MAX_MS = 5000
POLL_MS = 500
LOCKED_TEXT = ("Locked from Start to Stop, including Pause: a flush would "
               "count as the rat's water.")


class ValvesCuesView:
    """``press(port, sol, ms) -> status`` is the Solenoid test's press path
    (status "" = sent); ``build_cues(parent)`` builds the audio cue test;
    ``session()`` returns the Session panel or None; ``open_diagnostics()``
    shows the full controls."""

    def __init__(self, parent: tk.Misc, *, press: Callable[[int, int, int], str],
                 build_cues: Callable[[tk.Misc], None],
                 session: Callable[[], object],
                 open_diagnostics: Optional[Callable[[], None]] = None):
        self.frame = ttk.Frame(parent)
        self._press = press
        self._session = session
        self._after = None
        self._was_locked: Optional[bool] = None

        line = ttk.LabelFrame(self.frame, text="Line (center R2)")
        line.pack(side=tk.TOP, fill=tk.X, padx=6, pady=6)
        ttk.Label(line, text="With the rat out of the maze: load 10% sucrose to "
                             "prime the line, or 70% ethanol to clean it, then "
                             "press Flush once per activation.",
                  wraplength=520, justify="left").grid(
            row=0, column=0, columnspan=4, sticky="w", padx=6, pady=(4, 6))
        ttk.Label(line, text="Width (ms):").grid(row=1, column=0, sticky="e", padx=(6, 4))
        self._width_var = tk.StringVar(value=str(FLUSH_DEFAULT_MS))
        spin = ttk.Spinbox(line, from_=1, to=FLUSH_MAX_MS, increment=100, width=6,
                           textvariable=self._width_var)
        spin.grid(row=1, column=1, sticky="w")
        tip(spin, "valves.flush_width")
        self._flush_btn = ttk.Button(line, text="Flush line (center R2)",
                                     command=self.flush)
        self._flush_btn.grid(row=1, column=2, sticky="w", padx=8, pady=4)
        tip(self._flush_btn, "valves.flush")
        self._status_var = tk.StringVar(value="")
        ttk.Label(line, textvariable=self._status_var, wraplength=520,
                  justify="left").grid(row=2, column=0, columnspan=4, sticky="w",
                                       padx=6, pady=(0, 4))
        self._lock_var = tk.StringVar(value="")
        ttk.Label(line, textvariable=self._lock_var, foreground="#c00000",
                  wraplength=520, justify="left").grid(
            row=3, column=0, columnspan=4, sticky="w", padx=6, pady=(0, 4))

        cues = ttk.Frame(self.frame)
        cues.pack(side=tk.TOP, fill=tk.X, padx=2)
        build_cues(cues)

        if open_diagnostics is not None:
            full = ttk.Button(self.frame, text="Full Solenoid and audio cue tests "
                                               "on Rig view",
                              command=open_diagnostics)
            full.pack(side=tk.TOP, anchor="w", padx=6, pady=6)
            tip(full, "valves.full_controls")
        self._poll()

    # ------------------------------------------------------------ module API
    def widget(self) -> tk.Widget:
        return self.frame

    def apply(self, info) -> None:
        pass

    def close(self) -> None:
        if self._after is not None:
            try:
                self.frame.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    # --------------------------------------------------------------- flush
    def locked(self) -> bool:
        """True from Start to Stop (including Pause and a Stop still finishing)."""
        s = self._session()
        if s is None:
            return False
        try:
            return bool(s.is_active() or s.is_stopping())
        except Exception:
            return True

    def width_ms(self) -> int:
        try:
            ms = int(self._width_var.get().strip())
        except ValueError:
            ms = FLUSH_DEFAULT_MS
        return max(1, min(FLUSH_MAX_MS, ms))

    def flush(self) -> bool:
        """One activation of center R2; True when the command was sent."""
        self._refresh()
        if self.locked():
            self._status_var.set("Not sent: " + LOCKED_TEXT)
            return False
        ms = self.width_ms()
        self._width_var.set(str(ms))
        name = f"R{FLUSH_PORT}{FLUSH_SOL}"
        status = self._press(FLUSH_PORT, FLUSH_SOL, ms)
        # The press path also says "<valve> sent - ..." for a sent press on a
        # valve without a measured calibration, which is normal for a flush.
        if status and not status.startswith(f"{name} sent"):
            self._status_var.set(status)
            return False
        self._status_var.set(
            f"{name} commanded for {ms} ms at {time.strftime('%H:%M:%S')}. "
            "Check that liquid flowed.")
        return True

    def _refresh(self) -> None:
        locked = self.locked()
        try:
            self._flush_btn.state(["disabled" if locked else "!disabled"])
            self._lock_var.set(LOCKED_TEXT if locked else "")
            if self._was_locked is not None and locked != self._was_locked:
                self._status_var.set("")
            self._was_locked = locked
        except tk.TclError:
            pass

    def _poll(self) -> None:
        self._refresh()
        try:
            self._after = self.frame.after(POLL_MS, self._poll)
        except tk.TclError:
            self._after = None
