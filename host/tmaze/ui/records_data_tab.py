"""records_data_tab.py - the Records Manager's Data management tab.

The operations that used to crowd the toolbar, grouped with what each one
does and does not do (docs/design/records-manager.md, Data management). Every
button calls the Records Manager's existing handler, so the busy guards,
worker queues, overwrite warnings, profile locks and the rig-use interlock are
unchanged. Showing this tab runs nothing; job state and pending work are shown
in the window header, outside the tab.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Dict, List


class DataManagementTab:
    """Build the tab into ``notebook``. ``commands`` maps each action name
    below to its handler; ``rec_root_var`` shows the session search folders;
    ``roots_locked`` disables the folder controls under a profile."""

    ACTIONS = ("align", "generate", "integrity", "reload", "import", "commit",
               "pick_recordings", "archives", "open_workbook",
               "open_records", "run_dlc", "stop_dlc")

    def __init__(self, notebook: ttk.Notebook,
                 commands: Dict[str, Callable[[], None]],
                 rec_root_var: tk.StringVar, roots_locked: bool,
                 profile_text: str, dlc_var: tk.StringVar,
                 git_var: tk.StringVar) -> None:
        missing = [a for a in self.ACTIONS if a not in commands]
        if missing:
            raise ValueError(f"no handler for {missing}")
        self.frame = ttk.Frame(notebook, padding=10)
        notebook.add(self.frame, text="Data management")
        self.buttons: Dict[str, ttk.Button] = {}
        grid = ttk.Frame(self.frame)
        grid.pack(side="top", fill="both", expand=True)
        for col in range(3):
            grid.columnconfigure(col, weight=1, uniform="col")

        reports = self._group(grid, 0, "Reports and checks")
        self._action(reports, "align", "Align video and rig clocks\u2026", commands,
                     "Processes eligible recordings without a fit. Writes timing "
                     "files and updates recording metadata. A recording with no "
                     "video is reported separately from a failed fit. Copies "
                     "nothing.")
        self._action(reports, "generate", "Update session list & reports", commands,
                     "Rebuilds the session list and the Excel workbooks from the "
                     "recordings and the saved records. Align clocks first. Warns "
                     "before overwriting unimported workbook edits or listing "
                     "fewer sessions than before.")
        self._action(reports, "integrity", "Check for record inconsistencies",
                     commands,
                     "Checks the loaded records for missing or conflicting "
                     "entries. Does not verify recording files or copies. "
                     "Dismissing a finding does not repair it.")
        self._action(reports, "reload", "Reload saved records", commands,
                     "Reads saved files without rebuilding the list. If a job "
                     "finishes while you have drafts, finish editing, then "
                     "reload. Asks before discarding edits.")
        self._action(reports, "import", "Import workbook edits\u2026", commands,
                     "Applies edits made in the Excel workbooks to the saved "
                     "records, under the Editing as initials.")

        shared = self._group(grid, 1, "Shared records and recording storage")
        self._action(shared, "commit", "Review & commit records\u2026", commands,
                     "Creates a local Git history entry for the shared record "
                     "files. It may include other editors' saved changes. Does "
                     "not push and does not include session recordings.")
        ttk.Label(shared, textvariable=git_var, foreground="#555",
                  wraplength=360, justify="left").pack(side="top", anchor="w",
                                                       pady=(0, 8))
        ttk.Label(shared, text="Session search folders",
                  font=("Segoe UI", 9, "bold")).pack(side="top", anchor="w")
        ttk.Label(shared, text=profile_text, foreground="#555", wraplength=360,
                  justify="left").pack(side="top", anchor="w")
        ttk.Label(shared, textvariable=rec_root_var, wraplength=360,
                  justify="left").pack(side="top", anchor="w", pady=(2, 4))
        row = ttk.Frame(shared)
        row.pack(side="top", anchor="w")
        state = "disabled" if roots_locked else "normal"
        self.buttons["pick_recordings"] = ttk.Button(
            row, text="Change folder\u2026", state=state,
            command=commands["pick_recordings"])
        self.buttons["pick_recordings"].pack(side="left")
        self.buttons["archives"] = ttk.Button(
            row, text="Additional recording folders\u2026", state=state,
            command=commands["archives"])
        self.buttons["archives"].pack(side="left", padx=(6, 0))
        ttk.Label(shared, foreground="#555", wraplength=360, justify="left", text=(
            "Recordings are read from these folders. Adding a folder does not "
            "transfer or back up files, and a folder on Z: alone does not "
            "confirm a complete copy.")).pack(side="top", anchor="w", pady=(2, 8))
        row = ttk.Frame(shared)
        row.pack(side="top", anchor="w")
        self.buttons["open_workbook"] = ttk.Button(
            row, text="Open daily workbook", command=commands["open_workbook"])
        self.buttons["open_workbook"].pack(side="left")
        self.buttons["open_records"] = ttk.Button(
            row, text="Open animal records folder",
            command=commands["open_records"])
        self.buttons["open_records"].pack(side="left", padx=(6, 0))

        tracking = self._group(grid, 2, "Offline tracking (DeepLabCut)")
        ttk.Label(tracking, textvariable=dlc_var, wraplength=360,
                  justify="left").pack(side="top", anchor="w", pady=(0, 6))
        self._action(tracking, "run_dlc", "Run offline tracking\u2026", commands,
                     "Choose sessions for DeepLabCut. Runs for hours as its own "
                     "process. Refused while Experiment Control is open. To "
                     "track particular sessions, select them on the Sessions "
                     "tab.")
        self._action(tracking, "stop_dlc", "Stop offline tracking", commands,
                     "Stops the tracking run after asking.")
        ttk.Label(self.frame, foreground="#555", wraplength=1100, justify="left",
                  text=("Nothing here runs when the tab is opened. Progress, "
                        "failures and pending work stay in the header above "
                        "while you use other tabs. Copying recordings, local "
                        "deletion and pushing records are not done from this "
                        "window.")).pack(side="bottom", anchor="w", pady=(8, 0))

    @staticmethod
    def _group(parent, col: int, title: str) -> ttk.LabelFrame:
        box = ttk.LabelFrame(parent, text=title, padding=10)
        box.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 8, 0))
        return box

    def _action(self, parent, name: str, text: str,
                commands: Dict[str, Callable[[], None]], hint: str) -> None:
        button = ttk.Button(parent, text=text, command=commands[name])
        button.pack(side="top", anchor="w")
        ttk.Label(parent, text=hint, foreground="#555", wraplength=360,
                  justify="left").pack(side="top", anchor="w", pady=(1, 8))
        self.buttons[name] = button

    def job_buttons(self) -> List[ttk.Button]:
        """The buttons locked while a build runs (Reload stays live)."""
        return [self.buttons[n] for n in ("generate", "import", "integrity",
                                          "align", "commit")]
