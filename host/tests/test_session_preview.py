"""WP-DC05a: one draft and one proposed schedule; no Arm, UI or hardware."""

from itertools import count
from unittest.mock import patch

from tests.assigned_choice import assigned
from tests.test_session_plan import (
    AM, CUED, GUIDED, HAB, INDEPENDENT, PROBE, RULE, SHAPING, TONES, PlanFiles,
)
from tmaze.core.phase3 import phase3_config as p3, phase3_ribbon
from tmaze.core.phase3.trial_sequence import TrialSequence
from tmaze.core.session import session_plan
from tmaze.core.session.session_plan import Selection
from tmaze.core.session.session_preview import SessionPreview


class PreviewTests(PlanFiles):
    def setUp(self):
        super().setUp()
        self.draft = SessionPreview(host=self.host, roster=self.roster, draw_seed=count(42).__next__)

    def refresh(self):
        return self.draft.refresh(loaded={2: "10% sucrose"})

    def select(self, who):
        self.draft.select(assigned(who, self.roster))

    def show(self, who):
        self.select(who)
        return self.refresh()

    def test_preview_is_preparation_for_blank_presets_and_all_pilots(self):
        before = {path: path.read_bytes() for path in self.host.iterdir()}
        for who in (CUED, Selection("601", "phase3"), SHAPING, HAB, GUIDED, INDEPENDENT, TONES, AM):
            with self.subTest(who=who):
                shown = self.show(who)
                self.assertEqual(shown.usual, self.plan(who))
                self.assertEqual(shown.usual, shown.proposed)
                self.assertEqual(shown.schedule is None, who.task == "rules")
                self.assertTrue(all(a == b for a, b in shown.comparison().values()))
                self.draft.stop()
        self.assertEqual({path: path.read_bytes() for path in self.host.iterdir()}, before)

    def test_compare_consequences_undo_individually_and_reset(self):
        for who, prefix, limit in ((SHAPING, RULE, "session_limit.max_rewards"),
                                   (CUED, "reward.", "session_cap.max_trials")):
            shown = self.show(who)
            key = prefix + "reward_ul"
            self.draft.edit(shown, {key: 50, limit: 93})
            self.assertIsNone(self.draft.current)
            edited = self.refresh()
            self.assertEqual(edited.usual, shown.usual)
            pairs = edited.comparison()
            self.assertEqual([v["value"] for v in pairs[key]], [70, 50])
            self.assertEqual(pairs[key][1]["source"], "session")
            widths = pairs[prefix + "pulse_ms"]
            self.assertEqual([v["value"] for v in widths], [365, 275])
            self.assertEqual(widths[1]["source"], "reward_calibration.csv")
            self.assertEqual(edited.proposed.daily_water_ml, 8)
            self.draft.undo(edited, key)
            undone = self.refresh()
            self.assertEqual(undone.proposed.values()["edits"], {limit: 93})
            self.assertEqual(undone.comparison()[prefix + "pulse_ms"][1]["value"], 365)
            self.draft.reset(undone)
            self.assertEqual(self.refresh(), shown)
            with self.assertRaises(ValueError):
                self.draft.edit(edited, {key: 50})

    def test_cap_off_drops_old_count_only(self):
        who = Selection("600", "rules", "phase2b")
        key = "rules.p2b_well_stem_bias.debias"
        self.draft.edit(self.show(who), {key + ".mode": "fixed", key + ".n": 1,
                                         "session_limit.max_minutes": 30})
        self.draft.edit(self.refresh(), {key + ".mode": "none"})
        self.assertEqual(self.refresh().proposed.values()["edits"],
                         {key + ".mode": "none", "session_limit.max_minutes": 30})

    def test_cap_off_compares_absent_rows_and_a_real_null(self):
        who = Selection("600", "rules", "phase2b")
        key = "rules.p2b_well_stem_bias.debias"
        self.draft.edit(self.show(who), {key + ".mode": "none"})
        pairs = self.refresh().comparison()
        self.assertIsNone(pairs[key][0])
        self.assertIsNone(pairs[key][1]["value"])
        self.assertEqual(pairs[key + ".mode"][0]["value"], "uniform")
        self.assertIsNone(pairs[key + ".mode"][1])

    def test_away_and_back_before_or_after_refresh_drops_edits_and_old_callbacks(self):
        self.animals[0]["task_preset"] = "template_tones"
        self.save_roster()
        for who, changes, other in (
            (CUED, {"session_cap.max_trials": 93, "session_cap.max_minutes": 40}, Selection("601", "phase3")),
            (SHAPING, {RULE + "reward_ul": 50}, Selection("601", "rules", "phase1")),
            (SHAPING, {RULE + "reward_ul": 50}, Selection("600", "rules", "phase2b")),
            (AM, {PROBE + "enabled": False}, TONES),
            (AM, {PROBE + "enabled": False}, INDEPENDENT),
        ):
            for refresh_between in (False, True):
                with self.subTest(who=who, other=other, refresh=refresh_between):
                    self.draft.edit(self.show(who), changes)
                    previous = self.refresh()
                    self.assertEqual(previous.proposed.values()["edits"], changes)
                    self.select(other)
                    self.assertIsNone(self.draft.current)
                    if refresh_between:
                        self.assertEqual(self.refresh().proposed, self.plan(other))
                    self.assertEqual(self.show(who).proposed, self.plan(who))
                    with self.assertRaises(ValueError):
                        self.draft.edit(previous, changes)
                    with self.assertRaises(ValueError):
                        self.draft.undo(previous, next(iter(changes)))

    def test_partial_id_and_invalid_intermediate_assignment_end_the_draft(self):
        for other in (None, Selection("6", "phase3"), CUED):
            self.draft.edit(self.show(CUED), {"reward.reward_ul": 50})
            if other == CUED:
                self.animals[0]["task_preset"] = "missing"
                self.save_roster()
            with self.assertRaises(ValueError):
                self.show(other)
            self.assertIsNone(self.draft.current)
            self.animals[0]["task_preset"] = ""
            self.save_roster()
            self.assertEqual(self.show(CUED).proposed, self.plan())

    def test_roster_reassignment_keeps_the_choice_and_alias_reuse_ends_it(self):
        """ADR-0332: a roster edit never changes the operator's choice."""
        typed = Selection("Rat 600", "phase3", TONES.phase)
        self.draft.edit(self.show(typed), {"session_cap.max_trials": 93})
        for name in ("template_am_noise", AM.phase, ""):
            self.animals[0]["task_preset"] = name
            self.save_roster()
            kept = self.refresh().proposed
            self.assertEqual(kept.procedure, TONES.phase)
            self.assertEqual(kept.values()["edits"], {"session_cap.max_trials": 93})
        self.animals[0]["aliases"] = ["pilot"]
        self.save_roster()
        self.draft.edit(self.show(Selection("pilot", "phase3")), {"reward.reward_ul": 50})
        self.animals[1]["aliases"] = self.animals[0].pop("aliases")
        self.save_roster()
        moved = self.refresh().proposed
        self.assertEqual((moved.selection.animal, moved.procedure), ("601", "phase3.json"))
        self.assertEqual(moved.values()["edits"], {})

    def test_same_bytes_for_both_sides_then_fresh_on_the_next_refresh(self):
        shown = self.show(CUED)
        self.draft.edit(shown, {"reward.reward_ul": 50})
        actual_read = session_plan._read
        reads = []

        def changed_during_read(path):
            reads.append(path)
            data = actual_read(path)
            if path == self.roster:
                self.animals[0]["daily_water_ml"] = 9
                self.save_roster()
            return data

        with patch.object(session_plan, "_read", changed_during_read):
            edited = self.refresh()
        self.assertEqual(len(reads), len(set(reads)))
        self.assertEqual(edited.usual, shown.usual)
        self.assertEqual(edited.proposed.daily_water_ml, 8)
        self.assertEqual(edited.proposed.inputs, shown.usual.inputs)
        newer = self.refresh()
        self.assertEqual((newer.usual.daily_water_ml, newer.proposed.daily_water_ml), (9, 9))
        self.assertEqual(newer.proposed.values()["edits"], {"reward.reward_ul": 50})
        self.assertEqual(newer.schedule, shown.schedule)
        self.assertNotEqual(newer.display_key, edited.display_key)
        with self.assertRaises(ValueError):
            self.draft.edit(edited, {"reward.reward_ul": 70})

    def test_start_rebuilds_both_plans_and_initial_schedule_without_redrawing(self):
        for who in (CUED, TONES, AM, GUIDED, SHAPING):
            with self.subTest(who=who):
                shown = self.show(who)
                key = "reward.reward_ul" if shown.schedule else "session_limit.max_minutes"
                self.draft.edit(shown, {key: 37})
                shown = self.refresh()
                if shown.schedule:
                    self.draft.new_seed(shown)
                    shown = self.refresh()
                loaded = {2: "10% sucrose"}
                self.assertTrue(self.draft.matches_start(shown, who, loaded))
                self.assertFalse(self.draft.matches_start(shown, Selection("601", who.task), loaded))
                with self.assertRaises(ValueError):
                    self.draft.matches_start(shown, who, {2: "water"})
                self.animals[0]["daily_water_ml"] = 9
                self.save_roster()
                self.assertFalse(self.draft.matches_start(shown, who, loaded))
                self.animals[0]["daily_water_ml"] = 8
                self.save_roster()
                self.assertTrue(self.draft.matches_start(shown, who, loaded))
                self.assertIs(self.draft.current, shown)
                if shown.schedule:
                    self.draft.new_seed(shown)
                    self.assertEqual(self.refresh().schedule.state.seed, shown.schedule.state.seed + 1)

    def test_unconfirmed_assignment_never_reads_numbers_from_the_editor(self):
        for who in (CUED, SHAPING):
            self.show(who)
            self.animals[0]["active"] = False
            self.save_roster()
            with self.assertRaises(session_plan.InvalidAssignment):
                self.draft.refresh(loaded={2: "10% sucrose"},
                                   read_edits=lambda: self.fail("parsed an old editor"))
            self.assertIsNone(self.draft.current)
            self.animals[0]["active"] = True
            self.save_roster()

    def test_invalid_draft_never_falls_back_and_correction_keeps_other_edits(self):
        shown = self.show(AM)
        self.draft.edit(shown, {PROBE + "enabled": False, "reward.reward_ul": -1})
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.refresh()
            self.assertIsNone(self.draft.current)
        self.draft.undo(shown, "reward.reward_ul")
        self.assertEqual(self.refresh().proposed.values()["edits"], {PROBE + "enabled": False})
        with self.assertRaises(ValueError):
            self.draft.refresh(loaded={2: "water"})
        self.assertIsNone(self.draft.current)
        corrected = self.refresh()
        self.assertEqual(corrected.schedule.state.seed, shown.schedule.state.seed)
        self.assertFalse(corrected.schedule.state.probe_enabled)

    def test_undo_to_usual_does_not_override_future_changes_to_the_procedure(self):
        key = "session_cap.max_minutes"
        self.draft.edit(self.show(AM), {key: 45})
        self.draft.edit(self.refresh(), {key: 60})
        self.assertEqual(self.refresh().proposed.values()["edits"], {})
        raw = self.read("phase3_presets.json")
        raw["presets"][AM.phase]["session_cap"]["max_minutes"] = 50
        self.write("phase3_presets.json", raw)
        self.assertEqual([r["value"] for r in self.refresh().comparison()[key]], [50, 50])

    def test_shaping_stop_and_independent_defaults_never_repeat_a_free_reward_edit(self):
        key = "rules.guided_choice.first_reward"
        self.draft.edit(self.show(GUIDED), {key: True})
        before = self.refresh()
        self.assertTrue(before.comparison()[key][1]["value"])
        self.draft.stop()
        self.assertFalse(self.refresh().comparison()[key][1]["value"])
        self.assertEqual(self.show(INDEPENDENT).proposed, self.plan(INDEPENDENT))
        with self.assertRaises(ValueError):
            self.draft.reset(before)

    def test_both_ribbons_match_initial_sequence_and_no_trial_has_started(self):
        for who in (CUED, TONES, AM, Selection("601", "phase3", AM.phase)):
            with patch.object(TrialSequence, "commit", side_effect=AssertionError):
                shown = self.show(who)
            cfg = shown.proposed.values()["config"]
            state = shown.schedule.state
            seq = TrialSequence(p3.to_trial_config(cfg), seed=state.seed)
            self.assertFalse(state.armed)
            self.assertEqual((state.total, cfg["session_cap"]["max_trials"]), (200, 120))
            self.assertEqual(state.probe_start_trials, seq.probe_start_trials)
            self.assertFalse(any(state.probe_fired_trials))
            self.assertEqual(state.stimulus, p3.to_cue_stimulus(cfg))
            full = phase3_ribbon.all_ribbon_rows(state)
            ribbon = phase3_ribbon.ribbon_rows(state)
            self.assertEqual(ribbon, full[:len(ribbon)])
            self.assertEqual(len(full), len(seq))
            for i, row in enumerate(full):
                self.assertFalse(row.resolved or row.probe or row.corrective)
                self.assertEqual(row.choice_side, ("LEFT", "RIGHT")[seq.correct_arm(i)])
                self.assertEqual(row.choice_cue, seq.choice_cue(i))
                self.assertEqual(row.return_cue_left, seq.return_cue(0, i))
                self.assertEqual(row.return_cue_right, seq.return_cue(1, i))

    def test_probe_draw_not_a_trigger_and_provisional_depends_on_scheduler(self):
        shown = self.show(AM)
        self.assertTrue(shown.schedule.provisional)
        self.assertEqual(shown.schedule.probe_windows, ((40, 100),))
        self.assertEqual(shown.schedule.state.probe_start_trials, (78,))
        windows = [[60, 60]]
        self.draft.edit(shown, {PROBE + "windows": windows})
        windows[0][0] = 61
        changed = self.refresh()
        self.assertEqual(changed.schedule.state.seed, 42)
        self.assertEqual(changed.schedule.state.probe_start_trials, (60,))
        self.assertEqual(changed.schedule.probe_windows, ((60, 60),))
        self.draft.edit(changed, {PROBE + "enabled": False, "session_cap.max_minutes": 45})
        off = self.refresh()
        self.assertEqual(off.schedule.probe_windows, ())
        self.assertEqual(off.schedule.state.probe_start_trials, ())
        self.assertFalse(off.schedule.state.probe_enabled)
        self.assertFalse(off.schedule.provisional)
        self.draft.stop()
        self.assertIsNone(self.draft.current)
        repeat = self.refresh()
        self.assertEqual(repeat.proposed, shown.usual)
        self.assertEqual(repeat.schedule.state.seed, 43)
        self.assertEqual(repeat.schedule.state.probe_start_trials, (56,))
        with self.assertRaises(ValueError):
            self.draft.edit(off, {PROBE + "enabled": False})
        self.draft.edit(self.show(CUED), {"sequence.generator": "balanced"})
        plain = self.refresh()
        self.assertFalse(plain.schedule.provisional)
        self.draft.edit(plain, {"sequence.generator": "debias_blocks"})
        self.assertTrue(self.refresh().schedule.provisional)

    def test_refresh_reward_reset_and_new(self):
        shown = self.show(TONES)
        self.assertEqual(self.show(TONES).display_key, shown.display_key)
        self.draft.edit(shown, {"reward.reward_ul": 50})
        edited = self.refresh()
        self.assertEqual(edited.schedule, shown.schedule)
        self.assertNotEqual(edited.display_key, shown.display_key)
        self.draft.reset(edited)
        reset = self.refresh()
        self.assertEqual(reset, shown)
        self.draft.new_seed(reset)
        new = self.refresh()
        self.assertEqual(new.schedule.state.seed, 43)
        self.assertNotEqual(new.display_key, shown.display_key)
        self.assertNotEqual(new.schedule.state.rows, shown.schedule.state.rows)
        self.assertEqual(self.refresh(), new)

    def test_same_seed_different_stimulus_or_mapping_must_redraw(self):
        cfg = self.read("phase3.json")
        cfg["sequence"]["seed"] = 0
        self.write("phase3.json", cfg)
        tones = self.show(TONES)
        am = self.show(AM)
        self.animals[0]["high_tone_is_left"] = False
        self.save_roster()
        reversed_am = self.refresh()
        for shown in (tones, am, reversed_am):
            self.assertEqual(shown.schedule.state.seed, 0)
        self.assertNotEqual(tones.display_key, am.display_key)
        self.assertNotEqual(am.display_key, reversed_am.display_key)
        self.assertNotEqual(am.schedule.state.rows[0].choice_cue,
                            reversed_am.schedule.state.rows[0].choice_cue)
        self.draft.new_seed(reversed_am)
        self.assertEqual(self.refresh().schedule.state.seed, 42)
        self.draft.stop()
        self.assertEqual(self.refresh(), reversed_am)
