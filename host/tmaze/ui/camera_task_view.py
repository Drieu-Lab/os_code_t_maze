"""Camera-layout Task overview (ADR-0349). Read the controllers' displayed preview only.

The normal controller widgets stay mounted in Details. A hidden editor still
receives changes, including invalidated previews, and still owns every edit.
"""

import tkinter as tk
from tkinter import ttk

from tmaze.core import runtime_errors
from tmaze.core.reward.reward_calibration import liquid_label
from tmaze.core.rig_config import SOLENOID_PORTS
from tmaze.core.session.session_meta import MODE_FREE, MODE_PHASE3, MODE_RULES
from tmaze.ui.scroll_panel import ScrollPanel


INK = "#203345"
MUTED = "#506579"
ACCENT = "#08675f"
ALERT = "#a23420"
LINE = "#d6e0e6"
PAPER = "#ffffff"
FIELD = "#edf2f5"
TINT = "#e4f3f0"
FACE = "Segoe UI"


def _text(parent, text="", *, size=12, bold=False, color=INK, gap=0, **options):
    """Wrap to the available column, including when status text changes."""
    label = tk.Label(parent, text=text, anchor="w", justify="left", width=1,
                     font=(FACE, size, "bold" if bold else "normal"),
                     foreground=color, background=parent["bg"], **options)
    label.pack(fill="x", pady=(gap, 0))
    label.bind("<Configure>", lambda e: label.configure(wraplength=max(1, e.width - 6)))
    return label


def _line(parent, gap=14):
    tk.Frame(parent, bg=LINE, height=1).pack(fill="x", pady=(gap, 0))


def _row(parent, name, value):
    _line(parent, 10)
    row = tk.Frame(parent, bg=PAPER)
    row.pack(fill="x", pady=(9, 0))
    left, right = tk.Frame(row, bg=PAPER), tk.Frame(row, bg=PAPER)
    for i, (frame, weight) in enumerate(((left, 31), (right, 69))):
        row.columnconfigure(i, weight=weight, uniform="row")
        frame.grid(row=0, column=i, sticky="new")
    _text(left, name, color=MUTED)
    _text(right, value, size=13, bold=True)


def _highlight(parent, title, description):
    band = tk.Frame(parent, bg=TINT, padx=15, pady=12)
    band.pack(fill="x", pady=(14, 4))
    _text(band, title, color=ACCENT, size=15, bold=True)
    _text(band, description, gap=3)


def _reward(parent, rule, liquid):
    port = SOLENOID_PORTS[rule["port"]]
    _row(parent, "Reward", f"{rule['reward_ul']:g} µL  ·  {liquid_label(liquid)}  ·  {port}")
    _row(parent, "Valve pulse", f"{rule['pulse_ms']} ms  ·  {port} R2")


def _shaping(parent, plan, values):
    profile = values["config"]["profiles"][plan.procedure]
    # The prepared settings, not truthiness or the credential's name,
    # distinguish an active zero from an unused default (ADR-0283).
    effective = {row["setting"]: row["value"] for row in values["settings"]
                 if row.get("in_effect", True)}
    guide = values.get("guidance")
    limit = profile.get("session_limit") or {}
    caps = [f"{limit[k]:g} {unit}" for k, unit in
            (("max_minutes", "min"), ("max_rewards", "reward events")) if limit.get(k)]
    rules = [r for r in profile["rules"] if r["enabled"]]
    for rule in rules:
        prefix = f"rules.{rule['id']}."
        if "credential" in rule:
            credit = {"choice_via_stem": "First valid choice-zone entry via the stem",
                      "choice": "Entry into either choice arm",
                      "clean_loop": "Stem out and matching return arm"}
            when = {"credential": "at qualification", "well_arrival": "on well arrival"}
            if guide:
                _highlight(parent, "Either choice earns a reward",
                           "First valid entry into the left or right choice zone after a stem trip.")
            else:
                _highlight(parent, credit.get(rule["credential"], rule["credential"]),
                           "Reward " + when.get(rule["prime_on"], rule["prime_on"].replace("_", " ")))
            probability = effective.get(prefix + "nonstem_reward_prob")
            if probability is not None:
                _row(parent, "Without stem", f"{100 * probability:g}% reward probability")
            if effective.get(prefix + "debias.mode"):
                _row(parent, "Side bias", "Correction enabled · see settings")
        else:
            _row(parent, "Rule", rule["template"].replace("_", " "))
        _reward(parent, rule, values["liquid"])
        if "first_reward" in rule:
            free = rule["first_reward_on"].replace("_", " ")
            _row(parent, "Free reward", f"Once · first eligible {free}" if rule["first_reward"] else "Off")
            free_topups = effective.get(prefix + "first_reward_max_topups", "Off")
            _row(parent, "Lick top-ups", f"After free: {free_topups}   ·   "
                 f"After earned: {rule['max_topups']} per visit")
    if not rules:
        _text(parent, "No enabled rewards", color=ALERT, gap=12)
    _row(parent, "Training limit", " or ".join(caps) or "None")
    if guide:
        setup = "Sprinkles " + guide["sprinkles"]
        if "return_arms" in guide:
            setup += " · return arms " + guide["return_arms"].replace("_", " ")
        _row(parent, "Maze setup", setup)
        if "training_days" in guide:
            _row(parent, "Guidance", f"{guide['training_days']} training days")
        if "benchmark_earned" in guide:
            _row(parent, "Benchmark only", f"≥{guide['benchmark_earned']} earned in "
                 f"{guide['benchmark_minutes']} training minutes")
        _text(parent, "Record the actual setup in Notes.", color=MUTED, gap=11)


