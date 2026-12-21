"""Camera Task (ADR-0349): real selectors, editors and preview; no rig or records.

Run from host/: python -m unittest tests.test_camera_task_view
"""

import gc
import tkinter as tk
from dataclasses import replace
from tkinter import ttk
from unittest import mock

from tests.test_camera_layout_wiring import _texts
from tests.test_session_plan import AM, HAB, TONES, PlanFiles
from tests.test_session_rules_wiring import _FakePipeline, _FakeTracker, _stub_dialogs, _tk_root
from tmaze import paths
from tmaze.core.records import animals
from tmaze.core.reward import reward_volume
from tmaze.ui import experiment_control as ec, phase3_controller, rules_view
from tmaze.ui.task_view import NO_PROCEDURE, TaskControlView
from tmaze.ui.valve_liquids_view import LiquidDeclarations, ValveLiquids


class CameraTaskTest(PlanFiles):
    def setUp(self):
        super().setUp()
        gc.collect()  # Dispose old Tk variables before creating worker threads.
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        _stub_dialogs(self)
        self.errors = []
        self.root.report_callback_exception = lambda *exc: self.errors.append(exc)
        self.active = False
        self.nav = mock.Mock()
        self.client = mock.Mock()
        self.mode = tk.StringVar(self.root, "Mode: (unknown)")
        self.grid = ValveLiquids({("center", "R2"): "sucrose_10pct"})
        self.liquids = LiquidDeclarations(self.grid)
        for module, name, value in (
                (animals, "animals_json_path", lambda: str(self.roster)),
                (paths, "prefs_path", lambda: self.host / "prefs.json"),
                (reward_volume, "calibration_path", lambda: self.host / "reward_calibration.csv"),
                (rules_view, "RULES_PATH", str(self.host / "rules.json")),
                (rules_view, "SCALE_PATH", str(self.host / "rig_scale.json")),
                (phase3_controller, "PHASE3_PATH", str(self.host / "phase3.json"))):
            patch = mock.patch.object(module, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self.root.update_idletasks()  # Drain pending ttk theme changes before destroying Tk.
        self.assertEqual(self.errors, [])

    def build(self, *, classic=False, profile="", parent=None):
        with mock.patch.object(paths, "active_experimenter_profile_name", return_value=profile):
            task = TaskControlView(
                parent if parent is not None else self.root,
                tracker=_FakeTracker(), pipeline=_FakePipeline(), camera=None,
                send=mock.Mock(return_value=False), session_active=lambda: self.active,
                rules_cls=rules_view.RulesControlView, phase3_cls=phase3_controller.Phase3ControlView,
                roster_path=str(self.roster), open_rig=None if classic else self.nav)
        self.addCleanup(task.close)
        self.task, self.view = task, task.overview
        self.cued = task.phase3
        self.cued.bind_liquid(self.liquids)
        task.rules.bind_liquid(self.liquids)
        task.bind_liquids(self.liquids)
        ec.build_mode_controls(self.root, self.client, self.mode, lambda: self.active,
                               task_overview=self.view)

    def select(self, selection):
        self.task._animal_var.set(selection.animal)
        self.assertTrue(self.task.choose(selection.task, selection.phase))

    def summary(self):
        return "\n".join(_texts(self.view.summary))

    def check_empty(self):
        self.assertIsNone(self.task.choice())
        self.assertEqual(self.task.procedure_problem(), NO_PROCEDURE)
        self.assertEqual(self.task._selector.current(), -1)
        self.assertEqual(self.task._selector.get(), "Choose a procedure…")
        self.assertNotIn(self.task._selector.get(), self.task._selector["values"])
        self.assertFalse(self.view.trials.winfo_manager())
        self.assertNotIn("70 µL", self.summary())

    def test_prompt_is_not_an_option_or_a_roster_or_last_session_default(self):
        self.build()
        self.check_empty()
        self.select(TONES)
        self.task._animal_var.set("601")  # This rat has a preset on the test roster.
        self.check_empty()
        self.assertTrue(self.task.choose("free"))
        self.assertIn("Manual only", self.summary())
        self.task.clear_procedure()  # Session's Stop callback.
        self.check_empty()
        self.assertTrue(self.task.choose("phase3", ""))
        self.assertEqual(self.cued._panel._shown.proposed.procedure, "phase3.json")

    def test_empty_profile_and_dry_run_do_not_pick_an_animal_or_procedure(self):
        self.build(profile="ZZ")
        self.assertEqual(self.task.animal_id(), "")
        self.assertEqual(tuple(self.task._animal_box["values"]), ("000",))
        self.assertIn("No active animals", self.task._roster_status["text"])
        self.task._animal_var.set("000")
        self.check_empty()
        self.assertIn("dry run", self.view.hint["text"])
        self.assertTrue(self.task.choose("phase3", AM.phase))
        self.assertTrue(self.view.dummy.winfo_manager())
        self.cued._dummy_side_var.set("right")
        self.assertIn("Right: 32 Hz AM", self.summary())

    def test_camera_task_uses_the_notebook_width_after_switching_tabs(self):
        # A3: packing the overview alone missed the narrow strip in the real tab.
        notebook = ttk.Notebook(self.root)
        notebook.pack(fill="both", expand=True)
        notebook.add(ttk.Frame(notebook), text="Rig view")
        tab = ttk.Frame(notebook)
        notebook.add(tab, text="Task")
        self.build(profile="ZZ", parent=tab)
        ec._pack_tab_module(self.task.widget(), "Task", 0, camera_layout=True)
        self.task._animal_var.set("000")
        self.root.attributes("-alpha", 0)
        self.root.deiconify()
        for width, height, stacked in ((1904, 1000, False), (960, 720, True),
                                       (1366, 768, False)):
            notebook.select(0)
            self.root.geometry(f"{width}x{height}")
            # Deliver the window manager's resize and tab visibility events.
            self.root.update()
            ec.select_tab(notebook, "Task")
            self.root.update()
            with self.subTest(width=width):
                self.assertTrue(self.task.widget().winfo_ismapped())
                self.assertGreater(self.view.cards.winfo_width(), tab.winfo_width() * .9)
                first, middle, last = self.view.columns
                positions = [w.winfo_x() if not stacked else w.winfo_y()
                             for w in (first, middle, last)]
                self.assertLess(positions[0], positions[1])
                self.assertLess(positions[1], positions[2])
                self.assertEqual(self.view._narrow, stacked)
        self.check_empty()
        self.client.send.assert_not_called()

    def test_mode_uses_reports_only_navigation_never_sends_and_restart_is_guarded(self):
        self.build()
        self.view.open_rig.invoke()
        self.nav.assert_called_once_with()
        self.assertIn("Switch", self.view.free["text"])
        with mock.patch("tkinter.messagebox.askyesno", return_value=False) as confirm:
            self.view.free.invoke()
            confirm.assert_called_once()
            self.client.send.assert_not_called()
            confirm.return_value = True
            self.view.free.invoke()
            self.client.send.assert_called_once_with("MODE,FREE")
            self.assertIn("Switch", self.view.free["text"])
            for mode in ("FREE", "FREEROAM"):
                self.mode.set(ec.mode_readout(mode))
                self.assertIn("Restart", self.view.free["text"])
            self.client.send.reset_mock()
            self.view.free.invoke()
            self.client.send.assert_called_once_with("MODE,FREE")
            self.client.send.reset_mock()

            def start_during_confirmation(*_):
                self.active = True
                return True

            confirm.side_effect = start_during_confirmation
            self.view.free.invoke()
            self.view.free.invoke()  # Recording, including Pause, before the next lock poll.
            self.client.send.assert_not_called()
            self.view.lock(True)
            for widget in (self.view.free, self.task._animal_box, self.task._selector):
                self.assertTrue(widget.instate(["disabled"]))
            self.mode.set(ec.mode_readout("FULLTASK"))
            self.assertIn("Switch", self.view.free["text"])
            self.assertTrue(self.view.free.instate(["disabled"]))

    def test_shaping_edit_undo_and_invalid_liquid_replace_the_displayed_plan(self):
        self.build()
        self.select(HAB)
        rules = self.task.rules
        self.assertIn("365 ms", self.summary())
        self.assertIn("After earned: 1", self.summary())
        self.view.actions.winfo_children()[0].invoke()
        rules._limit_vars["max_minutes"].set("15")
        self.view._back_to_session()
        self.assertIn("15 min", _texts(self.view.summary))
        self.assertNotIn("20 min", _texts(self.view.summary))
        self.assertIn("20 min → 15 min", self.summary())
        rules._panel.table.focus("session_limit.max_minutes")
        rules._panel._buttons[1].invoke()
        self.assertIn("20 min", self.summary())
        self.liquids.set(ValveLiquids())
        self.assertIn("Cannot prepare", self.summary())
        self.assertNotIn("365 ms", self.summary())
        self.liquids.set(self.grid)
        self.assertIn("365 ms", self.summary())

    def test_shaping_shows_only_effective_route_and_top_up_settings_including_zero(self):
        self.build()
        self.task._animal_var.set("600")
        for phase in ("phase2a", "phase2b"):
            with self.subTest(phase=phase):
                self.assertTrue(self.task.choose("rules", phase))
                self.assertIn("via the stem", self.summary())
                self.assertNotIn("Without stem", self.summary())
                self.assertNotIn("reward probability", self.summary())
                self.assertIn("After free: Off", self.summary())
                self.assertEqual("Correction enabled" in self.summary(), phase == "phase2b")
        self.assertTrue(self.task.choose("rules", "phase1"))
        self.assertIn("100% reward probability", self.summary())
        self.view.actions.winfo_children()[0].invoke()
        self.task.rules._form_vars()["rules.p1_well_choice.nonstem_reward_prob"].set("0")
        self.view._back_to_session()
        self.assertIn("0% reward probability", _texts(self.view.summary))

    def test_removing_and_adding_the_only_limit_show_the_change(self):
        self.build()
        self.select(HAB)
        self.view.actions.winfo_children()[0].invoke()
        self.task.rules._limit_vars["max_minutes"].set("")
        self.view._back_to_session()
        self.assertIn("20 min → None", self.summary())
        self.assertNotIn("None → None", self.summary())
        self.view.actions.winfo_children()[-1].invoke()
        self.assertNotIn("changes from usual", self.summary())

        # A pilot needs the key even when it has no limit. With a null
        # value both comparison rows exist only on the proposed side.
        config = self.read("rules.json")
        config["profiles"][HAB.phase]["session_limit"]["max_minutes"] = None
        self.write("rules.json", config)
        self.task.rules._reload_btn.invoke()
        self.view.actions.winfo_children()[0].invoke()
        self.task.rules._limit_vars["max_minutes"].set("15")
        self.view._back_to_session()
        self.assertIn("None → 15 min", self.summary())
        self.assertNotIn("None → None", self.summary())

    def test_refusal_after_animal_change_hides_old_warning_probe_and_trials_until_valid(self):
        self.build()
        self.task._animal_var.set("600")
        self.assertTrue(self.task.choose("phase3", ""))
        self.view.actions.winfo_children()[0].invoke()
        self.cued._reward_incorrect_var.set(True)
        self.view._back_to_session()
        self.assertIn("Reward-incorrect", "\n".join(_texts(self.view.warnings)))
        self.assertFalse(self.cued._probe_tick_var.get())
        self.task._animal_var.set("601")
        self.liquids.set(ValveLiquids())
        self.assertTrue(self.task.choose("phase3", TONES.phase))
        self.assertIsNone(self.cued._panel._shown)
        self.assertNotIn("Reward-incorrect", "\n".join(_texts(self.view.warnings)))
        self.assertFalse(self.view.probe.winfo_manager())
        self.assertTrue(self.cued._probe_tick_box.instate(["disabled"]))
        self.assertFalse(self.view.trials.winfo_manager())
        self.assertIsNone(self.cued.ribbon_state())
        self.liquids.set(self.grid)
        self.assertTrue(self.view.probe.winfo_manager())
        self.assertTrue(self.cued._probe_tick_var.get())
        self.assertTrue(self.view.trials.winfo_manager())
        self.assertIn("601", self.summary())
        self.assertIn("Right: 8000 Hz", self.summary())
        self.assertNotIn("Reward-incorrect", "\n".join(_texts(self.view.warnings)))
        self.cued._probe_tick_box.invoke()
        self.assertIn("Probe: On → Off", self.summary())

    def test_shared_draft_has_no_session_probe_or_old_plan_and_reloads_without_saving(self):
        self.build()
        self.select(TONES)
        self.view._advanced()
        self.cued._edit_shared_btn.invoke()
        self.assertIsNotNone(self.cued._shared)
        self.view._back_to_session()
        self.assertIn("shared", self.summary())
        self.assertFalse(self.view.probe.winfo_manager())
        self.assertFalse(self.view.trials.winfo_manager())
        self.assertFalse(self.task.liquids.label.winfo_manager())
        self.assertFalse(self.view.actions.winfo_children())
        before = self.cued._probe_tick_var.get()
        self.cued._probe_tick_box.invoke()
        self.assertEqual(self.cued._probe_tick_var.get(), before)
        self.assertNotIn("sequence.probe_blocks.enabled", self.cued._differences(self.cued._shared[2]))
        self.view._advanced()
        self.assertTrue(self.cued._shared_probe_box.winfo_manager())
        self.cued._shared_probe_box.invoke()
        self.assertNotEqual(self.cued._probe_tick_var.get(), before)
        self.cued._reload_btn.invoke()
        self.view._back_to_session()
        self.assertFalse(self.cued._shared_probe_box.winfo_manager())
        self.assertTrue(self.view.probe.winfo_manager())
        self.assertTrue(self.cued._probe_tick_var.get())
        self.assertTrue(self.view.trials.winfo_manager())
        self.assertTrue(self.task.liquids.label.winfo_manager())
        self.assertIn("Usual settings", self.summary())

    def test_comparison_columns_fit_labels_and_values_including_changed_sources(self):
        self.build()
        self.select(TONES)
        self.cued._probe_tick_box.invoke()
        panel = self.cued._panel
        table = panel.table
        self.assertIn("→", table.set("sequence.probe_blocks.enabled", "source"))
        for row in table.get_children():
            for col in ("#0", "usual", "session", "source"):
                text = table.item(row, "text") if col == "#0" else table.set(row, col)
                width = panel._cell_font.measure(text) + (32 if col == "#0" else 10)
                self.assertGreaterEqual(table.column(col, "width"), width, (row, col))

    def test_paused_session_keeps_live_status_visible_and_edit_actions_locked(self):
        self.build()
        self.select(TONES)
        self.cued._probe_tick_box.invoke()
        self.active = True
        self.view.lock(True)
        self.cued._status_var.set("Paused · check tracking")
        self.assertIn("Paused · check tracking", _texts(self.view.warnings))
        self.assertTrue(self.view._live.winfo_manager())
        for action in self.view.actions.winfo_children():
            self.assertTrue(action.instate(["disabled"]))
        self.view.lock(False)
        self.assertFalse(self.view._live.winfo_manager())

    def test_standard_enabled_without_windows_is_not_off(self):
        cfg = self.read("phase3.json")
        cfg["sequence"]["probe_blocks"].update(enabled=True, windows=[])
        self.write("phase3.json", cfg)
        self.build()
        self.task._animal_var.set("600")
        self.assertTrue(self.task.choose("phase3", ""))
        self.assertTrue(self.cued._probe_tick_var.get())
        self.assertIn("Enabled, but no windows configured", self.summary())
        self.assertNotIn("Probe threshold", self.summary())
        self.cued._probe_tick_box.invoke()
        self.assertNotIn("no windows configured", self.summary())
        self.assertIn("Off", self.summary())

    def test_cued_edits_and_failed_preparation_never_leave_old_trials_visible(self):
        self.build()
        self.select(TONES)
        self.assertIsNone(self.cued._ribbon)
        self.assertIn("Left: 8000 Hz", self.summary())
        self.assertIn("Provisional", self.summary())
        self.assertIn("Probe threshold", self.summary())
        self.view.actions.winfo_children()[0].invoke()
        self.cued._cap_minutes_var.set("45")
        self.view._back_to_session()  # Before the poll.
        self.assertIn("45 min", self.summary())
        self.cued._probe_tick_box.invoke()
        self.assertIn("Probe: On → Off", self.summary())
        self.assertNotIn("Probe threshold", self.summary())
        self.view.actions.winfo_children()[-1].invoke()
        self.assertIn("Probe threshold", self.summary())
        self.assertIn("60 min", self.summary())
        self.liquids.set(ValveLiquids())
        self.assertFalse(self.view.trials.winfo_manager())
        self.assertNotIn("8000 Hz", self.summary())
        self.liquids.set(self.grid)
        self.assertTrue(self.view.trials.winfo_manager())

    def test_planned_list_updates_and_highlights_current_trial_without_task_ribbon(self):
        self.build()
        self.select(AM)
        trials = self.cued._seq_list
        state = self.cued.ribbon_state()
        self.assertEqual(trials.size(), state.total)
        self.assertTrue(trials.get(0).startswith(">"))
        self.assertIn("Left: 32 Hz AM", self.summary())
        self.assertIn("Right: 2 Hz AM", self.summary())
        color = trials.itemcget(0, "background")
        self.assertTrue(color)
        with mock.patch.object(self.cued, "ribbon_state",
                               return_value=replace(state, current_index=7, armed=True)):
            self.cued._refresh_progress()
        self.assertTrue(trials.get(7).startswith(">"))
        self.assertEqual(trials.itemcget(7, "background"), color)
        self.assertNotEqual(trials.itemcget(0, "background"), color)

    def test_classic_keeps_blank_selector_ribbon_and_planned_list(self):
        self.build(classic=True)
        self.assertIsNone(self.view)
        self.assertEqual(self.task._selector.get(), "")
        self.select(TONES)
        self.assertTrue(self.cued._ribbon.widget().winfo_manager())
        self.assertEqual(self.cued._seq_list.size(), self.cued.ribbon_state().total)
        self.task.clear_procedure()
        self.assertEqual(self.task._selector.get(), "")
