"""Records Manager Roster buttons and the "Show retired" toggle, without a
window (docs/decisions/0242). Headless:
python -m unittest test_records_manager_roster."""

import json
import os
import tempfile
import unittest
from unittest import mock

from tmaze.core.records import animals, daily_entry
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
    _for_profile = RM.RecordsManager._for_profile
    _in_profile = RM.RecordsManager._in_profile
    _owned_now = RM.RecordsManager._owned_now
    _session_rows_filtered = RM.RecordsManager._session_rows_filtered
    experimenter = ""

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
        self.r_experimenter = _Var("")
        self.r_active = _Var(True)
        self.profile_ids = None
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
        self.r_experimenter.set(rec.get("experimenter", ""))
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
                        7, "", "", "active")

        self.m.r_tree = _Tree()
        self.m._roster_items = {"600": "row"}
        RM.RecordsManager._load_selected_roster(self.m, rebind=True)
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
            self.assertIn("when Procedure is blank", note)
            self.assertIn("cue mapping", note)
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


class TestExperimenterProfileViews(unittest.TestCase):
    """Under an experimenter profile the daily and session views list only
    that person's rats; the Roster tab still edits every rat
    (docs/decisions/0319)."""

    def _save_roster(self, owners):
        """Write the roster file as the Roster tab would: rat -> experimenter."""
        with open(self.animals_path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 7, "animals": [
                {"id": rid, "experimenter": owner,
                 "aliases": ["Rat 602"] if rid == "602" else []}
                for rid, owner in owners.items()]}, fh)

    def _manager(self, profile_ids):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.animals_path = os.path.join(tmp.name, "animals.json")
        self._save_roster({"600": "GY", "601": "RJ", "602": "gy"})
        m = FakeManager()
        m.animals_path = self.animals_path
        m.roster = animals.load_records(self.animals_path)
        m.saved_roster = list(m.roster)
        m.profile_ids = profile_ids
        m.experimenter = "GY" if profile_ids is not None else ""
        return m

    def test_a_rat_reassigned_after_loading_is_not_saved_or_estimated(self):
        """Another window moves 600 to RJ; this GY window declined to reload,
        so its loaded lists still show 600 (docs/decisions/0319)."""
        m = self._manager(["600", "602"])
        self._save_roster({"600": "RJ", "601": "RJ", "602": "gy"})
        self.assertTrue(m._in_profile("600"))            # the stale view
        saved = animals.load_records_for_write(m.animals_path)
        with self.assertRaisesRegex(daily_entry.OutsideProfile, "Reload"):
            daily_entry.registry_for_edit("600", m.saved_roster, saved, "GY")
        daily_entry.registry_for_edit("602", m.saved_roster, saved, "GY")
        m.daily_path = os.path.join(os.path.dirname(self.animals_path), "daily.csv")
        m._roster_target = lambda aid, roster=None: 8.0
        m.__dict__["_day_rows_cache"] = {
            ("2026-12-17", RM._today_iso()): ([], [])}
        with mock.patch.object(RM.today_water, "today") as today:
            RM.RecordsManager._day_water(m, "600", "2026-12-17")
            self.assertIn("no longer assigned", today.call_args.kwargs["extra_problems"][0])
            RM.RecordsManager._day_water(m, "602", "2026-12-17")
            self.assertEqual(today.call_args.kwargs["extra_problems"], [])
        with open(self.animals_path, "w", encoding="utf-8") as fh:
            fh.write("{broken")
        self.assertFalse(m._owned_now("602"))

    def test_daily_list_shows_only_the_profiles_rats(self):
        m = self._manager(animals.experimenter_ids(
            animals.normalize_records([{"id": "600", "experimenter": "GY"},
                                       {"id": "602", "experimenter": "gy"}]),
            "GY"))
        m._on_toggle_retired()
        self.assertEqual(m.d_animal["values"], ["600", "602"])

    def test_no_profile_lists_every_rat(self):
        m = self._manager(None)
        m._on_toggle_retired()
        self.assertEqual(m.d_animal["values"], ["600", "601", "602"])

    def test_session_list_keeps_only_the_profiles_rats_aliases_included(self):
        m = self._manager(["600", "602"])
        m.ignored_sessions = set()
        m.annot_rows = [{"session_id": "601_b", "animal": "601", "date": "d"}]
        m.registry_rows = [
            {"session_id": "600_a", "animal": "600", "date": "d"},
            {"session_id": "601_a", "animal": "601", "date": "d"},
            {"session_id": "602_a", "animal": "Rat 602", "date": "d"}]
        m.s_filter = _Var("All")
        ids = [r["session_id"] for r in m._session_rows_filtered()]
        self.assertEqual(sorted(ids), ["600_a", "602_a"])

    def test_roster_form_sets_and_loads_the_experimenter(self):
        m = self._manager(["600", "602"])
        with mock.patch.object(RM, "messagebox"):
            m.select("601")
            self.assertEqual(m.r_experimenter.get(), "RJ")
            m.r_experimenter.set("GY")
            m._roster_add()
        self.assertEqual(
            next(r for r in m.roster if r["id"] == "601")["experimenter"], "GY")

    def _daily_table(self, m, rows, show="All"):
        class _Tree:
            def get_children(self):
                return ()

            def delete(self, *items):
                pass

            def insert(self, parent, index, values, tags):
                return f"i{index}{len(m._daily_row_by_iid)}"

        m.d_tree, m.d_filter, m.daily_rows = _Tree(), _Var(show), rows
        m._daily_cell = lambda row, col: ""
        m._daily_row_tags = lambda row: ()
        RM.RecordsManager._refresh_daily_table(m)
        return sorted(r["animal_id"] for r in m._daily_row_by_iid.values())

    def test_daily_table_all_shows_only_the_profiles_rats(self):
        rows = [{"animal_id": "600", "date": "2026-12-17"},
                {"animal_id": "601", "date": "2026-12-17"},
                {"animal_id": "Rat 602", "date": "2026-12-16"},
                {"animal_id": "999", "date": "2026-12-16"}]
        self.assertEqual(self._daily_table(self._manager(["600", "602"]), rows),
                         ["600", "Rat 602"])
        self.assertEqual(self._daily_table(self._manager(["600", "602"]), rows,
                                           show="601"), [])
        self.assertEqual(self._daily_table(self._manager([]), rows), [])
        self.assertEqual(len(self._daily_table(self._manager(None), rows)), 4)

    def test_saving_another_experimenters_rat_is_refused(self):
        m = self._manager(["600", "602"])
        for aid in ("601", "999"):
            with self.assertRaisesRegex(daily_entry.OutsideProfile, "GY"):
                daily_entry.registry_for_edit(aid, m.saved_roster, m.roster, "GY")
        registry = daily_entry.registry_for_edit("602", m.saved_roster, m.roster, "GY")
        self.assertEqual(registry.normalize("Rat 602"), "602")
        daily_entry.registry_for_edit("601", m.saved_roster, m.roster, "")

    def test_workbook_builders_read_the_profiles_registry(self):
        calls = []
        m = RM.RecordsManager.__new__(RM.RecordsManager)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        m.records_dir = folder.name
        m.registry_path = r"C:\host\data\phase3_recordings\GY\session_registry.csv"

        def run(name, args):
            calls.append((name, args))
            filename = name.removeprefix("build_").removesuffix(".py") + ".xlsx"
            with open(os.path.join(m.records_dir, filename), "wb") as book:
                book.write(b"report")
            return RM._StepResult(name, True)

        m._run_script = run
        m._build_registry_inprocess = mock.Mock(return_value=mock.Mock(
            ok=True, refused_shrink=False, unknown_animals=[]))
        self.assertTrue(m._do_generate(m._workbook_versions()).ok)
        self.assertTrue(m._do_import("GY").ok)
        training = [args for name, args in calls
                    if name == "build_session_training_log.py"]
        self.assertEqual(len(training), 2)
        for args in training:
            self.assertEqual(args[args.index("--registry") + 1], m.registry_path)

    def test_change_log_rows_include_the_experimenter(self):
        rows = RM.RecordsManager._roster_as_rows(animals.normalize_records([
            {"id": "600", "experimenter": "GY"}, {"id": "601"}]))
        self.assertEqual([r["experimenter"] for r in rows], ["GY", ""])