def _cued(parent, schedule, values):
    cfg = values["config"]
    cue, seq, cap = cfg["cue"], cfg["sequence"], cfg["session_cap"]
    if cue["stimulus"] == "am_noise":
        low = f"{cue['am_slow_hz']:g} Hz AM"
        high = f"{cue['am_fast_hz']:g} Hz AM"
    else:
        low, high = (f"{seq[p + '_tone_hz']:g} Hz tone" for p in ("low", "high"))
    left, right = (high, low) if seq["high_tone_is_left"] else (low, high)
    _highlight(parent, f"←  Left: {left}       Right: {right}  →",
               "Choice cue in the central stem" if cue["choice_enabled"] else "Choice cue off")
    if values.get("label"):
        _row(parent, "Earned on", "First valid choice via the stem · correct reinforced trials only")
    _reward(parent, cfg["reward"], values["liquid"])
    _row(parent, "Lick top-ups", str(cfg["reward"]["max_topups"] or "Off"))
    _row(parent, "Training limit", f"{cap['max_minutes']:g} min or {cap['max_trials']} normal trials"
         if cap["enabled"] else "None")
    if schedule.probe_windows:
        draws = ", ".join(f"{t} (window {a}–{b})" for (a, b), t in zip(
            schedule.probe_windows, schedule.state.probe_start_trials, strict=True))
        _row(parent, "Probe threshold", draws)
        _text(parent, "Omit reward on the first eligible correct choice at or after the threshold, "
              f"then on the next {seq['probe_blocks']['block_len']} trials. Probe trials do not "
              "count toward the normal trial limit.", gap=10)
    elif seq["probe_blocks"]["enabled"]:
        _row(parent, "Probe", "Enabled, but no windows configured")
    else:
        _row(parent, "Probe", "Off")
    if schedule.provisional:
        _text(parent, "Provisional order · later trials may change.", color=MUTED, gap=8)


def _changes(parent, shown):
    names = {"sequence.probe_blocks.enabled": "Probe", "session_cap.enabled": "Training limit",
             "max_minutes": "Training time", "max_rewards": "Reward events", "max_trials": "Normal trials",
             "reward_ul": "Reward (µL)", "pulse_ms": "Valve pulse (ms)"}

    def display(row, field):
        # Removing the only shaping limit drops BOTH rows, including the
        # companion limit that was already None. Don't invent a second edit.
        if not row or row["value"] is None:
            return "None"
        value = row["value"]
        if isinstance(value, bool):
            text = "On" if value else "Off"
        elif field == "max_minutes":
            text = f"{value:g} min"
        else:
            text = str(value)
        return text if row.get("in_effect", True) else text + " (inactive)"

    _text(parent, "This session only · changes from usual", bold=True, color=ALERT, gap=12)
    for key, (before, after) in sorted(shown.comparison().items()):
        if (before or {}).get("value") == (after or {}).get("value"):
            continue
        field = key.split(".")[-1]
        label = names.get(key, names.get(field, field.replace("_", " ").capitalize()))
        _text(parent, f"{label}: {display(before, field)} → {display(after, field)}",
              color=ALERT)


