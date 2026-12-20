"""Choose a T-maze workspace before either application opens (ADR-0343).

The batch files still own process startup, including the broker and profile
checks. This window never imports a rig controller or changes a running app.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import messagebox, ttk

from tmaze import paths
from tmaze.core import tracking_startup
from tmaze.core.records import animals, operators
from tmaze.io import single_instance


@dataclass(frozen=True)
class Workspace:
    name: str
    destination: Path
    scan: Path
    archives: tuple[str, ...]
    # Compare the parsed request on dispatch, never the label (ADR-0347).
    startup: tracking_startup.TrackingStartup | None
    tracking_problem: str

    @property
    def tracking(self) -> str:
        if self.tracking_problem:
            return "Invalid tracking settings"
        return (self.startup.requested_text(full_model=True) if self.startup
                else "No automatic setup")

    def search_text(self) -> str:
        folders = ["Recordings folder" if self.scan == self.destination
                   else f"{self.scan}\nRecordings folder"]
        folders.extend(self.archives)
        return "\n".join(folders)


def workspace(name: str) -> Workspace:
    """Read current settings for review, without adopting a process profile."""
    if not name.isascii() or not name.isalnum() or name not in operators.load_operators():
        raise ValueError("Choose a configured experimenter from operators.json.")
    profile = paths.checked_experimenter_profile(name)
    destination = Path(profile.recordings_base) / "phase3_recordings"
    problem = ""
    try:
        startup = tracking_startup.parse(profile.tracking_startup, name)
    except tracking_startup.TrackingStartupError as exc:
        startup, problem = None, str(exc)
    override = paths.archives_env_override()
    archives = profile.archives if override is None else map(str, override)
    return Workspace(name, destination, Path(profile.scan_primary or destination),
                     tuple(archives), startup, problem)


def launch(selected: Workspace, action: str, layout: str, port: str) -> None:
    """Submit only validated, fixed arguments to the existing Windows launchers."""
    if action not in ("rig", "records", "both") or layout not in ("camera", "classic"):
        raise ValueError("Choose a valid application and layout.")
    if not re.fullmatch(r"COM[0-9]+", port):
        raise ValueError("The rig port must be a COM port, for example COM3.")
    problem = animals.dev_isolation_problem()
    if problem:
        raise ValueError(problem)
    if workspace(selected.name) != selected:
        raise ValueError("Profile changed. Review the updated settings before opening.")
    commands = []
    if action != "records":
        if selected.tracking_problem:
            raise ValueError(selected.tracking_problem)
        if single_instance.unavailable():
            raise ValueError("Experiment Control is open or exclusive control cannot be checked.")
        commands.append(["start_rig.bat", "--profile", selected.name, "--layout", layout, port])
    if action != "rig":
        commands.append(["start_records.bat", "--profile", selected.name])
    for args in commands:
        if not (paths.host_dir() / args[0]).is_file():
            raise ValueError(f"{args[0]} is missing. Check the installation.")
    for index, args in enumerate(commands):
        try:
            # All paths are in cwd; cmd sees only fixed words and checked tokens.
            subprocess.Popen([os.environ["COMSPEC"], "/d", "/c", *args],
                             cwd=paths.host_dir(), creationflags=subprocess.CREATE_NEW_CONSOLE)
        except OSError as exc:
            prior = "The rig launch was already requested. " if index else ""
            raise ValueError(f"{prior}Could not open {args[0]}: {exc}") from exc


class Launcher:
    def __init__(self, root: tk.Tk, port: str):
        self.root, self.port = root, port
        self.selected: Workspace | None = None
        root.title("T-maze")
        root.resizable(False, False)
        body = ttk.Frame(root, padding=22)
        body.grid()
        body.columnconfigure(1, weight=1)
        ttk.Label(body, text="Open T-maze", font=("Segoe UI", 16, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 14))
        ttk.Label(body, text="Experimenter profile").grid(row=1, column=0, sticky="w")
        self.profile = ttk.Combobox(body, state="readonly", width=16)
        self.profile.grid(row=1, column=1, sticky="ew", padx=12)
        self.profile.bind("<<ComboboxSelected>>", self.refresh)
        ttk.Button(body, text="Refresh", command=self.refresh).grid(row=1, column=2)
        self.values = []
        for row, title in enumerate(("Recordings", "Search folders", "Tracking startup"), 2):
            ttk.Label(body, text=title, foreground="#495565").grid(
                row=row, column=0, sticky="nw", pady=7)
            value = ttk.Label(body, wraplength=360, justify="left")
            value.grid(row=row, column=1, columnspan=2, sticky="w", pady=7, padx=(12, 0))
            self.values.append(value)
        ttk.Separator(body).grid(row=5, column=0, columnspan=3, sticky="ew", pady=10)
        ttk.Label(body, text="Rig layout").grid(row=6, column=0, sticky="w")
        options = ttk.Frame(body)
        options.grid(row=6, column=1, columnspan=2, sticky="w")
        self.layout = tk.StringVar(root, "camera")
        for value in ("camera", "classic"):
            ttk.Radiobutton(options, text=value.title(), variable=self.layout,
                            value=value).pack(side="left", padx=10)
        self.status = ttk.Label(body, wraplength=510, justify="left")
        self.status.grid(row=7, column=0, columnspan=3, sticky="w", pady=14)
        actions = ttk.Frame(body)
        actions.grid(row=8, column=0, columnspan=3, sticky="ew")
        self.buttons = {}
        for key, label in (("records", "Records Manager"), ("rig", "Experiment Control"),
                           ("both", "Open both")):
            button = ttk.Button(actions, text=label, command=lambda k=key: self.open(k))
            button.pack(side="left", expand=True, fill="x", padx=3, ipady=4)
            self.buttons[key] = button
        self.refresh()
        self.profile.focus_set()

    def refresh(self, _event=None):
        self.selected = None
        names = operators.load_operators()
        self.profile.configure(values=names)
        for label in self.values:
            label.configure(text="—")
        status = animals.dev_isolation_problem()
        if not status and not names:
            status = "No operators configured. Check operators.json."
        if not status and self.profile.get():
            try:
                w = workspace(self.profile.get())
            except (paths.ExperimenterProfileError, ValueError) as exc:
                status = str(exc)
            else:
                self.selected = w
                self.values[0].configure(text=str(w.destination))
                self.values[1].configure(text=w.search_text())
                self.values[2].configure(text=w.tracking)
                status = w.tracking_problem
                if single_instance.unavailable():
                    status = ("Experiment Control is open or its lock is unavailable. "
                              "Check the rig PC, then Refresh. Records Manager can still open.")
        for key, button in self.buttons.items():
            allowed = self.selected is not None and (key == "records" or not status)
            button.configure(state="normal" if allowed else "disabled")
        self.status.configure(
            text=status or ("Check the folders and tracking request before opening."
                            if self.selected else "Choose the profile that owns the animals."),
            foreground="#982C1A" if status else "#35465A")

    def open(self, action: str):
        if self.selected is None:
            return
        try:
            launch(self.selected, action, self.layout.get(), self.port)
        except (ValueError, paths.ExperimenterProfileError) as exc:
            self.refresh()
            messagebox.showerror("T-maze launch", str(exc), parent=self.root)
            return
        self.root.destroy()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default="COM3", type=str.upper, help="Rig serial port (COM3)")
    args = parser.parse_args(argv)
    root = tk.Tk()
    Launcher(root, args.port)
    root.mainloop()


if __name__ == "__main__":
    main()