class _Banner:
    def __init__(self):
        self.foreground = None

    def configure(self, foreground=None):
        self.foreground = foreground


class FakeBannerManager:
    """Just what the top banner reads."""

    _refresh_status_banner = RM.RecordsManager._refresh_status_banner
    _rescan_on_disk = RM.RecordsManager._rescan_on_disk
    _scan_on_disk = RM.RecordsManager._scan_on_disk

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


class TestRecordingInventory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = temp.name
        self.m = FakeBannerManager("")

    def scan(self, *roots):
        with mock.patch.object(RM, "phase3_recordings_roots", return_value=roots), \
                mock.patch.object(RM.session_ignore, "load_ignored_checked",
                                  return_value=(set(), "")):
            self.m._rescan_on_disk()
            self.m._refresh_status_banner()
        return self.m.banner_var.get()

    def test_empty_is_not_offline_and_rescan_clears_warning(self):
        missing = os.path.join(self.root, "missing")
        self.assertIn("recording folder missing", self.scan(missing))
        self.assertIsNone(self.m.on_disk_sessions)
        self.assertIn("scan incomplete", self.scan(self.root, missing))
        self.assertIn("", self.m._scan_problems)
        self.assertEqual(self.m.banner.foreground, "#9a6700")
        self.assertNotIn("could not be reached", self.scan(self.root))
        self.assertEqual(self.m.on_disk_sessions, set())
        self.assertEqual(self.m._scan_problems, {})
        self.assertEqual(self.m.banner.foreground, "#555")

    def test_failed_listing_does_not_hide_unindexed_session(self):
        sid = "812_20261219_111111"
        bundle = os.path.join(self.root, sid)
        os.mkdir(bundle)
        self.assertIn("unreadable session", self.scan(self.root))
        self.assertEqual(set(self.m._scan_problems), {"2026-12-19"})
        with open(os.path.join(bundle, f"session_{sid}.json"), "w") as f:
            json.dump({}, f)
        scan = RM.session_registry.scan_with_problems
        with mock.patch.object(RM.session_registry, "scan_with_problems",
                               side_effect=[scan(self.root), PermissionError("denied")]):
            banner = self.scan(self.root, "archive")
        self.assertIn("recording folder inaccessible", banner)
        self.assertIn("outdated: 1", banner)
        self.assertEqual(self.m.on_disk_sessions, {sid})
        self.assertEqual(set(self.m._scan_problems), {""})

    def test_present_manifest_must_be_readable_json_even_if_already_indexed(self):
        sid = "812_20261219_111111"
        self.m.registry_rows = [{"session_id": sid}]
        folder = os.path.join(self.root, sid)
        os.mkdir(folder)
        path = os.path.join(folder, f"session_{sid}.json")
        for contents in ("{", "[]", "null"):
            with open(path, "w") as f:
                f.write(contents)
            self.assertIn("scan incomplete", self.scan(self.root))
            self.assertIn(sid, self.m._scan_problems["2026-12-19"])
        with open(path, "w") as f:
            json.dump({"session_id": sid}, f)
        with mock.patch("builtins.open", side_effect=PermissionError("locked")):
            self.assertIn("scan incomplete", self.scan(self.root))
        self.assertNotIn("scan incomplete", self.scan(self.root))
        self.assertEqual(self.m.on_disk_sessions, {sid})

    def test_empty_but_already_indexed_stays_incomplete(self):
        self.m.registry_rows = [{"session_id": "812_20261219_111111"}]
        self.assertIn("scan incomplete", self.scan(self.root))
        self.assertIn("", self.m._scan_problems)