class CameraTask:
    """Alternate geometry around the single Task selector and live controller panels."""

    def __init__(self, task, open_rig):
        self.task = task
        style = ttk.Style(task.frame)
        style.configure("Task.TFrame", background=FIELD)
        style.configure("Paper.Task.TFrame", background=PAPER)
        style.configure("Task.TButton", font=(FACE, 11), padding=(10, 6))
        style.configure("Task.TCheckbutton", font=(FACE, 12), background=PAPER)
        style.configure("Task.TLabelframe.Label", font=(FACE, 12, "bold"), foreground=INK)
        style.configure("Task.TCombobox", padding=(6, 7))
        style.configure("Task.TEntry", padding=(6, 7))
        self.scroll = ScrollPanel(task.frame)
        self.scroll.widget().pack(fill="both", expand=True)
        root = self.scroll.inner
        root.configure(style="Task.TFrame")
        self.scroll._canvas.configure(bg=FIELD)
        self.cards = tk.Frame(root, bg=FIELD)
        self.cards.pack(fill="x", padx=12, pady=18)
        self.columns = []
        for i, (title, weight) in enumerate((("Prepare a session", 27), ("This session", 46),
                                              ("Before Start", 27))):
            self.cards.columnconfigure(i, weight=weight, uniform="cards")
            card = tk.Frame(self.cards, bg=PAPER, highlightthickness=1,
                            highlightbackground=LINE, padx=22, pady=20)
            card.grid(row=0, column=i, padx=8, sticky="nsew")
            _text(card, title, size=17, bold=True)
            self.columns.append(card)
        self.prepare, center, checks = self.columns
        self.cards.bind("<Configure>", self._fit)
        self._narrow = False
        self._compact = False
        self.summary = tk.Frame(center, bg=PAPER)
        self.summary.pack(fill="x")
        self.actions = tk.Frame(center, bg=PAPER)
        self.probe = ttk.Frame(self.prepare)
        self.dummy = ttk.Frame(self.prepare)
        self.trials = ttk.Frame(root)
        self.routine = tk.Frame(root, bg=PAPER, padx=22, pady=16,
                                highlightthickness=1, highlightbackground=LINE)
        for i, (title, note) in enumerate((
                ("Before placement", "Start in Rig view before placing the animal on the maze. "
                 "Check that recording has started."),
                ("Training time", "The clock starts at Start. Pauses do not count. "
                 "A training limit ends the task, not the recording."),
                ("After removal", "Use Stop in Rig view after taking the animal off the maze. "
                 "Check the session result before preparing the next animal."))):
            block = tk.Frame(self.routine, bg=PAPER)
            self.routine.columnconfigure(i, weight=1, uniform="routine")
            block.grid(row=0, column=i, sticky="new", padx=10)
            _text(block, title, size=13, bold=True, color=ACCENT)
            _text(block, note, gap=6)
        self.back = ttk.Frame(root)
        ttk.Button(self.back, text="‹  Back to session", style="Task.TButton",
                   command=self._back_to_session).pack(side="left")
        self.recovery = ttk.Label(self.back, foreground=ALERT, wraplength=750,
                                  text="Controller not released. Keep the rat off the maze, "
                                  "confirm silence and use Quit rig before training.")
        self.details = ttk.Frame(root)
        _text(checks, "Last reported board mode", bold=True, gap=18)
        self.mode = _text(checks, "Mode: (unknown)", size=14, bold=True, gap=4, color=ALERT)
        self.free = ttk.Button(checks, text="Switch to Free Roam…", style="Task.TButton",
                               state="disabled")
        self.free.pack(anchor="w", pady=(10, 0))
        self.mode_note = _text(checks, color=MUTED, gap=9)
        _line(checks)
        _text(checks, "Reward liquids", bold=True, gap=12)
        self.liquids = tk.Frame(checks, bg=PAPER)
        self.liquids.pack(fill="x", pady=(5, 0))
        self.warnings = tk.Frame(checks, bg=PAPER)
        self.warnings.pack(fill="x")
        _line(checks)
        self.next_step = _text(checks, gap=13)
        # Native Windows ttk buttons ignore background colours.
        self.open_rig = tk.Button(checks, text="Open Rig view  →", command=open_rig,
                                  font=(FACE, 13, "bold"), bg=ACCENT, fg=PAPER,
                                  activebackground="#064e48", activeforeground=PAPER,
                                  relief="flat", cursor="hand2", padx=14, pady=7)
        self.open_rig.pack(anchor="w", pady=(12, 0))
        self._panel = None
        self._locked = None  # First Rig mode poll supplies the actual lock.
        self._live = None
        self._cue_warning = None

    def _fit(self, event):
        narrow = event.width < 1120
        compact = not narrow and event.width < 1500
        if compact != self._compact:
            self._compact = compact
            self.task._selector.configure(font=(FACE, 11 if compact else 12))
        if narrow != self._narrow:
            self._narrow = narrow
            for i, card in enumerate(self.columns):
                if narrow:
                    card.grid(row=i, column=0, columnspan=3, pady=5)
                else:
                    card.grid(row=0, column=i, columnspan=1, pady=0)

    def bind_controls(self):
        task, left = self.task, self.prepare
        _text(left, f"Experimenter profile: {task._profile or 'None'}", color=MUTED, gap=6)
        _text(left, "Animal ID", bold=True, gap=20)
        task._animal_box.configure(font=(FACE, 14, "bold"), style="Task.TCombobox" if task._profile
                                   else "Task.TEntry")
        task._animal_box.pack(fill="x", pady=(5, 0))
        if task._profile:
            task._roster_status.configure(background=PAPER, font=(FACE, 11), width=1)
            task._roster_status.bind("<Configure>", lambda e: task._roster_status.configure(
                wraplength=max(1, e.width - 6)))
        self.hint = _text(left, color=MUTED, size=11)
        self.procedure_label = _text(left, "Procedure for this session", bold=True, gap=14)
        task._selector.configure(font=(FACE, 12), style="Task.TCombobox", width=25)
        task._selector.pack(fill="x", pady=(5, 0))
        _text(left, "Choose again after Stop or a change of animal, even for a repeat session.",
              color=MUTED, gap=10)
        self.tools = tk.Frame(left, bg=PAPER)
        for child in (task.rules, task.phase3):
            panel = getattr(child, "_panel", None)
            if panel:
                panel.on_change = lambda p=panel: self._refresh(p)
        self.identity()
        self.roster_status()

    def roster_status(self):
        if self.task._profile:
            status = self.task._roster_status
            if status["text"]:
                status.pack(fill="x", pady=(4, 0), before=self.procedure_label)
            else:
                status.pack_forget()

    def identity(self):
        animal = self.task.animal_id().strip()
        if animal and animal != "000":
            self.hint.pack_forget()
        else:
            action = "Select" if self.task._profile else "Enter"
            self.hint.configure(text="000 is for dry runs only." if animal else
                                f"{action} an animal ID first. Use 000 only for a dry run.")
            self.hint.pack(fill="x", before=self.procedure_label)

    def bind_mode(self, mode_var, free_readouts, request_free):
        def reported(*_):
            free = mode_var.get() in free_readouts
            self.mode.configure(foreground=ACCENT if free else ALERT)
            self.free.configure(text="Restart Free Roam…" if free else "Switch to Free Roam…")
            self.mode_note.configure(text=(
                "Free Roam is already selected. Restarting resets the board clock."
                if free else "Wait for the board to report Free Roam before training. "
                "Switching does not start a recording."))

        self.mode.configure(textvariable=mode_var)
        self.free.configure(command=request_free)
        token = mode_var.trace_add("write", reported)
        self.mode.bind("<Destroy>", lambda _: mode_var.trace_remove("write", token))
        reported()

    def bind_liquids(self, readout):
        readout.frame.configure(style="Paper.Task.TFrame")
        readout.button.pack_forget()
        readout.label.pack_forget()
        readout.label.configure(font=(FACE, 12), background=PAPER, justify="left", width=1)
        readout.label.bind("<Configure>", lambda e: readout.label.configure(
            wraplength=max(1, e.width - 6)))
        readout.label.pack(fill="x")
        readout.button.configure(style="Task.TButton", text="Declare liquids…", width=18)
        readout.button.pack(anchor="w", pady=(10, 0))
        self._liquid_visibility()

    def _liquid_visibility(self):
        # A shared draft is not the last session preview. No procedure is
        # not the same thing as manual-only Free recording.
        readout = self.task.liquids
        if readout:
            if self.task.choice() and not self._editing_shared():
                readout.label.pack(fill="x", before=readout.button)
            else:
                readout.label.pack_forget()

    def _editing_shared(self):
        choice = self.task.choice()
        if not choice or choice[0] == MODE_FREE:
            return False
        child = self.task.phase3 if choice[0] == MODE_PHASE3 else self.task.rules
        return getattr(child, "_editing", None) == "shared"

    def lock(self, locked):
        task = self.task
        if locked != self._locked:
            self._locked = locked
            self.free.configure(state="disabled" if locked else "normal")
            task._animal_box.configure(state="disabled" if locked else
                                       "readonly" if task._profile else "normal")
            task._selector.configure(state="disabled" if locked else "readonly")
            self.next_step.configure(text=(
                "Session open · settings locked until Stop. Use Rig view for session controls."
                if locked else "Check the maze, camera and actual liquid flow. "
                "Review warnings and start only in Rig view."))
        if self._live:
            if locked:
                self._live.pack(fill="x", pady=(8, 0))
            else:
                self._live.pack_forget()
        if self._panel:
            for mirror, original in zip(self.actions.winfo_children(), self._action_sources):
                mirror.configure(state="disabled" if locked else original.cget("state"))

    def _advanced(self):
        self.cards.pack_forget()
        self.trials.pack_forget()
        self.routine.pack_forget()
        self.back.pack(fill="x", padx=12, pady=10)
        self.details.pack(fill="both", expand=True, padx=10)
        self.scroll.scroll_to_top()

    def _back_to_session(self):
        # A final keystroke can precede the cued controller's next Tk poll.
        # Let its existing refresh consume the edit before showing the plan.
        cued = self.task.phase3
        if self._panel and cued and self._panel is cued._panel and cued._dirty:
            cued._refresh_preview()
        self.display()

    def display(self, *, recovery=False):
        """Switch the visible page, never the controller or its preparation."""
        self.scroll.scroll_to_top()
        self._panel = None
        self._live = None
        self._cue_warning = None
        if recovery or (not self.task.choice() and self.task._current_label):
            self.recovery.pack(side="left", padx=10)
            self._advanced()
            return
        self.recovery.pack_forget()
        self.back.pack_forget()
        self.details.pack_forget()
        self.cards.pack(fill="x", padx=12, pady=18)
        for frame in (self.probe, self.dummy, self.trials, self.routine, self.tools, self.actions):
            frame.pack_forget()
        for frame in (self.summary, self.warnings, self.tools, self.actions):
            for widget in frame.winfo_children():
                widget.destroy()
        self._liquid_visibility()
        choice = self.task.choice()
        if not choice or choice[0] == MODE_RULES:
            self.routine.pack(fill="x", padx=20, pady=(0, 14))
        if not choice:
            _highlight(self.summary, "Choose a procedure", "Use the procedure list under Prepare a session.")
            for title, note in (
                    ("Shaping", "Movement through the maze earns rewards. Check the return arms, "
                     "free reward and lick top-ups for the selected phase."),
                    ("Cued", "Check which sound means left and which means right. "
                     "Review the probe threshold and planned trials."),
                    ("Free recording", "Observe without automatic cues, scoring or rewards. "
                     "This is a procedure, separate from the board’s Free Roam mode.")):
                _line(self.summary)
                _text(self.summary, title, bold=True, size=14, gap=13)
                _text(self.summary, note, gap=4)
            _text(self.summary, "Start is disabled until you choose.", color=MUTED, gap=22)
            return
        if choice[0] == MODE_FREE:
            animal = self.task.animal_id().strip() or "No animal selected"
            _highlight(self.summary, f"{animal}  ·  Free recording",
                       "Observe behavior without an automated task.")
            for key, value in (("Board mode", "Free Roam required"), ("Cues and scoring", "None"),
                               ("Rewards", "Manual only · Solenoid test in Rig view"),
                               ("Training limit", "None · use Stop to end recording"),
                               ("Video", "Check the recording setting in Rig view")):
                _row(self.summary, key, value)
            return
        cued = choice[0] == MODE_PHASE3
        child = self.task.phase3 if cued else self.task.rules
        self._panel = getattr(child, "_panel", None)
        if not self._panel:
            self._advanced()
            return
        if cued:
            if self.task.animal_id().strip() == "000":
                self.dummy.pack(anchor="w", pady=(10, 0))
            self._cue_warning = _text(self.warnings, color=ALERT)
        else:
            _text(self.warnings, textvariable=child._gate_var, color=ALERT)
        self._live = tk.Frame(self.warnings, bg=PAPER)
        _text(self._live, textvariable=child._status_var, size=11)
        if not cued:
            _text(self._live, textvariable=child._log_status, size=11)
        self.tools.pack(fill="x")
        _line(self.tools, 22)
        _text(self.tools, "Details", bold=True, gap=15)
        ttk.Button(self.tools, text="Settings & sources…", style="Task.TButton",
                   command=self._advanced).pack(anchor="w", pady=(8, 0))
        _text(self.tools, "Comparison, sequence seed and shared edits." if cued else
              "Comparison, shared rules, camera and scale.", color=MUTED, size=11, gap=7)
        self.actions.pack(fill="x", pady=(15, 0))
        self._refresh(self._panel)

    def _refresh(self, panel):
        if panel is not self._panel:
            return
        # A display failure must not propagate into preparation or leave the
        # previous animal's plan on screen.
        self._action_sources = []
        self.trials.pack_forget()
        self.probe.pack_forget()
        if self._cue_warning:
            self._cue_warning.configure(textvariable="", text="")
        self._liquid_visibility()
        for frame in (self.summary, self.actions):
            for widget in frame.winfo_children():
                widget.destroy()
        try:
            self._render(panel)
            if self._locked is not None:
                self.lock(self._locked)
        except Exception as exc:
            _text(self.summary, "Preview unavailable. Check Settings & sources.", color=ALERT)
            runtime_errors.report("task_overview", exc)

    def _render(self, panel):
        shown = panel._shown
        if shown:
            selection = shown.proposed.selection
            if (self.task.choice() != (selection.task, selection.phase)
                    or selection.animal != self.task._choice_animal):
                _text(self.summary, "Selection changed. Choose the procedure again.", color=ALERT)
                return
        if not shown:
            _text(self.summary, self.task._selector_var.get(), size=15, bold=True, gap=15)
            _text(self.summary, panel.summary["text"], color=ALERT, gap=12)
            if self._editing_shared():
                _text(self.summary, "Shared draft · not a session preview. "
                      "Return to Settings & sources to finish or cancel the shared edit.", gap=10)
                return
        else:
            plan = shown.proposed
            values = plan.values()
            title = values.get("label") or self.task._selector_var.get()
            _text(self.summary, f"{plan.selection.animal}  ·  {title}", size=16, bold=True, gap=9)
            if plan.selection.task == MODE_RULES:
                _shaping(self.summary, plan, values)
            else:
                _cued(self.summary, shown.schedule, values)
                self._cue_warning.configure(textvariable=self.task.phase3._reward_incorrect_warn_var)
                self.probe.pack(anchor="w", pady=(12, 0), before=self.tools)
                if self.cards.winfo_manager():
                    self.trials.pack(fill="x", padx=18, pady=(0, 12))
            if values["edits"]:
                _changes(self.summary, shown)
            else:
                _text(self.summary, "Usual settings · no session edits", color=MUTED, gap=11)
        edit, _, reset = panel._buttons

        def open_editor():
            self._advanced()
            edit.invoke()

        if shown:
            self._action_sources.append(edit)
            ttk.Button(self.actions, text="Edit this session", style="Task.TButton",
                       command=open_editor).pack(side="left")
        if not shown or values["edits"]:
            self._action_sources.append(reset)
            ttk.Button(self.actions, text="Reset session edits", style="Task.TButton",
                       command=reset.invoke).pack(side="left", padx=6)
