"""records_daily_tab.py - the Records Manager's Daily entry tab (thin shell).

The form edits one ``daily_log.csv`` record, one animal and one date
(docs/decisions/0337). Every way of choosing a record - the animal list,
today's animal buttons, the record date box and its day buttons, a history
row or a missing-day row - goes through :meth:`_request_daily_key`, which
loads the saved values, or starts a new record only once no saved row
exists. The form remembers the values it was loaded with; what differs from
them is the draft. Saving lays only the changed fields over the record as it
is on disk at that moment and refuses a field another editor changed
differently (``daily_entry.merge_onto_current``). Replacing or clearing a
saved value is shown, old and new, before anything is written.

Beside the form, the selected day's saved water is read from the recordings
folders and the saved daily record through ``today_water.today``, the same
account as the Stop line. History rows use the same calculation
(``daily_water.day_water``) on the session list, and a date the list is
known to be missing sessions for shows no figure (docs/decisions/0337).

A mixin of :class:`tmaze.ui.records_manager.RecordsManager`, whose data
(``daily_rows``, ``roster``...), profile checks, change log and status line it
uses. The decisions live in the pure cores ``daily_entry``, ``daily_log``,
``daily_water`` and ``dashboard``.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Dict, List, Optional, Tuple

from tmaze.core.records import (
    RecordsFileError,
    animals,
    daily_entry,
    daily_log,
    daily_water,
    dashboard,
    file_mtime,
    records_changelog,
    today_water,
)
from tmaze.core.records.write_guard import records_write
from tmaze.ui.scroll_panel import ScrollPanel

# Field names as the operator sees them (docs/design/records-manager.md).
FIELD_LABELS = {
    "weight_g": "Weight (g)",
    "baseline_g": "Baseline weight (g)",
    "water_on": "Ad-lib access began",
    "water_off": "Ad-lib access ended",
    "bottle_water_ml": "Main supply (mL)",
    "supp_water": "Older supplement note",
    "notes": "Daily notes",
    "water_regime": "Water schedule",
    "water_method": "Water method",
    "supp_water_ml": "Task supplement (mL)",
    "supp_access_min": "Timed supplement (min)",
}

# Display label -> stored token. A blank saved schedule means restricted.
SCHEDULE_CHOICES = (("Restricted", ""), ("Ad lib", daily_log.REGIME_AD_LIB))
METHOD_CHOICES = (("Not recorded", ""),
                  ("Task earned", daily_log.METHOD_TASK_EARNED),
                  ("Measured tube", daily_log.METHOD_MEASURED_BOTTLE),
                  ("Timed access", daily_log.METHOD_TIMED_ACCESS))

# The fields whose edits change the day's water account.
WATER_FIELDS = ("bottle_water_ml", "supp_water_ml", "supp_access_min",
                "water_on", "water_off", "water_method", "supp_water")

_ALL = "All animals"

# How many days back (ending today) the history marks days with no record,
# for one selected animal. Saved rows are always all listed.
MISSING_LOOKBACK_DAYS = 14

# History columns: (id, heading, width, anchor).
HISTORY_COLUMNS = (
    ("date", "Date", 88, "center"),
    ("day", "Day", 40, "center"),
    ("animal_id", "Animal", 62, "center"),
    ("status", "Daily record", 140, "w"),
    ("weight_g", "Weight (g)", 70, "center"),
    ("wt_delta", "Change (g)", 70, "center"),
    ("pct_baseline", "% of baseline", 84, "center"),
    ("total_ml", "Total water (mL)", 110, "center"),
    ("supp_water_ml", "Task suppl. (mL)", 98, "center"),
    ("bottle_water_ml", "Main supply (mL)", 100, "center"),
    ("supp_access_min", "Timed suppl. (min)", 118, "center"),
    ("task_ml", "Task rewards (mL, est.)", 132, "center"),
    ("manual_ml", "Manual rewards (mL, est.)", 146, "center"),
    ("baseline_g", "Baseline (g)", 76, "center"),
    ("water_method", "Method", 96, "w"),
    ("water_on", "Ad lib began", 80, "center"),
    ("water_off", "Ad lib ended", 80, "center"),
    ("supp_water", "Older suppl. note", 110, "w"),
    ("notes", "Daily notes", 260, "w"),
)

HISTORY_TIPS = {
    "status": "No daily record, Weight not recorded, or the day's water "
              "schedule (Restricted or Ad lib) when the day is weighed.",
    "wt_delta": "Compared with the previous recorded weight, not "
                "necessarily yesterday's.",
    "pct_baseline": "Weight / baseline weight. Red below "
                    f"{dashboard.THRESHOLD_LABEL} (RA26A102).",
    "total_ml": "Both reward estimates plus the saved home-cage amounts, as "
                "counted for the daily total. 'partial' = some amounts are "
                "unknown; 'list behind' = the session list is missing "
                "recordings of that date (update it in Data management); "
                "'not re-read' = the recordings have not been read since "
                "that date ended (Re-read recordings).",
    "task_ml": "Automatic rewards from the rig, all sessions that day.",
    "manual_ml": "Rewards the operator triggered at the rig.",
    "supp_water_ml": "Measured water given in addition to task rewards.",
    "bottle_water_ml": "Measured home-cage water, usually on a day without "
                       "training.",
    "supp_access_min": "Minutes of brief access. Not a volume.",
    "supp_water": "Older free-text supplement entry. Not counted.",
}


def _label_for(choices, token: str) -> str:
    for label, value in choices:
        if value == token:
            return label
    return choices[0][0]


def _token_for(choices, label: str) -> str:
    for text, value in choices:
        if text == label:
            return value
    return ""


def day_label(iso: str, year: bool = True) -> str:
    """'Mon 21 Dec 2026' (or without the year) for an ISO date."""
    try:
        d = dt.date.fromisoformat(str(iso).strip())
    except ValueError:
        return str(iso)
    text = f"{d:%a} {d.day} {d:%b}"
    return f"{text} {d.year}" if year else text


def _today() -> str:
    return dt.date.today().isoformat()


# Why a history date's water is withheld: the recordings folders were last
# scanned on or before that date, so the scan cannot show whether the session
# list holds all of its sessions.
NOT_REREAD = "recordings not re-read since this date"


class DailyEntryMixin:
    """The Daily entry tab of the Records Manager (see the module doc)."""

    # ------------------------------------------------------------- build
    def _build_daily_tab(self) -> None:
        tab = ttk.Frame(self.nb, padding=(8, 6))
        self.nb.add(tab, text="Daily entry")
        self._daily_tab = tab
        self.d_vars: Dict[str, tk.StringVar] = {
            f: tk.StringVar() for f in daily_log.FIELDS}
        self._daily_key: Optional[Tuple[str, str]] = None
        self._daily_loaded: Dict[str, str] = {}
        self._daily_loaded_saved = False
        self._daily_problem = ""
        self._daily_prefills: List[str] = []
        self._daily_dirty = False
        self._daily_message = tk.StringVar(value="")
        self._history_water_cache: Dict[Tuple[str, str], Any] = {}

        # Today's animals, each a button that opens its record for today.
        self.d_today = ttk.Frame(tab)
        self.d_today.pack(side="top", fill="x", pady=(0, 6))

        # Packing order sets who keeps space in a short window: the history
        # (packed first, at the bottom) keeps its rows, the Save row stays in
        # view, and the form and water panel scroll.
        history = ttk.Frame(tab)
        history.pack(side="bottom", fill="both", expand=True)
        actions = ttk.Frame(tab)
        actions.pack(side="bottom", fill="x")
        top = self._scrolling_area(tab)
        top.columnconfigure(0, weight=3)
        top.columnconfigure(1, weight=2)
        form = ttk.Frame(top)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        aside = ttk.Frame(top, padding=(14, 0, 0, 0), relief="flat")
        aside.grid(row=0, column=1, sticky="nsew")
        ttk.Separator(top, orient="vertical").grid(row=0, column=0,
                                                    sticky="nse")
        self._build_daily_form(form)
        self._build_daily_actions(actions)
        self._build_daily_aside(aside)
        self._build_daily_history(history)
        for f in daily_log.FIELDS:
            if f not in ("animal_id", "date", "pct_baseline"):
                self.d_vars[f].trace_add("write", self._mark_daily_dirty)

    @staticmethod
    def _scrolling_area(parent, expand: bool = False) -> ttk.Frame:
        """A frame packed at the top of ``parent`` that is as tall as its
        contents when there is room and scrolls with its scrollbar when
        there is not (``ScrollPanel``; no mouse wheel, docs/decisions/0329).
        Returns the frame to build in."""
        panel = ScrollPanel(parent)
        panel.widget().pack(side="top", fill="both" if expand else "x",
                            expand=expand)
        return panel.inner

    def _build_daily_form(self, form) -> None:
        keyrow = ttk.Frame(form)
        keyrow.pack(side="top", fill="x")
        ttk.Label(keyrow, text="Animal ID", font=("Segoe UI", 10, "bold")).pack(
            side="left")
        self.d_animal = ttk.Combobox(keyrow, textvariable=self.d_vars["animal_id"],
                                     values=self.animal_ids, width=10,
                                     state="readonly", font=("Segoe UI", 11))
        self.d_animal.pack(side="left", padx=(6, 16))
        self.d_animal.bind("<<ComboboxSelected>>", self._on_form_animal)
        ttk.Label(keyrow, text="Record date", font=("Segoe UI", 10, "bold")).pack(
            side="left")
        self.d_date = ttk.Entry(keyrow, textvariable=self.d_vars["date"], width=12,
                                font=("Segoe UI", 11))
        self.d_date.pack(side="left", padx=(6, 4))
        self.d_date.bind("<Return>", lambda _e: self._on_date_typed())
        self.d_date.bind("<FocusOut>", lambda _e: self._on_date_typed(quiet=True))
        ttk.Button(keyrow, text="\u25c0 Previous day",
                   command=lambda: self._bump_date(-1)).pack(side="left")
        ttk.Button(keyrow, text="Next day \u25b6",
                   command=lambda: self._bump_date(1)).pack(side="left", padx=(4, 0))
        self.d_back_today = ttk.Button(keyrow, text="Back to today",
                                       command=lambda: self._bump_date(None))
        self.d_back_today.pack(side="left", padx=(8, 0))

        self.d_state = ttk.Label(form, text="", font=("Segoe UI", 10, "bold"))
        self.d_state.pack(side="top", anchor="w", pady=(6, 2))

        weigh = ttk.Frame(form)
        weigh.pack(side="top", fill="x", pady=(2, 0))
        ttk.Label(weigh, text=FIELD_LABELS["weight_g"]).grid(row=0, column=0, sticky="w")
        self.d_weight = ttk.Entry(weigh, textvariable=self.d_vars["weight_g"], width=9,
                                  font=("Segoe UI", 13, "bold"))
        self.d_weight.grid(row=1, column=0, sticky="w", padx=(0, 18))
        ttk.Label(weigh, text=FIELD_LABELS["baseline_g"]).grid(row=0, column=1, sticky="w")
        bwrap = ttk.Frame(weigh)
        bwrap.grid(row=1, column=1, sticky="w", padx=(0, 18))
        self.d_baseline = ttk.Entry(bwrap, textvariable=self.d_vars["baseline_g"],
                                    width=8, state="readonly",
                                    font=("Segoe UI", 11))
        self.d_baseline.pack(side="left")
        self.d_baseline_btn = ttk.Button(bwrap, text="Change\u2026", width=8,
                                         command=self._unlock_baseline)
        self.d_baseline_btn.pack(side="left", padx=(4, 0))
        ttk.Label(weigh, text="% of baseline").grid(row=0, column=2, sticky="w")
        self.d_pct = ttk.Label(weigh, text="\u2014", font=("Segoe UI", 12, "bold"))
        self.d_pct.grid(row=1, column=2, sticky="w", padx=(0, 18))
        ttk.Label(weigh, text="Change (g)").grid(row=0, column=3, sticky="w")
        self.d_change = ttk.Label(weigh, text="\u2014", font=("Segoe UI", 11))
        self.d_change.grid(row=1, column=3, sticky="w")
        self.d_previous = ttk.Label(form, text="", foreground="#555")
        self.d_previous.pack(side="top", anchor="w", pady=(2, 0))
        self.d_alert = ttk.Label(form, text="", foreground="#9C0006",
                                 font=("Segoe UI", 10, "bold"))
        self.d_alert.pack(side="top", anchor="w")
        for f in ("weight_g", "baseline_g"):
            self.d_vars[f].trace_add("write", lambda *_a: self._update_pct())

        ttk.Separator(form).pack(side="top", fill="x", pady=(6, 4))
        ttk.Label(form, text="Home-cage water",
                  font=("Segoe UI", 10, "bold")).pack(side="top", anchor="w")
        ttk.Label(form, foreground="#555", text=(
            "Count each amount once. Do not re-enter rig rewards here.")).pack(
                side="top", anchor="w")
        water = ttk.Frame(form)
        water.pack(side="top", fill="x", pady=(2, 0))
        for col, (f, hint) in enumerate((
                ("supp_water_ml", "Measured water given in addition to task rewards."),
                ("bottle_water_ml", "Measured home-cage water, usually on a "
                                    "day without training."))):
            ttk.Label(water, text=FIELD_LABELS[f]).grid(row=0, column=col, sticky="w")
            ttk.Entry(water, textvariable=self.d_vars[f], width=10).grid(
                row=1, column=col, sticky="w", padx=(0, 18))
            ttk.Label(water, text=hint, foreground="#666", wraplength=260).grid(
                row=2, column=col, sticky="nw", padx=(0, 18))
        sched = ttk.Frame(form)
        sched.pack(side="top", fill="x", pady=(4, 0))
        ttk.Label(sched, text=FIELD_LABELS["water_regime"]).pack(side="left")
        self.d_regime_label = tk.StringVar(value=SCHEDULE_CHOICES[0][0])
        self.d_regime = ttk.Combobox(
            sched, textvariable=self.d_regime_label, state="readonly", width=11,
            values=[c[0] for c in SCHEDULE_CHOICES])
        self.d_regime.pack(side="left", padx=(6, 18))
        self.d_regime.bind("<<ComboboxSelected>>", lambda _e: self.d_vars[
            "water_regime"].set(_token_for(SCHEDULE_CHOICES,
                                           self.d_regime_label.get())))
        ttk.Label(sched, text=FIELD_LABELS["water_method"]).pack(side="left")
        self.d_method_label = tk.StringVar(value=METHOD_CHOICES[0][0])
        self.d_method = ttk.Combobox(
            sched, textvariable=self.d_method_label, state="readonly", width=14,
            values=[c[0] for c in METHOD_CHOICES])
        self.d_method.pack(side="left", padx=(6, 0))
        self.d_method.bind("<<ComboboxSelected>>", lambda _e: self.d_vars[
            "water_method"].set(_token_for(METHOD_CHOICES,
                                           self.d_method_label.get())))
        self.d_prefill = ttk.Label(form, text="", foreground="#666",
                                   wraplength=620, justify="left")
        self.d_prefill.pack(side="top", anchor="w", pady=(2, 0))

        # Timed supplement & ad-lib periods: shown on demand; its summary
        # keeps any recorded value in view while closed.
        self._d_more_open = False
        self.d_more_btn = ttk.Button(form, style="Toolbutton",
                                     command=self._toggle_more)
        self.d_more_btn.pack(side="top", anchor="w", pady=(4, 0))
        self.d_more = ttk.Frame(form, padding=(16, 2, 0, 2))
        more = self.d_more
        ttk.Label(more, text=FIELD_LABELS["supp_access_min"]).grid(
            row=0, column=0, sticky="w")
        ttk.Entry(more, textvariable=self.d_vars["supp_access_min"], width=8).grid(
            row=1, column=0, sticky="w", padx=(0, 18))
        ttk.Label(more, foreground="#666", wraplength=380, justify="left", text=(
            "Minutes of brief access. Minutes are not mL, and brief access "
            "alone does not change the water schedule.")).grid(
                row=1, column=1, columnspan=2, sticky="w")
        ttk.Label(more, text=FIELD_LABELS["water_on"]).grid(row=2, column=0, sticky="w",
                                                            pady=(6, 0))
        ttk.Label(more, text=FIELD_LABELS["water_off"]).grid(row=2, column=1, sticky="w",
                                                             pady=(6, 0))
        ttk.Entry(more, textvariable=self.d_vars["water_on"], width=12).grid(
            row=3, column=0, sticky="w", padx=(0, 18))
        ttk.Entry(more, textvariable=self.d_vars["water_off"], width=12).grid(
            row=3, column=1, sticky="w")
        ttk.Label(more, foreground="#666", text=(
            "Clock times on the dates ad-lib access began and ended.")).grid(
                row=4, column=0, columnspan=3, sticky="w")
        legacy = ttk.Frame(more)
        legacy.grid(row=5, column=0, columnspan=3, sticky="w", pady=(6, 0))
        ttk.Label(legacy, text=FIELD_LABELS["supp_water"] + ":").pack(side="left")
        self.d_legacy_supp = ttk.Label(legacy, text="\u2014", foreground="#9a6700")
        self.d_legacy_supp.pack(side="left", padx=(4, 0))
        self.d_clear_legacy = ttk.Button(legacy, text="Clear note",
                                         command=self._clear_legacy_supp)
        self.d_clear_legacy.pack(side="left", padx=(6, 0))
        ttk.Label(more, foreground="#666", wraplength=520, justify="left", text=(
            "Not included in the total. Check the original units before moving "
            "a value to mL or minutes; then clear the note and save.")).grid(
                row=6, column=0, columnspan=3, sticky="w")
        ttk.Button(more, text="Set schedule or method for a date range\u2026",
                   command=self._mark_span).grid(row=7, column=0, columnspan=3,
                                                 sticky="w", pady=(6, 0))
        self.d_vars["supp_water"].trace_add(
            "write", lambda *_a: self._refresh_legacy_supp())
        for f in ("supp_access_min", "water_on", "water_off", "supp_water"):
            self.d_vars[f].trace_add("write", lambda *_a: self._refresh_more_summary())

        notes = ttk.Frame(form)
        notes.pack(side="top", fill="x", pady=(6, 0))
        ttk.Label(notes, text=FIELD_LABELS["notes"]).pack(side="left")
        ttk.Entry(notes, textvariable=self.d_vars["notes"]).pack(
            side="left", fill="x", expand=True, padx=(6, 0))
        self._refresh_legacy_supp()
        self._refresh_more_summary()

    def _build_daily_actions(self, parent) -> None:
        """Save, Discard and the outcome line: outside the scrolling form so
        they stay in view in a short window."""
        actions = ttk.Frame(parent)
        actions.pack(side="top", fill="x", pady=(6, 0))
        self.d_save_btn = ttk.Button(actions, text="Save daily record",
                                     command=self._save_daily)
        self.d_save_btn.pack(side="left")
        self.d_discard_btn = ttk.Button(actions, text="Discard changes",
                                        command=self._discard_daily)
        self.d_discard_btn.pack(side="left", padx=(6, 0))
        ttk.Label(actions, foreground="#666", text=(
            "Saves this animal and date only. A save is not a Git commit.")).pack(
                side="left", padx=(10, 0))
        self.d_message = ttk.Label(parent, textvariable=self._daily_message,
                                   wraplength=900, justify="left")
        self.d_message.pack(side="top", anchor="w", pady=(2, 0))

    def _build_daily_aside(self, aside) -> None:
        self.d_aside_title = ttk.Label(aside, text="Saved water",
                                       font=("Segoe UI", 10, "bold"))
        self.d_aside_title.pack(side="top", anchor="w")
        ttk.Label(aside, foreground="#555", wraplength=380, justify="left", text=(
            "Read only. Rig rewards are estimates, not measured consumption. "
            "From the recordings folders and the saved daily record, as at "
            "Stop.")).pack(side="top", anchor="w", pady=(0, 4))
        self.d_aside = ttk.Frame(aside)
        self.d_aside.pack(side="top", fill="x")

    def _build_daily_history(self, tab) -> None:
        head = ttk.Frame(tab)
        head.pack(side="top", fill="x", pady=(10, 0))
        ttk.Label(head, text="Daily history", font=("Segoe UI", 10, "bold")).pack(
            side="left")
        ttk.Label(head, text="Filter history by animal").pack(side="left", padx=(14, 4))
        self.d_filter = tk.StringVar(value=_ALL)
        self.d_filter_box = ttk.Combobox(
            head, textvariable=self.d_filter, values=[_ALL] + self.animal_ids,
            state="readonly", width=12)
        self.d_filter_box.pack(side="left")
        self.d_filter_box.bind("<<ComboboxSelected>>", self._on_history_filter)
        self.d_scope = ttk.Label(head, text="", foreground="#555")
        self.d_scope.pack(side="left", padx=(10, 0))
        legend = ttk.Frame(tab)
        legend.pack(side="top", fill="x", pady=(2, 0))
        ttk.Label(legend, foreground="#555", text=(
            "Double-click a row, or select it and press Enter, to open that "
            "record. Rows:")).pack(side="left")
        for text, bg, fg in (("weekend", "#f2f2f2", "#000"),
                             ("recorded ad lib", "#fde7d0", "#000"),
                             (f"below {dashboard.THRESHOLD_LABEL} of baseline",
                              "#ffffff", "#9C0006"),
                             ("no daily record", "#fde0e0", "#7a4f00")):
            tk.Label(legend, text=f" {text} ", background=bg,
                     foreground=fg).pack(side="left", padx=(6, 0))
        table = ttk.Frame(tab)
        table.pack(side="top", fill="both", expand=True, pady=(4, 0))
        cols = [c[0] for c in HISTORY_COLUMNS]
        self.d_tree = ttk.Treeview(table, columns=cols, show="headings",
                                   height=5, selectmode="browse")
        for cid, label, width, anchor in HISTORY_COLUMNS:
            self.d_tree.heading(cid, text=label)
            self.d_tree.column(cid, width=width, anchor=anchor,
                               stretch=(cid == "notes"))
        self.d_tree.tag_configure("weekend", background="#f2f2f2")
        self.d_tree.tag_configure("adlib", background="#fde7d0")
        self.d_tree.tag_configure("below", foreground="#9C0006")
        self.d_tree.tag_configure("missing", background="#fde0e0",
                                  foreground="#7a4f00")
        self._grid_tree_with_scrollbars(table, self.d_tree)
        self.d_tree.bind("<Double-1>", self._load_selected_daily)
        self.d_tree.bind("<Return>", self._load_selected_daily)
        self._attach_heading_tooltips(self.d_tree, HISTORY_TIPS)
        self._daily_row_by_iid: Dict[str, Dict[str, str]] = {}
        self._daily_missing_by_iid: Dict[str, Dict[str, str]] = {}

    # ------------------------------------------------------------- the key
    def _normalizer(self):
        registry = animals.AnimalRegistry(self.saved_roster)
        return registry.normalize if registry.available else None

    def _on_form_animal(self, _event=None) -> None:
        """The Animal ID list: open the chosen animal's record for the date
        in view (today if none)."""
        aid = self.d_vars["animal_id"].get().strip()
        date = self._daily_key[1] if self._daily_key else _today()
        self._request_daily_key(aid, date)

    def _on_date_typed(self, quiet: bool = False) -> None:
        """Enter (or leaving) the Record date box: open that date once it is a
        whole YYYY-MM-DD date; until then the open record stays as it is."""
        typed = self.d_vars["date"].get()
        if self._daily_key and typed == self._daily_key[1]:
            return
        if not daily_log.is_iso_date(typed):
            self._daily_message.set(
                f"Record date '{typed}' is not a whole YYYY-MM-DD date. The open "
                "record is unchanged; finish the date and press Enter.")
            self.d_message.configure(foreground="#9a6700")
            if not quiet:
                self.d_date.focus_set()
            return
        aid = (self._daily_key[0] if self._daily_key
               else self.d_vars["animal_id"].get().strip())
        self._request_daily_key(aid, typed)

    def _bump_date(self, delta: Optional[int]) -> None:
        """Back to today (``delta`` None) or a day earlier/later than the open
        record."""
        aid = (self._daily_key[0] if self._daily_key
               else self.d_vars["animal_id"].get().strip())
        if delta is None:
            self._request_daily_key(aid, _today())
            return
        base = self._daily_key[1] if self._daily_key else _today()
        try:
            day = dt.date.fromisoformat(base)
        except ValueError:
            day = dt.date.today()
        self._request_daily_key(aid, (day + dt.timedelta(days=delta)).isoformat())

    def _request_daily_key(self, animal: str, date: str) -> bool:
        """Open ``(animal, date)`` in the form. A draft is discarded only after
        the operator agrees; otherwise the animal list, date box and history
        filter go back to the open record. Navigation never writes."""
        animal = str(animal or "").strip()
        if not animal:
            self._restore_key_widgets()
            return False
        if not daily_log.is_iso_date(date):
            self._restore_key_widgets()
            return False
        if self._daily_key == (animal, date):
            self._restore_key_widgets()
            return True
        if self._daily_dirty and not self._confirm_leave_draft(animal, date):
            self._restore_key_widgets()
            return False
        self._open_daily_key(animal, date)
        return True

    def _confirm_leave_draft(self, animal: str, date: str) -> bool:
        aid, day = self._daily_key or ("?", "?")
        names = ", ".join(FIELD_LABELS.get(c.field, c.field)
                          for c in self._daily_changes())
        return messagebox.askyesno(
            f"Discard changes to {aid} \u00b7 {day_label(day, False)}?",
            f"Unsaved changes to {aid} \u00b7 {day_label(day)}: {names}.\n\n"
            f"Discard them and open {animal} \u00b7 {day_label(date)}?\n\n"
            f"Choose No to keep editing {aid}.", default="no")

    def _restore_key_widgets(self) -> None:
        with self._suspend_dirty_tracking():
            if self._daily_key:
                self.d_vars["animal_id"].set(self._daily_key[0])
                self.d_vars["date"].set(self._daily_key[1])
            if self.d_filter.get() not in (_ALL, "All") and self._daily_key:
                self.d_filter.set(self._daily_key[0])

    def _open_daily_key(self, animal: str, date: str,
                        message: str = "") -> None:
        """Fill the form from the saved record of ``(animal, date)``, read
        from the file now, or start a new record if there is none."""
        self._read_daily_evidence()
        self._daily_problem = self._water_daily_problem
        log = self._water_daily
        self._daily_problem = self._daily_problem or log.conflict(animal, date)
        row = log.for_date(animal, date)
        prefills: List[str] = []
        if row is not None:
            loaded, saved = row, True
        elif self._daily_problem:
            loaded, saved = {"animal_id": animal, "date": date}, False
        else:
            start = daily_entry.new_record(log, animal, date)
            loaded, saved, prefills = start.row, False, start.prefills
        self._daily_key = (animal, date)
        # A roster save in this window can replace saved_roster without
        # replacing this draft. Keep its original identity until it is reopened.
        self._daily_roster = self.saved_roster
        self._daily_loaded = dict(loaded)
        self._daily_loaded_saved = saved
        self._daily_prefills = prefills
        self._fill_daily_form(loaded, animal, date)
        self._daily_message.set(message)
        self.d_message.configure(foreground="#1a7f37" if message else "#000")
        if self.d_filter.get() not in (_ALL, "All"):
            self.d_filter.set(animal)
        self._refresh_daily_table()
        self._reveal_daily_row(animal, date)
        self._refresh_daily_aside()

    def _reopen_daily(self) -> None:
        """After a reload or a roster change: reopen the open record if its
        animal is still listed, else today's record of the first listed
        animal, else leave the form empty. Discards nothing on its own; the
        callers ask first."""
        self._daily_dirty = False
        self._invalidate_water()
        if self._daily_key and self._daily_key[0] in self.animal_ids:
            self._open_daily_key(*self._daily_key)
        elif self.animal_ids:
            self._open_daily_key(self.animal_ids[0], _today())
        else:
            self._daily_key = None
            self._daily_loaded = {}
            self._daily_loaded_saved = False
            self._daily_prefills = []
            self._fill_daily_form({}, "", _today())
            self._refresh_daily_table()
            self._refresh_daily_aside()

    def _fill_daily_form(self, row: Dict[str, str], animal: str,
                         date: str) -> None:
        with self._suspend_dirty_tracking():
            for f in daily_log.FIELDS:
                self.d_vars[f].set(str(row.get(f, "") or ""))
            self.d_vars["animal_id"].set(animal)
            self.d_vars["date"].set(date)
            self.d_regime_label.set(_label_for(
                SCHEDULE_CHOICES, daily_log.normalize_regime(row.get("water_regime"))))
            self.d_method_label.set(_label_for(
                METHOD_CHOICES, daily_log.normalize_method(row.get("water_method"))))
        self.d_baseline.configure(state="readonly")
        self.d_baseline_btn.configure(state="normal")
        self._daily_dirty = False
        self._update_pct()
        self._refresh_legacy_supp()
        self._refresh_more_summary()
        self._refresh_daily_state()

    def _unlock_baseline(self) -> None:
        self.d_baseline.configure(state="normal")
        self.d_baseline_btn.configure(state="disabled")
        self.d_baseline.focus_set()

    # ------------------------------------------------------------- draft
    def _daily_form(self) -> Dict[str, str]:
        form = {f: self.d_vars[f].get().strip() for f in daily_log.FIELDS}
        if self._daily_loaded:
            form["animal_id"] = self._daily_loaded.get("animal_id", "")
            form["date"] = self._daily_loaded.get("date", "")
        return form

    def _daily_changes(self) -> List[daily_entry.FieldChange]:
        if not self._daily_key:
            return []
        return daily_entry.form_changes(self._daily_loaded, self._daily_form())

    def _mark_daily_dirty(self, *_args) -> None:
        if self._suspend_dirty or not getattr(self, "_daily_key", None):
            return
        self._daily_dirty = bool(self._daily_changes())
        self._refresh_daily_state()
        self._refresh_aside_draft_note()

    def _discard_daily(self) -> None:
        """Put the open record's loaded values back (nothing is written)."""
        if not self._daily_key:
            return
        self._open_daily_key(*self._daily_key,
                             message="Changes discarded. The saved record is "
                                     "unchanged.")

    def _refresh_daily_state(self) -> None:
        if not hasattr(self, "d_state"):
            return
        if not self._daily_key:
            self.d_state.configure(text="Choose an animal ID to open its daily "
                                        "record.", foreground="#555")
            self.d_save_btn.configure(state="disabled", text="Save daily record")
            self.d_discard_btn.configure(state="disabled")
            self.d_back_today.configure(state="disabled")
            return
        aid, date = self._daily_key
        today = _today()
        when = ("Today" if date == today else
                "Past date" if date < today else "Future date")
        if self._daily_problem:
            state, colour = "Cannot be edited here", "#9C0006"
        elif self._daily_dirty:
            state, colour = "Unsaved changes", "#9a6700"
        elif self._daily_loaded_saved:
            state, colour = "Existing record loaded", (
                "#9a6700" if date != today else "#1a7f37")
        else:
            state, colour = "New record \u00b7 not saved yet", (
                "#9a6700" if date != today else "#2451b3")
        self.d_state.configure(
            text=f"{when} \u00b7 {aid} \u00b7 {day_label(date)} \u00b7 {state}",
            foreground=colour)
        self.d_save_btn.configure(
            state="disabled" if self._daily_problem else "normal",
            text=f"Save daily record \u00b7 {aid} \u00b7 {day_label(date, False)}")
        self.d_discard_btn.configure(
            state="normal" if self._daily_dirty else "disabled")
        self.d_back_today.configure(state="normal" if date != today else "disabled")
        prefill = ""
        if self._daily_problem:
            prefill = self._daily_problem
        elif not self._daily_loaded_saved and self._daily_prefills:
            prefill = "Prefilled from earlier records: " + " ".join(
                self._daily_prefills)
        regime = daily_log.normalize_regime(self.d_vars["water_regime"].get())
        if not prefill and not regime:
            prefill = ("A blank saved schedule means restricted. An unset method "
                       "is not a measurement.")
        self.d_prefill.configure(
            text=prefill, foreground="#9C0006" if self._daily_problem else "#666")

    def _update_pct(self) -> None:
        if not hasattr(self, "d_pct"):
            return
        aid, date = self._daily_key or ("", _today())
        w = daily_entry.weighing(self._water_daily, aid, date,
                                 self.d_vars["weight_g"].get(),
                                 self.d_vars["baseline_g"].get())
        self.d_pct.configure(text=(f"{w.pct * 100:.1f}%" if w.pct is not None
                                   else "\u2014"),
                             foreground="#9C0006" if w.below else "#000")
        self.d_change.configure(text=w.change_text())
        self.d_previous.configure(text=w.previous_text())
        self.d_alert.configure(text=(
            f"Alert: below {dashboard.THRESHOLD_LABEL} of baseline. Weight is "
            f"{w.pct * 100:.1f}% of baseline." if w.below else ""))

    def _refresh_legacy_supp(self) -> None:
        if not hasattr(self, "d_legacy_supp"):
            return
        text = self.d_vars["supp_water"].get().strip()
        self.d_legacy_supp.configure(text=text or "\u2014")
        self.d_clear_legacy.configure(state="normal" if text else "disabled")

    def _clear_legacy_supp(self) -> None:
        self.d_vars["supp_water"].set("")

    def _toggle_more(self) -> None:
        self._d_more_open = not self._d_more_open
        if self._d_more_open:
            self.d_more.pack(side="top", fill="x", after=self.d_more_btn)
        else:
            self.d_more.pack_forget()
        self._refresh_more_summary()

    def _refresh_more_summary(self) -> None:
        if not hasattr(self, "d_more_btn"):
            return
        parts = []
        minutes = self.d_vars["supp_access_min"].get().strip()
        if minutes:
            parts.append(f"{minutes} min")
        for f, word in (("water_on", "began"), ("water_off", "ended")):
            if self.d_vars[f].get().strip():
                parts.append(f"{word} {self.d_vars[f].get().strip()}")
        if self.d_vars["supp_water"].get().strip():
            parts.append("older note")
        if any(c.field in ("supp_access_min", "water_on", "water_off", "supp_water")
               for c in self._daily_changes()):
            parts.append("edited")
        arrow = "\u25be" if self._d_more_open else "\u25b8"
        self.d_more_btn.configure(
            text=f"{arrow} Timed supplement & ad-lib periods"
                 + (" \u00b7 " + " \u00b7 ".join(parts) if parts else ""))

    # ------------------------------------------------------------- save
    def _save_daily(self) -> None:
        operator = self._require_operator()
        if operator is None:
            return
        aid_typed = self.d_vars["animal_id"].get().strip()
        if not aid_typed or not getattr(self, "_daily_key", None):
            messagebox.showwarning("Can't save this row",
                                   "Choose an animal ID first.")
            return
        aid, date = self._daily_key
        if self.d_vars["date"].get() != date:
            messagebox.showwarning(
                "Not saved",
                f"The Record date box shows '{self.d_vars['date'].get()}' "
                f"but the open record is {aid} \u00b7 {day_label(date)}.\n\n"
                "Press Enter in the date box to open that date first, or "
                "choose Back to today. Nothing was saved.")
            return
        if self._daily_problem:
            messagebox.showwarning("Not saved", self._daily_problem)
            return
        form = self._daily_form()
        errors = daily_log.validate_entry(dict(form, animal_id=aid))
        if errors:
            messagebox.showwarning("Can't save this row",
                                   "Please fix:\n  - " + "\n  - ".join(errors))
            return
        changes = self._daily_changes()
        if self._daily_loaded_saved and not changes:
            self._say(f"No changes to save for {aid} \u00b7 {day_label(date)}.")
            return
        loaded = self._daily_loaded
        review = daily_entry.replaced_or_cleared(changes)
        if review and not self._confirm_daily_review(aid, date, review):
            self._say("Not saved. The saved record is unchanged.", "#9a6700")
            return
        written: Dict[str, Any] = {}
        try:
            if self._daily_loaded is not loaded:
                raise RecordsFileError("The open record changed during review. Check it again.")
            with self._daily_write(aid, self._daily_roster) as normalize:
                self._write_daily_record(form, written, normalize)
        except daily_entry.OutsideProfile as exc:
            messagebox.showwarning("Not this experimenter's rat", str(exc))
            return
        except _MergeRefused as refused:
            self._show_merge_refusal(aid, date, refused.result)
            return
        except RecordsFileError as exc:
            messagebox.showerror("Not saved", f"{exc}\n\nNothing was written. "
                                 "Your changes are still in the form.")
            return
        except (OSError, ValueError) as exc:
            messagebox.showerror("Not saved", f"{exc}\n\nYour changes are still in the form.")
            return
        logged = self._log_changes(written["changes"], operator,
                                   "records_manager", "daily_log.csv")
        self._after_daily_write()
        names = ", ".join(FIELD_LABELS.get(c.field, c.field)
                          for c in changes) or "new record"
        if logged is None:
            text = (f"Saved, but change log not written \u00b7 {aid} \u00b7 "
                    f"{day_label(date)}. The record is saved; tell the records "
                    "lead so the change can be noted.")
            colour = "#9C0006"
        else:
            text = (f"Daily record saved \u00b7 {aid} \u00b7 {day_label(date)} "
                    f"\u00b7 by {operator} \u00b7 {names}. Not yet committed to "
                    "local history.")
            colour = "#1a7f37"
        self._open_daily_key(aid, date, message=text)
        self.d_message.configure(foreground=colour)
        self._set_status(text)

    @contextlib.contextmanager
    def _daily_write(self, aid: str, loaded_roster: list):
        """One authorization and alias lookup per attempt, after any review.
        Release the shared records lock before any dialog (ADRs 0340–0341)."""
        with records_write(self.daily_path):
            roster = animals.load_records_for_write(self.animals_path)
            registry = daily_entry.registry_for_edit(aid, loaded_roster, roster,
                                                     self.experimenter)
            yield registry.normalize

    def _write_daily_record(self, form: Dict[str, str],
                            written: Dict[str, Any], normalize) -> None:
        """Merge the draft into daily_log.csv as it is now. The file is read
        and written under one modification-time check, so a write by another
        editor in between refuses rather than being overwritten."""
        stamp = file_mtime(self.daily_path)
        existing = daily_log.load_rows_for_write(self.daily_path)
        aid, date = self._daily_key
        current = daily_entry.find_saved(existing, aid, date, normalize)
        if current.conflict:
            raise RecordsFileError(current.conflict)
        result = daily_entry.merge_onto_current(
            self._daily_loaded, self._daily_loaded_saved, form, current.row)
        if not result.ok:
            raise _MergeRefused(result)
        merged = daily_log.upsert_rows(existing, [result.row])
        daily_log.write_rows(merged, self.daily_path, expect_mtime=stamp)
        written["changes"] = records_changelog.diff_rows(
            existing, merged, daily_log.KEY_FIELDS, daily_log.FIELDS)

    def _after_daily_write(self) -> None:
        """Re-read the daily table only (other tabs keep their state)."""
        self._mtimes["daily"] = file_mtime(self.daily_path)
        self.daily_rows = daily_log.load_rows(self.daily_path)
        self.daily = daily_log.DailyLog(self.daily_rows)
        self._declined_mtimes.pop("daily", None)
        self._refresh_files_warning()
        self._invalidate_water()
        self._refresh_dashboard()
        self._refresh_git_label()
        self._refresh_header_status()

    def _confirm_daily_review(self, aid: str, date: str,
                              review: List[daily_entry.FieldChange]) -> bool:
        lines = [f"  {FIELD_LABELS.get(c.field, c.field)}: "
                 f"{c.old or 'blank'} \u2192 {c.new or 'cleared'}" for c in review]
        past = date < _today()
        return messagebox.askyesno(
            f"Review changes \u00b7 {aid} \u00b7 {day_label(date, False)}",
            f"These saved values for {aid} \u00b7 {day_label(date)} will be "
            "replaced or cleared:\n\n" + "\n".join(lines)
            + ("\n\nThis is a past date. It changes the daily record, not the "
               "original recording." if past else "")
            + "\n\nSave these changes?", default="no")

    def _show_merge_refusal(self, aid: str, date: str,
                            result: daily_entry.MergeResult) -> None:
        if result.problem:
            body = result.problem
        else:
            lines = [f"  {FIELD_LABELS.get(c.field, c.field)}: you loaded "
                     f"{c.loaded or 'blank'}, another editor saved "
                     f"{c.theirs or 'blank'}, you entered {c.mine or 'blank'}"
                     for c in result.conflicts]
            body = ("Another editor saved different values for the same "
                    f"fields of {aid} \u00b7 {day_label(date)} after you opened "
                    "it:\n\n" + "\n".join(lines)
                    + "\n\nNothing was written. Your changes are still in the "
                    "form. Note them, choose Discard changes to load the saved "
                    "record, then re-enter what is still needed.")
        messagebox.showwarning("Not saved", body)
        self._say("Not saved: another editor changed this record. Your changes "
                  "are still in the form.", "#9C0006")

    def _say(self, text: str, colour: str = "#555") -> None:
        self._daily_message.set(text)
        self.d_message.configure(foreground=colour)
        self._set_status(text)

    # ------------------------------------------------------------- history
    def _on_history_filter(self, _event=None) -> None:
        choice = self.d_filter.get().strip()
        if choice in (_ALL, "All"):
            self._refresh_daily_table()
            return
        date = self._daily_key[1] if self._daily_key else _today()
        if not self._request_daily_key(choice, date):
            return
        self._refresh_daily_table()

    def _load_selected_daily(self, _event=None) -> None:
        sel = self.d_tree.selection()
        if not sel:
            return
        row = (self._daily_row_by_iid.get(sel[0])
               or self._daily_missing_by_iid.get(sel[0]))
        if row is None:
            return
        normalize = self._normalizer()
        stored = str(row.get("animal_id", "")).strip()
        aid = (normalize(stored) if normalize else None) or stored
        if not self._request_daily_key(aid, str(row.get("date", "")).strip()):
            self._reveal_daily_row(*(self._daily_key or ("", "")))

    def _reveal_daily_row(self, animal_id: str, date: str) -> None:
        normalize = self._normalizer()
        for iid, row in list(self._daily_row_by_iid.items()) + list(
                self._daily_missing_by_iid.items()):
            stored = str(row.get("animal_id", "")).strip()
            who = (normalize(stored) if normalize else None) or stored
            if who == animal_id and str(row.get("date", "")).strip() == date:
                self.d_tree.selection_set(iid)
                self.d_tree.see(iid)
                return
        if self.d_tree.selection():
            self.d_tree.selection_remove(*self.d_tree.selection())

    def _sync_filter_values(self) -> None:
        self.d_filter_box["values"] = [_ALL] + self.animal_ids
        if self.d_filter.get().strip() not in (_ALL, "All", *self.animal_ids):
            self.d_filter.set(_ALL)

    def _refresh_daily_table(self) -> None:
        self.d_tree.delete(*self.d_tree.get_children())
        self._daily_row_by_iid = {}
        self._daily_missing_by_iid = {}
        sel = self.d_filter.get().strip()
        every = sel in ("", _ALL, "All")
        log = getattr(self, "_water_daily", None)
        if log is None:
            log = daily_log.DailyLog(self.daily_rows,
                                     animals.AnimalRegistry(self.saved_roster).normalize)
        rows = [r for r in log.rows
                if (every or log.identity(r.get("animal_id", "")) == sel)
                and self._in_profile(r.get("animal_id", ""))]
        if not every and self._in_profile(sel) and not getattr(self, "_water_daily_problem", ""):
            end = _today()
            start = (dt.date.today()
                     - dt.timedelta(days=MISSING_LOOKBACK_DAYS - 1)).isoformat()
            for md in dashboard.missing_days(log, sel, start, end):
                rows.append({"animal_id": sel, "date": md, "_missing": True})
        rows.sort(key=lambda r: (r.get("date", ""), r.get("animal_id", "")),
                  reverse=True)
        for r in rows:
            values = [self._daily_cell(r, cid) for cid, *_ in HISTORY_COLUMNS]
            iid = self.d_tree.insert("", "end", values=values,
                                     tags=self._daily_row_tags(r))
            if r.get("_missing"):
                self._daily_missing_by_iid[iid] = r
            else:
                self._daily_row_by_iid[iid] = r
        if hasattr(self, "d_scope"):
            self.d_scope.configure(text=(
                "All saved records for animals in this view."
                if every else
                f"All saved records for {sel}, plus days with no record in "
                f"the last {MISSING_LOOKBACK_DAYS} days."))
        if hasattr(self, "d_today"):
            self._refresh_today_strip()

    def _daily_cell(self, row: Dict[str, str], col_id: str) -> str:
        if col_id in ("total_ml", "task_ml", "manual_ml"):
            return self._history_water_cell(row, col_id)
        if col_id == "day":
            return dashboard.weekday_label(row.get("date", ""))
        if col_id == "status":
            if row.get("_missing"):
                return "No daily record"
            if not daily_log.is_iso_date(row.get("date", "")):
                return "Invalid date"
            if self._water_daily.conflict(row.get("animal_id", ""), row["date"]):
                return "Daily record conflict"
            return daily_entry.record_status(row) or _label_for(
                SCHEDULE_CHOICES, daily_log.normalize_regime(row.get("water_regime")))
        if row.get("_missing"):
            return row.get(col_id, "") if col_id in ("animal_id", "date") else ""
        if col_id == "wt_delta":
            dv = dashboard.weight_delta(self._water_daily, row.get("animal_id", ""),
                                        row.get("date", ""))
            return "" if dv is None else f"{dv:+.1f}"
        if col_id == "pct_baseline":
            pct = daily_log.compute_pct_baseline(row.get("weight_g", ""),
                                                 row.get("baseline_g", ""))
            if pct is None:
                return ""
            flag = (f" \u00b7 below {dashboard.THRESHOLD_LABEL}"
                    if dashboard.below_threshold(pct) else "")
            return f"{pct * 100:.1f}%{flag}"
        if col_id == "water_method":
            token = daily_log.normalize_method(row.get("water_method"))
            return _label_for(METHOD_CHOICES, token) if token else ""
        return str(row.get(col_id, ""))

    def _daily_row_tags(self, row: Dict[str, str]) -> tuple:
        if row.get("_missing"):
            return ("missing",)
        tags: List[str] = []
        try:
            if dt.date.fromisoformat(row.get("date", "")).weekday() >= 5:
                tags.append("weekend")
        except ValueError:
            pass
        if daily_log.is_ad_lib(row):
            tags.append("adlib")
        pct = daily_log.compute_pct_baseline(row.get("weight_g", ""),
                                             row.get("baseline_g", ""))
        if dashboard.below_threshold(pct):
            tags.append("below")
        return tuple(tags)

    # ------------------------------------------------------------- water
    def _read_daily_evidence(self) -> None:
        """Use one strict daily snapshot for history and chart, not the
        loaded edit base: it can be stale or a best-effort empty read."""
        self._history_water_cache = {}
        self._water_daily_problem = ""
        try:
            rows = daily_log.load_rows_for_write(self.daily_path)
        except RecordsFileError as exc:
            rows = []
            self._water_daily_problem = f"daily_log.csv cannot be read safely: {exc}"
        self._water_daily = daily_log.DailyLog(rows, self._normalizer())
        # Refresh just the selected session's figures, never the notes editor.
        if getattr(self, "_current_session_row", None):
            self._render_metrics(self._current_session_row)

    def _invalidate_water(self) -> None:
        """Forget every day account read so far (a save, reload, identity
        decision or Update chart re-reads them)."""
        self._day_rows_cache = {}
        self._read_daily_evidence()
        self._water_read_at = {}
        self.__dict__.pop("_corrections_cache", None)

    def _reread_water(self) -> None:
        """Re-read the recordings and redraw every water figure together: the
        history, the panel beside the form and the Weight & water tab."""
        self._invalidate_water()
        self._rescan_on_disk()
        self._refresh_daily_state()
        self._refresh_status_banner()
        self._refresh_daily_table()
        self._refresh_daily_aside()
        self._refresh_dashboard()

    def _history_water(self, aid: str, date: str
                       ) -> Tuple[Optional[daily_water.DayWater], str]:
        """``(account, why withheld)`` for a history row. Today and the open
        record's date are read from the recordings folders like the panel
        beside the form; other dates use the session list, and a date the
        list is missing recordings of is withheld (no figure), as is a date
        on or after the last folder scan (a window left open overnight)."""
        cache = self.__dict__.setdefault("_history_water_cache", {})
        # Keyed by the day it was read too: nothing read before midnight is
        # reused after it.
        key = (aid, date, _today())
        if key in cache:
            return cache[key]
        open_date = self._daily_key[1] if getattr(self, "_daily_key", None) else ""
        if date in (_today(), open_date):
            result = (self._day_water(aid, date), "")
        else:
            corrections, bad = self._corrections_state()
            if bad:
                result = (None, "identity corrections cannot be read")
            else:
                ignored = self._water_ignored
                problem = today_water.registry_problem(
                    getattr(self, "on_disk_sessions", None),
                    [r.get("session_id", "") for r in self._water_sessions],
                    ignored, date)
                scanned_on = getattr(self, "on_disk_scanned_on", "")
                if (not problem and scanned_on and date >= scanned_on
                        and getattr(self, "on_disk_sessions", None) is not None):
                    problem = NOT_REREAD
                normalize = self._normalizer()
                canonical = (normalize(aid) if normalize else None) or aid
                daily_row, daily_gaps = daily_water.daily_row_for(
                    aid, date, self._water_daily)
                # Keep list-behind and not-re-read dates withheld. Other
                # gaps leave known amounts visible, marked partial (ADR-0340).
                gaps = (problem, self._scan_problems.get(""),
                        self._scan_problems.get(date), self._ignore_problem,
                        self._water_daily_problem)
                result = (daily_water.day_water(
                    aid, date, self._water_sessions, daily_row,
                    self._roster_target(canonical), corrections,
                    evidence_incomplete="; ".join(g for g in gaps if g), normalize=normalize,
                    ignored=ignored, daily_gaps=daily_gaps), problem)
        cache[key] = result
        return result

    def _history_water_cell(self, row: Dict[str, str], col_id: str) -> str:
        if not daily_log.is_iso_date(row.get("date", "")):
            return "?"
        aid = daily_log.identity(row.get("animal_id", ""), self._normalizer())
        account, problem = self._history_water(aid, str(row.get("date", "")))
        if account is None:
            return "?"
        if problem == NOT_REREAD:
            return "not re-read"
        if problem:
            return ("list behind" if getattr(self, "on_disk_sessions", None)
                    is not None else "folders offline")
        if col_id == "task_ml":
            return f"{account.task_ml:.2f}" if account.session_ids else ""
        if col_id == "manual_ml":
            return f"{account.manual_ml:.2f}" if account.session_ids else ""
        if not account.session_ids and row.get("_missing") and not account.partial:
            return ""
        return f"{account.total_ml:.2f}" + (" \u00b7 partial" if account.partial else "")

    def _refresh_daily_aside(self) -> None:
        if not hasattr(self, "d_aside"):
            return
        for w in self.d_aside.winfo_children():
            w.destroy()
        if not self._daily_key:
            self.d_aside_title.configure(text="Saved water")
            return
        aid, date = self._daily_key
        self.d_aside_title.configure(
            text=f"Saved water \u00b7 {aid} \u00b7 {day_label(date, False)}")
        account = self._day_water(aid, date)
        # The saved amounts come from the file as now, like the total.
        try:
            file_rows = daily_log.load_rows_for_write(self.daily_path)
            unreadable = False
        except RecordsFileError:
            file_rows, unreadable = [], True
        saved_row, row_gaps = daily_water.daily_row_for(
            aid, date, file_rows, self._normalizer())
        saved = saved_row or {}
        read = ttk.Frame(self.d_aside)
        read.pack(side="top", fill="x", pady=(0, 4))
        read_at = self.__dict__.get("_water_read_at", {}).get(date, "")
        ttk.Label(read, foreground="#555", text=(
            f"Recordings read at {read_at}" if read_at else "")).pack(side="left")
        ttk.Button(read, text="Re-read recordings",
                   command=self._reread_water).pack(side="right")

        def pair(label: str, value: str, bold: bool = False,
                 colour: str = "#000") -> None:
            line = ttk.Frame(self.d_aside)
            line.pack(side="top", fill="x")
            ttk.Label(line, text=label).pack(side="left")
            ttk.Label(line, text=value, foreground=colour,
                      font=("Segoe UI", 11 if bold else 9,
                            "bold" if bold else "normal")).pack(side="right")

        def saved_ml(field: str) -> str:
            if unreadable:
                return "Unknown (daily table unreadable)"
            if row_gaps:
                return "Unknown (check daily records)"
            raw = str(saved.get(field, "") or "").strip()
            return f"{raw} mL" if raw else "Not entered"

        n = len(account.session_ids)
        pair("Sessions found", str(n) if n else "None")
        if n:
            pair("Task rewards (mL, est.)", f"{account.task_ml:.2f}")
            pair("Manual rewards (mL, est.)", f"{account.manual_ml:.2f}")
        pair(FIELD_LABELS["supp_water_ml"], saved_ml("supp_water_ml"))
        pair(FIELD_LABELS["bottle_water_ml"], saved_ml("bottle_water_ml"))
        for f, unit in (("supp_access_min", " min"), ("water_on", ""),
                        ("water_off", "")):
            raw = str(saved.get(f, "") or "").strip()
            if raw:
                pair(FIELD_LABELS[f], raw + unit)
        if account.uncredited_ml:
            pair("Not credited (other liquid)", f"\u2212{account.uncredited_ml:.2f}")
        if saved_row is None and not row_gaps and not unreadable:
            ttk.Label(self.d_aside, foreground="#9a6700", wraplength=380,
                      justify="left", text=(
                          "No daily record saved for this date. A missing record "
                          "does not establish what was given.")).pack(
                side="top", anchor="w", pady=(2, 0))
        partial = account.partial_gaps
        ttk.Separator(self.d_aside).pack(side="top", fill="x", pady=4)
        pair("Total water (mL)", f"{account.total_ml:.2f}"
             + (" \u00b7 partial" if partial else ""), bold=True,
             colour="#9a6700" if partial else "#000")
        if partial:
            ttk.Label(self.d_aside, foreground="#9a6700", wraplength=380,
                      justify="left", text="Known amounts only: " + "; ".join(
                          daily_water.gap_words(g) for g in partial) + ".").pack(
                side="top", anchor="w")
        pair("Daily target", f"{account.target_ml:g} mL"
             if account.target_ml is not None else "Not set")
        if date == _today():
            if account.supplement_ml is not None:
                pair("Estimated remaining supplement (mL)",
                     f"{account.supplement_ml:.2f}", bold=True, colour="#1a7f37")
                ttk.Label(self.d_aside, foreground="#555", wraplength=380,
                          justify="left", text=(
                              "Daily target minus the amount accounted for. "
                              "Record what was actually given.")).pack(
                    side="top", anchor="w")
            else:
                ttk.Label(self.d_aside, foreground="#9a6700", wraplength=380,
                          justify="left", text=(
                              "Remaining supplement unavailable: "
                              + "; ".join(account.reasons()) + ".")).pack(
                    side="top", anchor="w", pady=(2, 0))
        else:
            ttk.Label(self.d_aside, foreground="#555", wraplength=380,
                      justify="left", text=(
                          "Historical record only. No remaining supplement is "
                          "shown for a day other than today.")).pack(
                side="top", anchor="w", pady=(2, 0))
        self.d_aside_draft = ttk.Label(self.d_aside, foreground="#9a6700",
                                       wraplength=380, justify="left", text="")
        self.d_aside_draft.pack(side="top", anchor="w", pady=(4, 0))
        self._refresh_aside_draft_note()

    def _refresh_aside_draft_note(self) -> None:
        label = getattr(self, "d_aside_draft", None)
        if label is None or not label.winfo_exists():
            return
        edited = any(c.field in WATER_FIELDS for c in self._daily_changes())
        label.configure(text="Unsaved water edits are not included." if edited else "")

    # ------------------------------------------------------------- today
    def _refresh_today_strip(self) -> None:
        for w in self.d_today.winfo_children():
            w.destroy()
        today = _today()
        ttk.Label(self.d_today, text=f"Today \u00b7 {day_label(today, False)}",
                  font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 8))
        if not self.animal_ids:
            ttk.Label(self.d_today, foreground="#9C0006", text=(
                getattr(self, "roster_problem", "") or
                "No animals in this view. Add them on the Animal roster tab."
            )).pack(side="left")
            return
        for aid in self.animal_ids:
            row = self._water_daily.for_date(aid, today)
            if self._water_daily_problem:
                status = "Daily table unreadable"
            elif self._water_daily.conflict(aid, today):
                status = "Daily record conflict"
            else:
                status = daily_entry.record_status(row)
            if not status:
                w = dashboard.weight_status(self._water_daily, aid, today)
                status = f"{row.get('weight_g')} g"
                if w["below_threshold"]:
                    status += f" \u00b7 below {dashboard.THRESHOLD_LABEL}"
            ttk.Button(self.d_today, text=f"{aid} \u00b7 {status}",
                       command=lambda a=aid: self._request_daily_key(a, today)
                       ).pack(side="left", padx=(0, 4))


class _MergeRefused(Exception):
    def __init__(self, result: daily_entry.MergeResult) -> None:
        super().__init__("merge refused")
        self.result = result
