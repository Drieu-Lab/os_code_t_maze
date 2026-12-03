"""
rig_note_dialog.py - the quick "Rig note..." popup in Experiment Control.

Writes one note to the rig-wide notes log (``tmaze.core.records.rig_log``,
docs/decisions/0235) without leaving the rig: category, operator, rats
(blank = all), an optional backdated start, and the text. Editing, resolving
and reviewing notes happen in the Records Manager's Rig log tab; this popup only
adds. The write itself is ``rig_log.add_and_save`` (strict re-read, save,
change-log lines); the caller is told the new note so it can also put the
moment on the running session's timeline.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, List, Optional

from tmaze.core.records import RecordsFileError, operators, rig_log
from tmaze.core.records.rig_log import RigNote
from tmaze.core.timeutil import now_iso

SOURCE = "experiment_control rig_note"


def open_rig_note_dialog(parent: tk.Misc, *, default_operator: str = "",
                         session_id: Optional[str] = None,
                         on_saved: Optional[Callable[[RigNote], None]] = None,
                         path: Optional[str] = None,
                         changelog_path: Optional[str] = None,
                         categories_path: Optional[str] = None,
                         operator_names: Optional[List[str]] = None
                         ) -> tk.Toplevel:
    """Open the popup and return it. ``session_id`` (the running session, or
    None) is stored on the note; ``on_saved(note)`` runs after a successful
    write."""
    names = operator_names if operator_names is not None \
        else operators.load_operators()
    categories = rig_log.load_categories(categories_path)

    win = tk.Toplevel(parent)
    win.title("Rig note (all rats / the rig)")
    win.transient(parent.winfo_toplevel())

    form = ttk.Frame(win, padding=8)
    form.pack(fill="both", expand=True)
    ttk.Label(form, text="Category").grid(row=0, column=0, sticky="e")
    cat = ttk.Combobox(form, values=categories, state="readonly", width=16)
    cat.grid(row=0, column=1, sticky="w", padx=4, pady=2)
    ttk.Label(form, text="Operator").grid(row=0, column=2, sticky="e")
    op = ttk.Combobox(form, values=names, state="readonly", width=8)
    op.grid(row=0, column=3, sticky="w", padx=4, pady=2)
    if default_operator in names:
        op.set(default_operator)
    ttk.Label(form, text="Rats (blank = all)").grid(row=1, column=0,
                                                    sticky="e")
    rats = ttk.Entry(form, width=18)
    rats.grid(row=1, column=1, sticky="w", padx=4, pady=2)
    ttk.Label(form, text="Applies from (blank = now)").grid(row=1, column=2,
                                                           sticky="e")
    start = ttk.Entry(form, width=18)
    start.grid(row=1, column=3, sticky="w", padx=4, pady=2)
    ttk.Label(form, foreground="#555",
              text="Dates as YYYY-MM-DD or YYYY-MM-DD HH:MM. Review, resolve "
                   "and edit notes in the Records Manager's Rig log tab."
              ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(2, 4))
    text = tk.Text(form, width=60, height=5, wrap="word",
                   font="TkDefaultFont")
    text.grid(row=3, column=0, columnspan=4, sticky="nsew")
    form.columnconfigure(3, weight=1)
    form.rowconfigure(3, weight=1)
    if session_id:
        ttk.Label(form, foreground="#555",
                  text=f"Will also be marked on session {session_id}'s "
                       "notes timeline.").grid(row=4, column=0, columnspan=4,
                                               sticky="w", pady=(4, 0))

    def save() -> None:
        body = text.get("1.0", "end").strip()
        if not cat.get():
            messagebox.showwarning("Not saved", "Choose a category.",
                                   parent=win)
            return
        if not op.get():
            messagebox.showwarning(
                "Not saved", "Choose who is writing the note (Operator). "
                "Names come from host/operators.json.", parent=win)
            return
        if not body:
            messagebox.showwarning("Not saved", "Write the note first.",
                                   parent=win)
            return
        typed = start.get().strip()
        if len(typed) > 10:
            typed = typed.replace(" ", "T", 1)
        try:
            note = rig_log.add_and_save(
                body, category=cat.get(), operator=op.get(), source=SOURCE,
                created_iso=now_iso(timespec="seconds"), path=path,
                changelog_path=changelog_path,
                effective_from=typed or None, animals=rats.get(),
                session_id=session_id)
        except ValueError as e:
            messagebox.showwarning("Not saved", str(e), parent=win)
            return
        except (RecordsFileError, OSError) as e:
            messagebox.showerror("Not saved", str(e), parent=win)
            return
        win.destroy()
        if on_saved is not None:
            on_saved(note)

    btns = ttk.Frame(win, padding=(8, 0, 8, 8))
    btns.pack(fill="x")
    ttk.Button(btns, text="Save", command=save).pack(side="right")
    ttk.Button(btns, text="Cancel", command=win.destroy).pack(side="right",
                                                             padx=(0, 6))
    text.focus_set()
    return win
