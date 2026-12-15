"""Records Manager Roster buttons and the "Show retired" toggle, without a
window (docs/decisions/0242). Headless:
python -m unittest test_records_manager_roster."""

import unittest
from unittest import mock

from tmaze.core.records import animals
from tmaze.ui import records_manager as RM


class _Var:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class FakeManager:
    """Just the attributes the roster and toggle methods touch."""

    _roster_form_record = RM.RecordsManager._roster_form_record
    _stage_roster = RM.RecordsManager._stage_roster
    _roster_add = RM.RecordsManager._roster_add
    _roster_rename = RM.RecordsManager._roster_rename
    _on_toggle_retired = RM.RecordsManager._on_toggle_retired

    def __init__(self):
        self.roster = animals.normalize_records([
            {"id": "600", "aliases": ["Rat 600"], "reward_ul": 70.0,
             "implanted": True, "task_preset": "700"},
            {"id": "601", "active": False}])
        self.saved_roster = list(self.roster)
        self._roster_selected_id = ""
        self.r_id, self.r_aliases, self.r_dob = _Var(), _Var(), _Var()
        self.r_cue = _Var(RM._CUE_DEFAULT)
        self.r_water, self.r_reward, self.r_cohort = _Var(), _Var(), _Var()
        self.r_preset = _Var("")
        self.r_active = _Var(True)
        self.status = ""
        self.prefs = {}
        self.show_retired = False
        self.show_retired_var = _Var(False)
        self.all_animal_ids = ["600", "601"]
        self.d_animal = {}

    def select(self, rid):
        """What clicking a row does: load it into the form."""
        rec = next(r for r in self.roster if r["id"] == rid)
        self._roster_selected_id = rid
        self.r_id.set(rid)
        self.r_aliases.set(", ".join(rec["aliases"]))
        self.r_reward.set(RM._num_label(rec.get("reward_ul")))
        self.r_preset.set(rec.get("task_preset", ""))
        self.r_active.set(not animals.marked_retired(rec))

    def ids(self):
        return [r["id"] for r in self.roster]

    def _refresh_roster(self):
        pass

    def _set_status(self, text):
        self.status = text

    def _save_prefs(self, **kw):
        self.prefs.update(kw)

    def _sync_filter_values(self):
        pass

    def _refresh_daily_table(self):
        pass

    def _refresh_dashboard(self):
        pass


class TestRosterButtons(unittest.TestCase):
    def setUp(self):
        self.m = FakeManager()
        patcher = mock.patch.object(RM, "messagebox")
        self.box = patcher.start()
        self.addCleanup(patcher.stop)

    def test_add_with_a_new_id_on_a_selected_rat_adds_a_rat(self):
        self.m.select("600")
        self.m.r_id.set("701")
        self.m.r_aliases.set("")
        self.m._roster_add()
        self.assertEqual(self.m.ids(), ["600", "601", "701"])
        self.box.askyesno.assert_not_called()
        new = next(r for r in self.m.roster if r["id"] == "701")
        self.assertEqual(new["reward_ul"], 70.0)      # copied from the form
        self.assertIs(new["implanted"], False)        # hidden field not copied

    def test_add_with_the_same_id_updates_and_keeps_hidden_fields(self):
        self.m.select("600")
        self.m.r_reward.set("60")
        self.m._roster_add()
        rec = next(r for r in self.m.roster if r["id"] == "600")
        self.assertEqual(rec["reward_ul"], 60.0)
        self.assertIs(rec["implanted"], True)

    def test_rename_asks_with_no_as_the_default(self):
        self.box.askyesno.return_value = True
        self.m.select("600")
        self.m.r_id.set("700")
        self.m._roster_rename()
        self.assertEqual(self.box.askyesno.call_args.kwargs["default"],
                         self.box.NO)
        self.assertEqual(self.m.ids(), ["601", "700"])
        rec = next(r for r in self.m.roster if r["id"] == "700")
        self.assertIn("600", rec["aliases"])
        self.assertIs(rec["implanted"], True)
        self.assertIn("600 -> 700", self.m.status)

    def test_declined_rename_changes_nothing(self):
        self.box.askyesno.return_value = False
        self.m.select("600")
        self.m.r_id.set("700")
        self.m._roster_rename()
        self.assertEqual(self.m.ids(), ["600", "601"])

    def test_rename_refuses_without_a_selection_or_onto_an_existing_rat(self):
        self.m.r_id.set("700")
        self.m._roster_rename()
        self.m.select("600")
        self.m.r_id.set("601")
        self.m._roster_rename()
        self.box.askyesno.assert_not_called()
        self.assertEqual(self.m.ids(), ["600", "601"])


