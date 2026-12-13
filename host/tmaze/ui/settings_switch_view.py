"""
settings_switch_view.py - the "Settings from: Files / Tab" radio buttons a
task tab packs into its Arm row (Tk shell over core/session/settings_switch).

The rules for when the switch resets, locks and freezes live in the pure core;
this only draws the two buttons and reads them (docs/decisions/0279).
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, List, Optional, Tuple

from tmaze.core.session.settings_switch import FILES, TAB, position_of

try:
    from tmaze.ui.tooltips import tip
except Exception:  # pragma: no cover
    def tip(*_a, **_k):  # type: ignore
        return None


def build_switch(parent, *, command: Callable[[], None],
                 tip_key: str) -> Tuple[tk.StringVar, List[ttk.Radiobutton]]:
    """Pack "Settings from:" and the Files / Tab buttons into ``parent``
    (left to right), starting on Files; ``command`` runs when one is
    clicked. Returns the buttons' variable and the two buttons, which the
    tab greys out while locked."""
    ttk.Label(parent, text="    Settings from:").pack(side=tk.LEFT)
    var = tk.StringVar(value=FILES)
    radios = []
    for value, text in ((FILES, "Files"), (TAB, "Tab")):
        rb = ttk.Radiobutton(parent, text=text, value=value, variable=var,
                             command=command)
        rb.pack(side=tk.LEFT, padx=(4, 0))
        tip(rb, tip_key)
        radios.append(rb)
    return var, radios


def read_position(var: Optional[tk.Variable]) -> str:
    """The switch as it stands, "files" or "tab"; Files while the buttons
    are not built yet or Tk cannot read them."""
    if var is None:
        return FILES
    try:
        return position_of(var.get())
    except tk.TclError:
        return FILES
