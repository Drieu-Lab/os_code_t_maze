"""Shared read-only comparison and session edit actions (ADR-0293)."""

from tkinter import font, ttk


class PreviewPanel(ttk.Frame):
    def __init__(self, parent, *, edit, undo, reset):
        super().__init__(parent)
        self._shown = None
        self.on_change = None
        self.summary = ttk.Label(self, justify="left", wraplength=635)
        self.summary.pack(fill="x")
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        self._buttons = []
        for title, command in (
                ("Edit this session", edit),
                ("Undo selected", lambda: undo(self._shown, self.table.focus())),
                ("Reset session edits", reset)):
            button = ttk.Button(bar, text=title, command=command)
            button.pack(side="left")
            self._buttons.append(button)
        self.table = ttk.Treeview(self, columns=("usual", "session", "source"),
                                  height=7, selectmode="browse")
        for col, label, width in (("#0", "Setting (* changed)", 275),
                                  ("usual", "Usual", 105), ("session", "This session", 110),
                                  ("source", "Source", 150)):
            self.table.heading(col, text=label)
            self.table.column(col, width=width, minwidth=60, stretch=False)
        self._cell_font = font.Font(root=self, font=ttk.Style(self).lookup("Treeview", "font")
                                    or "TkDefaultFont")
        horizontal = ttk.Scrollbar(self, orient="horizontal", command=self.table.xview)
        horizontal.pack(side="bottom", fill="x")
        scroll = ttk.Scrollbar(self, command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set, xscrollcommand=horizontal.set)
        self.table.pack(fill="both", expand=True)

    def lock(self, locked):
        for button in self._buttons:
            button.configure(state="disabled" if locked else "normal")

    def show(self, preview, summary):
        self.summary.configure(text=summary)
        self._shown = preview
        self.table.delete(*self.table.get_children())
        if self.on_change:
            self.on_change()
        if not preview:
            return

        def cell(row):
            if not row:
                return "—"
            suffix = " (inactive)" if row.get("in_effect") is False else ""
            return str(row["value"]) + suffix

        rows = preview.comparison()
        widths = [275, 105, 110, 150]
        for key in sorted(rows, key=lambda k: rows[k][0] == rows[k][1]):
            before, after = rows[key]
            source = (after or {}).get("source", "—")
            if before and before["source"] != source:
                source = f"{before['source']} → {source}"
            label = ("* " if before != after else "") + key
            values = (cell(before), cell(after), source)
            self.table.insert("", "end", iid=key, text=label, values=values)
            for i, text in enumerate((label, *values)):
                widths[i] = max(widths[i], self._cell_font.measure(text) + (40 if i == 0 else 20))
        for column, width in zip(("#0", "usual", "session", "source"), widths):
            self.table.column(column, width=width, minwidth=width)


def cued_summary(preview):
    """Describe exactly the active stimulus and the *threshold*, not an onset."""
    schedule = preview.schedule
    values = preview.proposed.values()
    cfg, levels = values["config"], values["levels"]
    cue, seq, cap = cfg["cue"], cfg["sequence"], cfg["session_cap"]
    side = "left" if seq["high_tone_is_left"] else "right"
    if cue["stimulus"] == "am_noise":
        sound = (f"AM {cue['am_slow_hz']:g}/{cue['am_fast_hz']:g} Hz · FAST → {side}"
                 f" · gain {levels['noise_gain_pct']}%")
    else:
        tones = []
        for pitch in ("low", "high"):
            hz = seq[pitch + "_tone_hz"]
            level = levels[str(hz)]
            tones.append(f"{hz} Hz (send {level['commanded_hz']} Hz, {level['gain_pct']}%)")
        sound = " / ".join(tones) + f" · HIGH → {side}"
    limit = (f"{cap['max_trials']} normal trials or {cap['max_minutes']:g} min"
             if cap["enabled"] else "no session limit")
    lines = [sound, limit]
    if values.get("label"):
        lines.append("Reward: first valid choice-zone entry via the stem, correct reinforced trials only.")
    if schedule.probe_windows:
        draws = ", ".join(f"{a}–{b}: {t}" for (a, b), t in zip(
            schedule.probe_windows, schedule.state.probe_start_trials, strict=True))
        lines.append(f"Probe threshold ({draws}). Omit on first eligible correct trial "
                     f"at or after threshold, then {seq['probe_blocks']['block_len']} more.")
    if schedule.provisional:
        lines.append("Provisional order: later trials may change.")
    return "\n".join(lines)


def shaping_summary(plan):
    values = plan.values()
    profile = values["config"]["profiles"][plan.procedure]
    limit = profile.get("session_limit") or {}
    sides = [f"{limit[k]} {unit}" for k, unit in
             (("max_minutes", "min"), ("max_rewards", "rewards")) if limit.get(k)]
    lines = [f"{plan.selection.animal} · {plan.procedure} · {values['liquid']} · "
             + (" or ".join(sides) if sides else "no session limit")]
    guide = values.get("guidance")
    if guide:
        setup = f"Intended setup: sprinkles {guide['sprinkles']}"
        if "return_arms" in guide:
            setup += "; return arms " + guide["return_arms"].replace("_", " ")
        lines.append(setup + ". Record actual setup in Notes.")
        if "training_days" in guide:
            lines.append(f"Guidance: {guide['training_days']} training days.")
        if "benchmark_earned" in guide:
            lines.append(f"Benchmark (not a limit): ≥{guide['benchmark_earned']} earned "
                         f"in {guide['benchmark_minutes']} training minutes.")
        lines.append("Earned: first valid frame entering the choice zone via the stem.")
    for rule in profile["rules"]:
        if rule["enabled"] and "first_reward" in rule:
            first = rule["first_reward_on"].replace("_", " ") if rule["first_reward"] else "off"
            lines.append(f"First free reward: {first}; free top-ups: "
                         f"{rule['first_reward_max_topups']}; earned top-ups: {rule['max_topups']}.")
    return "\n".join(lines)