class TestCuedPresetCell(unittest.TestCase):
    """The Roster form's cued-preset drop-down (docs/decisions/0275)."""

    def setUp(self):
        self.m = FakeManager()
        patcher = mock.patch.object(RM, "messagebox")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _rec(self, rid):
        return next(r for r in self.m.roster if r["id"] == rid)

    def test_an_edit_keeps_the_cell_and_the_form_can_change_it(self):
        self.m.select("600")
        self.m.r_reward.set("60")
        self.m._roster_add()
        self.assertEqual(self._rec("600")["task_preset"], "700")
        self.m.r_preset.set("template_tones")
        self.m._roster_add()
        self.assertEqual(self._rec("600")["task_preset"], "template_tones")
        self.m.r_preset.set("")
        self.m._roster_add()
        self.assertEqual(self._rec("600")["task_preset"], "")

    def test_selecting_a_row_keeps_a_number_like_name_as_text(self):
        """Tk returns the cell "007" as the number 7; the form must still
        load "007" (from the roster record), or a Save would rename it."""
        self.m.roster[0]["task_preset"] = "007"

        class _Tree:
            def selection(self):
                return ("row",)

            def item(self, _row, _what):
                return (600, "Rat 600", "", "", RM._CUE_DEFAULT, "", 70,
                        7, "", "active")

        self.m.r_tree = _Tree()
        RM.RecordsManager._load_selected_roster(self.m)
        self.assertEqual(self.m.r_preset.get(), "007")

    def test_choices_keep_a_name_the_file_lacks(self):
        self.assertEqual(RM._preset_choices(["b", "a"]), ["", "a", "b"])
        self.assertEqual(RM._preset_choices(["a"], "700"), ["", "a", "700"])
        self.assertEqual(RM._preset_choices(["a"], "a"), ["", "a"])

    def test_note_says_what_arm_will_do(self):
        self.assertIn("phase3.json", RM._preset_note("", ["a"]))
        self.assertIn("refuse to arm", RM._preset_note("700", ["a"]))
        self.assertIn("laid over", RM._preset_note("a", ["a"]))
        for name in ("pilot_auditory_am", "pilot_auditory_tones"):
            note = RM._preset_note(name, [name])
            self.assertIn("Files refuses Arm", note)
            self.assertIn("Tab ignores presets", note)
        self.assertIn("cannot be used", RM._preset_note("a", [], "bad JSON"))

    def test_change_log_rows_include_cue_side_and_preset(self):
        rows = RM.RecordsManager._roster_as_rows(animals.normalize_records([
            {"id": "600", "high_tone_is_left": True, "task_preset": "700"},
            {"id": "601", "high_tone_is_left": False},
            {"id": "602"}]))
        self.assertEqual([(r["high_tone_is_left"], r["task_preset"])
                          for r in rows],
                         [("true", "700"), ("false", ""), ("", "")])


class TestShowRetiredToggle(unittest.TestCase):
    def test_toggle_lists_retired_rats_and_saves_the_pref(self):
        m = FakeManager()
        m.show_retired_var.set(True)
        m._on_toggle_retired()
        self.assertEqual(m.d_animal["values"], ["600", "601"])
        self.assertEqual(m.prefs, {"show_retired": True})
        m.show_retired_var.set(False)
        m._on_toggle_retired()
        self.assertEqual(m.d_animal["values"], ["600"])
        self.assertEqual(m.prefs, {"show_retired": False})

    def test_daily_lists_follow_the_saved_roster_not_unsaved_edits(self):
        m = FakeManager()
        m.roster = [dict(r, active=False) for r in m.roster]   # staged only
        m._on_toggle_retired()
        self.assertEqual(m.d_animal["values"], ["600"])


class _Banner:
    def __init__(self):
        self.foreground = None

    def configure(self, foreground=None):
        self.foreground = foreground


class FakeBannerManager:
    """Just what the top banner reads."""

    _refresh_status_banner = RM.RecordsManager._refresh_status_banner

    def __init__(self, roster_problem):
        self.roster_problem = roster_problem
        self.registry_rows, self.on_disk_sessions = [], []
        self.ignored_sessions = set()
        self.banner_var, self.banner = _Var(), _Banner()

    def _excel_has_unsynced_edits(self):
        return False

    def _registry_built_str(self):
        return "never"

    def _refresh_git_label(self):
        pass


class TestRosterProblemBanner(unittest.TestCase):
    """docs/decisions/0258: no guessed 600/601/602 roster; the banner says why
    the list is empty."""

    def test_problem_leads_the_banner_in_red(self):
        m = FakeBannerManager("animals.json not found at X: no rats listed")
        m._refresh_status_banner()
        self.assertTrue(m.banner_var.get().startswith("animals.json not found at X"))
        self.assertIn("Registry:", m.banner_var.get())
        self.assertEqual(m.banner.foreground, "#b00020")

    def test_no_problem_leaves_the_banner_as_before(self):
        m = FakeBannerManager("")
        m._refresh_status_banner()
        self.assertTrue(m.banner_var.get().startswith("Registry:"))
        self.assertEqual(m.banner.foreground, "#555")

    def test_zero_rats_empty_lists_and_no_daily_save(self):
        """With animals.json missing the daily views list nobody and a Daily
        row can't be saved (the animal box is read-only, a blank id is refused)."""
        m = FakeManager()
        m.roster, m.saved_roster, m.all_animal_ids = [], [], []
        m._on_toggle_retired()
        self.assertEqual(m.d_animal["values"], [])

        m.animal_ids, m.dash_rat_show = [], {"600": object()}
        RM.RecordsManager._sync_dash_toggles(m)
        self.assertEqual(m.dash_rat_show, {})

        m.operator_var, m.operators = _Var("RJ"), ["RJ"]
        m._require_operator = lambda: RM.RecordsManager._require_operator(m)
        m.d_vars = {f: _Var("") for f in RM.daily_log.FIELDS}
        m.d_vars["date"].set("2026-12-07")
        m.d_vars["weight_g"].set("350")
        with mock.patch.object(RM, "messagebox") as box:
            RM.RecordsManager._save_daily(m)   # would need more attributes past the check
        box.showwarning.assert_called_once()
        self.assertEqual(box.showwarning.call_args.args[0], "Can't save this row")
        self.assertIn("animal", box.showwarning.call_args.args[1].lower())

    def test_no_fallback_roster_in_the_code(self):
        with open(RM.__file__, encoding="utf-8") as fh:
            self.assertNotIn('["600", "601", "602"]', fh.read())


if __name__ == "__main__":
    unittest.main()
