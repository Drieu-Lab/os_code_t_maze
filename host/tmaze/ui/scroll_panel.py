"""
scroll_panel.py - a vertically scrolling frame for long tool columns.

Experiment Control's Rig view stacks its tools (Solenoid test, reward and lick
counts, training mode, audio cue test) in a column that can be taller than a
1080p screen leaves for it. Inside a ScrollPanel the column keeps its natural
size, gives way first when its parent is short, and shows a scrollbar only
when the content does not fit, so nothing is clipped (docs/decisions/0329).

The panel scrolls with its scrollbar only. Mouse-wheel scrolling is left off on
purpose: the column holds spinboxes and comboboxes (e.g. the solenoid pulse
width) that change value under the wheel, so scrolling past them could alter a
manual reward without the operator noticing.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class ScrollPanel:
    """A frame whose ``inner`` child scrolls vertically when it is too tall.

    Pack or grid ``widget()`` like any frame and build the content inside
    ``inner``. The panel requests the content's size; pack it last in its
    parent so a short window takes height from it before anything else."""

    def __init__(self, parent: tk.Misc) -> None:
        self.frame = ttk.Frame(parent)
        self._canvas = tk.Canvas(self.frame, highlightthickness=0, borderwidth=0,
                                 height=1)
        self._bar = ttk.Scrollbar(self.frame, orient="vertical",
                                  command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=self._bar.set)
        self._canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.inner = ttk.Frame(self._canvas)
        self._window = self._canvas.create_window(0, 0, window=self.inner,
                                                  anchor="nw")
        self._bar_shown = False
        self.inner.bind("<Configure>", self._on_content)
        self._canvas.bind("<Configure>", self._on_view)

    def widget(self) -> tk.Widget:
        return self.frame

    def _on_content(self, _event=None) -> None:
        self._canvas.configure(scrollregion=self._canvas.bbox("all"),
                               width=self.inner.winfo_reqwidth(),
                               height=self.inner.winfo_reqheight())
        self._sync_bar()

    def _on_view(self, event) -> None:
        self._canvas.itemconfigure(self._window, width=event.width)
        self._sync_bar()

    def _sync_bar(self) -> None:
        """Show the scrollbar only while the content is taller than the view."""
        needed = self.inner.winfo_reqheight() > self._canvas.winfo_height()
        if needed and not self._bar_shown:
            self._bar.pack(side=tk.RIGHT, fill=tk.Y, before=self._canvas)
            self._bar_shown = True
        elif not needed and self._bar_shown:
            self._bar.pack_forget()
            self._canvas.yview_moveto(0)
            self._bar_shown = False

    def scroll_to_top(self) -> None:
        self._canvas.yview_moveto(0)
