"""
rig_log_tab.py - the Records Manager's "Rig log" tab (thin Tk shell).

Shows and edits the rig-wide notes log (``tmaze.core.records.rig_log``,
docs/decisions/0235): a filterable table of notes - open bugs highlighted -
and an editor to add, edit, resolve, reopen or delete a note, plus a small
dialog to edit the category list.

Every action re-reads the file with the strict reader, applies the one change,
logs the per-field differences to ``records_changes.csv`` and saves with the
modification time it just read. So an action always lands on the current file,
even if another Records Manager saved in between, and two saves racing within
the same instant are refused rather than one overwriting the other (ADR-0155).

Kept out of ``records_manager.py`` so that file does not grow (CONTRIBUTING:
"a growing shell is a smell"); the manager only creates the tab and passes in
its operator check, change-log writer and status line.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, List, Optional

from tmaze.core.records import RecordsFileError, file_mtime, rig_log
from tmaze.core.records.rig_log import RigLog
from tmaze.core.timeutil import now_iso

TAB_TITLE = "Rig log"
SOURCE = "records_manager rig_log"

_ALL = "(all)"
_STATUS_CHOICES = ("open", "resolved", _ALL)
_OPEN_BUG_BG = "#FFC7CE"
_RESOLVED_FG = "#777"
_HEADINGS = {"status": "Status", "category": "Category", "period": "Applies",
             "animals": "Animals", "text": "Note", "operator": "Editor"}
_WIDTHS = {"status": 70, "category": 100, "period": 230, "animals": 70,
           "text": 420, "operator": 50}


def _stamp() -> str:
    return now_iso(timespec="seconds")


class RigLogTab:
    """The tab. ``require_operator()`` returns the chosen operator or None
    (after telling the user); ``log_changes(changes, operator, source, file)``
    appends to the records change log; ``set_status(text)`` writes the
    manager's status line."""

    def __init__(self, notebook: ttk.Notebook, *,
                 require_operator: Callable[[], Optional[str]],
                 log_changes: Callable[..., Optional[int]],
                 set_status: Callable[[str], None],
                 path: Optional[str] = None,
                 categories_path: Optional[str] = None) -> None:
        self._require_operator = require_operator
        self._log_changes = log_changes
        self._set_status = set_status
        self.path = path or rig_log.default_rig_log_path()
        self.categories_path = categories_path or \
            rig_log.default_categories_path()
        self.log = RigLog()
        self.categories: List[str] = []
        self._editing_id: Optional[str] = None

        self.frame = ttk.Frame(notebook, padding=8)
        notebook.add(self.frame, text=TAB_TITLE)
        self._build_filters()
        self._build_table()
        self._build_editor()
        # Packed after the editor so a short window shrinks the table, not
        # the editor's buttons.
        self._table_box.pack(side="top", fill="both", expand=True, pady=(4, 6))
        self.reload()

    # ------------------------------------------------------------- layout
    def _build_filters(self) -> None:
        bar = ttk.Frame(self.frame)
        bar.pack(side="top", fill="x")
        ttk.Label(bar, text="Status").pack(side="left")
        self.f_status = ttk.Combobox(bar, values=_STATUS_CHOICES, width=9,
                                     state="readonly")
        self.f_status.set("open")
        self.f_status.pack(side="left", padx=(4, 8))
        ttk.Label(bar, text="Category").pack(side="left")
        self.f_category = ttk.Combobox(bar, width=14, state="readonly")
        self.f_category.pack(side="left", padx=(4, 8))
        ttk.Label(bar, text="Animal").pack(side="left")
        self.f_animal = ttk.Entry(bar, width=6)
        self.f_animal.pack(side="left", padx=(4, 8))
        ttk.Label(bar, text="Applies from").pack(side="left")
        self.f_from = ttk.Entry(bar, width=11)
        self.f_from.pack(side="left", padx=(4, 4))
        ttk.Label(bar, text="through").pack(side="left")
        self.f_to = ttk.Entry(bar, width=11)
        self.f_to.pack(side="left", padx=(4, 8))
        for w in (self.f_status, self.f_category):
            w.bind("<<ComboboxSelected>>", lambda _e: self._refresh_table())
        for w in (self.f_animal, self.f_from, self.f_to):
            w.bind("<Return>", lambda _e: self._refresh_table())
        ttk.Button(bar, text="Filter",
                   command=self._refresh_table).pack(side="left")
        ttk.Button(bar, text="Edit categories...",
                   command=self._edit_categories).pack(side="right")
        self.count_var = tk.StringVar(value="")
        ttk.Label(self.frame, textvariable=self.count_var,
                  foreground="#555").pack(side="top", anchor="w", pady=(4, 0))

    def _build_table(self) -> None:
        box = self._table_box = ttk.Frame(self.frame)
        cols = rig_log.TABLE_COLUMNS
        self.tree = ttk.Treeview(box, columns=cols, show="headings", height=12,
                                 selectmode="browse")
        for c in cols:
            self.tree.heading(c, text=_HEADINGS[c])
            self.tree.column(c, width=_WIDTHS[c], stretch=(c == "text"),
                             anchor="w")
        self.tree.tag_configure("open_bug", background=_OPEN_BUG_BG)
        self.tree.tag_configure("resolved", foreground=_RESOLVED_FG)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_select())

    def _build_editor(self) -> None:
        ed = ttk.LabelFrame(self.frame, text="Rig note", padding=6)
        ed.pack(side="bottom", fill="x")
        row = ttk.Frame(ed)
        row.pack(side="top", fill="x")
        ttk.Label(row, text="Category").pack(side="left")
        self.e_category = ttk.Combobox(row, width=14, state="readonly")
        self.e_category.pack(side="left", padx=(4, 10))
        ttk.Label(row, text="Animals affected (blank = all; e.g. 812;813)").pack(
            side="left")
        self.e_animals = ttk.Entry(row, width=12)
        self.e_animals.pack(side="left", padx=(4, 10))
        row2 = ttk.Frame(ed)
        row2.pack(side="top", fill="x", pady=(4, 0))
        ttk.Label(row2, text="Applies from (blank = now)").pack(side="left")
        self.e_from = ttk.Entry(row2, width=26)
        self.e_from.pack(side="left", padx=(4, 10))
        ttk.Label(row2, text="Applies through (blank = still applies)").pack(
            side="left")
        self.e_to = ttk.Entry(row2, width=26)
        self.e_to.pack(side="left", padx=(4, 0))
        ttk.Label(ed, foreground="#555",
                  text="Dates as YYYY-MM-DD or YYYY-MM-DD HH:MM. A date alone "
                       "means the whole day.").pack(side="top", anchor="w")
        self.e_text = tk.Text(ed, height=4, wrap="word", font="TkDefaultFont")
        self.e_text.pack(side="top", fill="x", pady=(4, 4))
        btns = ttk.Frame(ed)
        btns.pack(side="top", fill="x")
        ttk.Button(btns, text="New rig note",
                   command=self._clear_editor).pack(side="left")
        ttk.Button(btns, text="Save rig note",
                   command=self._on_save).pack(side="left", padx=(6, 0))
        self.b_resolve = ttk.Button(btns, text="Mark as resolved",
                                    command=self._on_resolve)
        self.b_resolve.pack(side="left", padx=(16, 0))
        self.b_reopen = ttk.Button(btns, text="Reopen",
                                   command=self._on_reopen)
        self.b_reopen.pack(side="left", padx=(6, 0))
        self.b_delete = ttk.Button(btns, text="Delete",
                                   command=self._on_delete)
        self.b_delete.pack(side="left", padx=(16, 0))
        self.editing_var = tk.StringVar(value="")
        ttk.Label(btns, textvariable=self.editing_var,
                  foreground="#555").pack(side="right")
        self._clear_editor()

    # ------------------------------------------------------------ refresh
    def reload(self) -> None:
        """Re-read the log and the category list from disk and redraw."""
        self.log = rig_log.load(self.path)
        self.categories = rig_log.load_categories(self.categories_path)
        shown = rig_log.categories_with(self.categories, self.log)
        self.f_category["values"] = [_ALL, *shown]
        if self.f_category.get() not in self.f_category["values"]:
            self.f_category.set(_ALL)
        self.e_category["values"] = shown
        self._refresh_table()

    def _refresh_table(self) -> None:
        status = self.f_status.get()
        category = self.f_category.get()
        notes = self.log.filter(
            status=None if status == _ALL else status,
            category=None if category in ("", _ALL) else category,
            animal=self.f_animal.get().strip() or None,
            start=self.f_from.get().strip() or None,
            end=self.f_to.get().strip() or None)
        self.tree.delete(*self.tree.get_children())
        for n in notes:
            tags = ("open_bug",) if rig_log.is_open_bug(n) else \
                (("resolved",) if not n.is_open() else ())
            self.tree.insert("", "end", iid=n.id, values=rig_log.table_row(n),
                             tags=tags)
        open_bugs = sum(1 for n in self.log.notes() if rig_log.is_open_bug(n))
        self.count_var.set(f"{len(notes)} shown of {len(self.log)}; "
                           f"{open_bugs} open bug{'' if open_bugs == 1 else 's'}")
        if self._editing_id and self.tree.exists(self._editing_id):
            self.tree.selection_set(self._editing_id)

    # ------------------------------------------------------------- editor
    def _clear_editor(self) -> None:
        self._editing_id = None
        if self.tree.selection():
            self.tree.selection_remove(*self.tree.selection())
        self.e_category.set("")
        for e in (self.e_animals, self.e_from, self.e_to):
            e.delete(0, "end")
        self.e_text.delete("1.0", "end")
        self.editing_var.set("New note")
        self._sync_buttons()

    def _on_select(self) -> None:
        sel = self.tree.selection()
        note = self.log.get(sel[0]) if sel else None
        if note is None:
            return
        self._editing_id = note.id
        self.e_category.set(note.category)
        for e, v in ((self.e_animals, ";".join(note.animals)),
                     (self.e_from, note.effective_from.replace("T", " ", 1)),
                     (self.e_to, (note.effective_to or "").replace("T", " ", 1))):
            e.delete(0, "end")
            e.insert(0, v)
        self.e_text.delete("1.0", "end")
        self.e_text.insert("1.0", note.text)
        who = f" by {note.operator}" if note.operator else ""
        done = (f"; resolved {rig_log.short_time(note.resolved_iso)}"
                f"{' by ' + note.resolved_by if note.resolved_by else ''}"
                if not note.is_open() else "")
        self.editing_var.set(f"Editing {note.id} (written "
                             f"{rig_log.short_time(note.created_iso)}{who}"
                             f"{done})")
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        note = self.log.get(self._editing_id) if self._editing_id else None
        self.b_resolve.state(["!disabled"] if note and note.is_open()
                             else ["disabled"])
        self.b_reopen.state(["!disabled"] if note and not note.is_open()
                            else ["disabled"])
        self.b_delete.state(["!disabled"] if note else ["disabled"])

    @staticmethod
    def _typed_time(text: str) -> str:
        """Accept ``YYYY-MM-DD HH:MM`` as typed (ISO wants a ``T``)."""
        s = text.strip()
        return s.replace(" ", "T", 1) if len(s) > 10 else s

    # ------------------------------------------------------------ actions
    def _apply(self, what: str, change: Callable[[RigLog, str], object]
               ) -> bool:
        """Re-read the log, apply ``change(log, operator)``, log and save.
        Returns True if saved."""
        operator = self._require_operator()
        if operator is None:
            return False
        try:
            seen = file_mtime(self.path)
            before = rig_log.load_for_write(self.path)
            after = rig_log.parse_jsonl(before.render_jsonl())[0]
            change(after, operator)
            diff = rig_log.changes(before, after)
            if all(field == "edited_iso" for _k, field, _o, _n in diff):
                self._set_status("Rig log: nothing changed.")
                return False
            rig_log.save(after, self.path, expect_mtime=seen)
        except ValueError as e:
            messagebox.showwarning("Not saved", str(e))
            return False
        except RecordsFileError as e:
            messagebox.showerror("Save refused", str(e))
            return False
        except OSError as e:
            messagebox.showerror("Save failed", str(e))
            return False
        self._log_changes(diff, operator, SOURCE, rig_log.CHANGELOG_FILE)
        self.log = after
        self.reload()
        self._set_status(f"Rig log: {what}.")
        return True

    def _on_save(self) -> None:
        text = self.e_text.get("1.0", "end").strip()
        category = self.e_category.get().strip()
        if not category:
            messagebox.showwarning("Not saved", "Choose a category.")
            return
        if not text:
            messagebox.showwarning("Not saved", "Write the note first.")
            return
        start = self._typed_time(self.e_from.get())
        end = self._typed_time(self.e_to.get())
        animals = self.e_animals.get()
        nid = self._editing_id
        if nid is None:
            created = {}

            def add(log: RigLog, operator: str) -> None:
                created["id"] = log.add(
                    text, category=category, operator=operator,
                    created_iso=_stamp(), effective_from=start or None,
                    effective_to=end or None, animals=animals).id
            if self._apply("note added", add):
                self._editing_id = created.get("id")
                self._refresh_table()
                self._on_select()
            return

        def edit(log: RigLog, _operator: str) -> None:
            if log.edit(nid, edited_iso=_stamp(), text=text,
                        category=category, effective_from=start or None,
                        effective_to=end or None, clear_end=not end,
                        animals=animals) is None:
                raise ValueError("That note is no longer in the file "
                                 "(deleted elsewhere?). Reloaded.")
        if not self._apply("note saved", edit):
            self.reload()

    def _on_resolve(self) -> None:
        nid = self._editing_id
        if nid and self._apply("note resolved", lambda log, op: log.resolve(
                nid, resolved_iso=_stamp(), resolved_by=op)):
            self._on_select()

    def _on_reopen(self) -> None:
        nid = self._editing_id
        if nid and self._apply("note reopened",
                               lambda log, _op: log.reopen(nid)):
            self._on_select()

    def _on_delete(self) -> None:
        nid = self._editing_id
        if not nid or not messagebox.askyesno(
                "Delete note?",
                "Delete this note? It stays in records_changes.csv and git "
                "history, but no longer links to any session. To record that "
                "a problem was fixed, use 'Mark resolved' instead.",
                default="no"):
            return
        if self._apply("note deleted", lambda log, _op: log.delete(nid)):
            self._clear_editor()

    # --------------------------------------------------------- categories
    def _edit_categories(self) -> None:
        dlg = tk.Toplevel(self.frame)
        dlg.title("Rig log categories")
        dlg.transient(self.frame.winfo_toplevel())
        ttk.Label(dlg, padding=(8, 8, 8, 0),
                  text="One category per line. Notes already using a removed "
                       "category keep it.").pack(side="top", anchor="w")
        box = tk.Text(dlg, width=40, height=10)
        box.pack(side="top", fill="both", expand=True, padx=8, pady=6)
        box.insert("1.0", "\n".join(self.categories))

        def save() -> None:
            try:
                rig_log.save_categories(box.get("1.0", "end").splitlines(),
                                        self.categories_path)
            except (ValueError, OSError) as e:
                messagebox.showerror("Not saved", str(e), parent=dlg)
                return
            dlg.destroy()
            self.reload()
            self._set_status("Rig log categories saved.")

        btns = ttk.Frame(dlg, padding=(8, 0, 8, 8))
        btns.pack(side="top", fill="x")
        ttk.Button(btns, text="Save", command=save).pack(side="right")
        ttk.Button(btns, text="Cancel",
                   command=dlg.destroy).pack(side="right", padx=(0, 6))
        dlg.grab_set()