class TestRosterProblemBanner(unittest.TestCase):
    """docs/decisions/0258: no guessed 600/601/602 roster; the banner says why
    the list is empty."""

    def test_problem_leads_the_banner_in_red(self):
        m = FakeBannerManager("animals.json not found at X: no rats listed")
        m._refresh_status_banner()
        self.assertTrue(m.banner_var.get().startswith("animals.json not found at X"))
        self.assertIn("Session list:", m.banner_var.get())
        self.assertEqual(m.banner.foreground, "#b00020")

    def test_no_problem_leaves_the_banner_as_before(self):
        m = FakeBannerManager("")
        m._refresh_status_banner()
        self.assertTrue(m.banner_var.get().startswith("Session list:"))
        self.assertEqual(m.banner.foreground, "#555")

    def test_unreachable_folders_are_named_not_shown_as_an_empty_list(self):
        m = FakeBannerManager("")
        m.on_disk_sessions = None
        m._refresh_status_banner()
        self.assertIn("recording folders could not be reached",
                      m.banner_var.get())
        self.assertEqual(m.banner.foreground, "#9a6700")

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
        with mock.patch.object(RM, "messagebox") as box, \
                mock.patch("tmaze.ui.records_daily_tab.messagebox", box):
            RM.RecordsManager._save_daily(m)   # would need more attributes past the check
        box.showwarning.assert_called_once()
        self.assertEqual(box.showwarning.call_args.args[0], "Can't save this row")
        self.assertIn("animal", box.showwarning.call_args.args[1].lower())

    def test_no_fallback_roster_in_the_code(self):
        with open(RM.__file__, encoding="utf-8") as fh:
            self.assertNotIn('["600", "601", "602"]', fh.read())


if __name__ == "__main__":
    unittest.main()
