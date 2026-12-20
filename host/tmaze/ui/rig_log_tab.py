"""
rig_log_tab.py - the Records Manager's "Rig log" tab (thin Tk shell).

Shows and edits the rig-wide notes log (``tmaze.core.records.rig_log``,
docs/decisions/0235): a filterable table of notes - open bugs highlighted -
and an editor to add, edit, resolve, reopen or delete a note, plus a small
dialog to edit the category list.

Every action checks the note the operator saw against a strict re-read, then
saves with that read's modification time and logs the per-field differences.
These protect different intervals: editing and publication (ADRs 0346, 0341).

Kept out of ``records_manager.py`` so that file does not grow (CONTRIBUTING:
"a growing shell is a smell"); the manager only creates the tab and passes in
its operator check, change-log writer and status line.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, List, Optional

from tmaze.core.records import RecordsFileError, file_mtime, rig_log
from tmaze.core.records.rig_log import RigLog, RigNote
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
        self._original: Optional[RigNote] = None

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
        self._show_note(None)

    # ------------------------------------------------------------ refresh
    def reload(self, *, discard: bool = False) -> bool:
        """Only the manager's confirmed Reload may replace a draft (ADR-0346)."""
        dirty = self.has_unsaved()
        if dirty and discard:
            try:
                self.log = rig_log.load_for_write(self.path)
            except (RecordsFileError, OSError) as exc:
                messagebox.showerror("Rig note kept", f"Could not reload the rig log:\n{exc}")
                return False
        else:
            self.log = rig_log.load(self.path)
        if not dirty or discard:
            self._show_note(self.log.get(self._editing_id) if self._editing_id else None)
        self._refresh_log()
        return True

    def _refresh_log(self) -> None:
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
        self._restore_selection()

    def _restore_selection(self) -> None:
        if self._editing_id and self.tree.exists(self._editing_id):
            self.tree.selection_set(self._editing_id)
        elif self.tree.selection():
            self.tree.selection_remove(*self.tree.selection())

    # ------------------------------------------------------------- editor
    @property
    def _editing_id(self) -> Optional[str]:
        return self._original.id if self._original else None

    def _fields(self) -> tuple[str, ...]:
        return (self.e_category.get(), self.e_animals.get(), self.e_from.get(),
                self.e_to.get(), self.e_text.get("1.0", "end-1c"))

    def has_unsaved(self) -> bool:
        return self._fields() != self._shown_fields

    def draft_label(self) -> str:
        return f"Rig note {self._editing_id}" if self._editing_id else "New rig note"

    def _can_discard(self) -> bool:
        return not self.has_unsaved() or messagebox.askyesno(
            "Discard unsaved rig note?", f"{self.draft_label()} has unsaved edits. "
            "Discard them?", default="no")

    def _clear_editor(self) -> None:
        if self._can_discard():
            self._show_note(None)
            self._restore_selection()

    def _on_select(self) -> None:
        sel = self.tree.selection()
        # Rebuilding the table queues selection events *after* the redraw.
        # Reselecting the editor's own row must never refill its fields.
        if not sel or sel[0] == self._editing_id:
            return
        if not self._can_discard():
            self._restore_selection()
            return
        self._show_note(self.log.get(sel[0]))

    def _show_note(self, note: Optional[RigNote]) -> None:
        # Display logs are replaced, never edited in place. Keep this original
        # even if a category refresh replaces the table while we are typing.
        self._original = note
        self.e_category.set(note.category if note else "")
        for e in (self.e_animals, self.e_from, self.e_to):
            e.delete(0, "end")
        self.e_text.delete("1.0", "end")
        self._sync_buttons()
        if note is None:
            self.editing_var.set("New note")
            self._shown_fields = self._fields()
            return
        self.e_animals.insert(0, ";".join(note.animals))
        self.e_from.insert(0, note.effective_from.replace("T", " ", 1))
        self.e_to.insert(0, (note.effective_to or "").replace("T", " ", 1))
        self.e_text.insert("1.0", note.text)
        self._shown_fields = self._fields()
        who = f" by {note.operator}" if note.operator else ""
        done = (f"; resolved {rig_log.short_time(note.resolved_iso)}"
                f"{' by ' + note.resolved_by if note.resolved_by else ''}"
                if not note.is_open() else "")
        self.editing_var.set(f"Editing {note.id} (written "
                             f"{rig_log.short_time(note.created_iso)}{who}"
                             f"{done})")

    def _sync_buttons(self) -> None:
        note = self._original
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
    def _apply(self, what: str, change: Callable[[RigLog, str], Optional[RigNote]]) -> None:
        """Publish one change; its result is the new editor base (None for delete)."""
        operator = self._require_operator()
        if operator is None:
            return
        try:
            seen = file_mtime(self.path)
            before = rig_log.load_for_write(self.path)
            if self._original and before.get(self._original.id) != self._original:
                raise RecordsFileError(
                    f"{self.draft_label()} was changed or deleted elsewhere. "
                    "Your form was kept. Copy any edits before choosing "
                    "Reload saved records, then compare and reapply them.")
            after = rig_log.parse_jsonl(before.render_jsonl())[0]
            selected = change(after, operator)
            diff = rig_log.changes(before, after)
            if all(field == "edited_iso" for _k, field, _o, _n in diff):
                # A normalized edit (e.g. trailing spaces) needs no write.
                self._show_note(self._original)
                self._set_status("Rig log: nothing changed.")
                return
            rig_log.save(after, self.path, expect_mtime=seen)
        except ValueError as e:
            messagebox.showwarning("Not saved", str(e))
            return
        except RecordsFileError as e:
            messagebox.showerror("Save refused", str(e))
            return
        except OSError as e:
            messagebox.showerror("Save failed", str(e))
            return
        logged = self._log_changes(diff, operator, SOURCE, rig_log.CHANGELOG_FILE)
        self.log = after
        self._show_note(selected)
        self._refresh_log()
        warning = "; change log NOT written" if logged is None else ""
        self._set_status(f"Rig log: {what}{warning}.")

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
            self._apply("note added", lambda log, operator: log.add(
                text, category=category, operator=operator,
                created_iso=_stamp(), effective_from=start or None,
                effective_to=end or None, animals=animals))
            return
        self._apply("note saved", lambda log, _op: log.edit(
            nid, edited_iso=_stamp(), text=text, category=category,
            effective_from=start or None, effective_to=end or None,
            clear_end=not end, animals=animals))

    def _saved_note_id(self) -> Optional[str]:
        if self.has_unsaved():
            messagebox.showwarning(
                "Unsaved rig note", "Save your edits or reload the saved records "
                "before changing the note's status or deleting it.")
            return None
        return self._editing_id

    def _on_resolve(self) -> None:
        nid = self._saved_note_id()
        if nid:
            self._apply("note resolved", lambda log, op: log.resolve(
                nid, resolved_iso=_stamp(), resolved_by=op))

    def _on_reopen(self) -> None:
        nid = self._saved_note_id()
        if nid:
            self._apply("note reopened", lambda log, _op: log.reopen(nid))

    def _on_delete(self) -> None:
        nid = self._saved_note_id()
        if not nid or not messagebox.askyesno(
                "Delete note?",
                "Delete this note? It stays in records_changes.csv and git "
                "history, but no longer links to any session. To record that "
                "a problem was fixed, use 'Mark resolved' instead.",
                default="no"):
            return

        def delete(log: RigLog, _op: str) -> None:
            log.delete(nid)

        self._apply("note deleted", delete)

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
