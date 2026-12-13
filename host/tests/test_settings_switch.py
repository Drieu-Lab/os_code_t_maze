"""Tests for core/session/settings_switch.py: the "Settings from" lock,
reset and freeze rules and the Save change list both task tabs share
(WP-4M8d2; the Phase 3 tab's behaviour is unchanged, docs/decisions/0279)."""

import copy
import json
import unittest

from tmaze.core.phase3 import phase3_config
from tmaze.core.phase3.phase3_config import default_config
from tmaze.core.session.settings_switch import (
    FILES, TAB, SwitchReset, boxes_editable, change_lines, config_changes,
    fresh_arm, position_of, release_after_stop, release_on_untick,
    switch_locked)
from tmaze.paths import host_dir


class LockTest(unittest.TestCase):
    def test_locked_while_armed_or_recording(self):
        for armed in (False, True):
            for recording in (False, True):
                with self.subTest(armed=armed, recording=recording):
                    self.assertIs(
                        switch_locked(armed=armed, recording=recording),
                        armed or recording)

    def test_boxes_take_typing_only_under_tab_and_unlocked(self):
        self.assertTrue(boxes_editable(TAB, armed=False, recording=False))
        self.assertFalse(boxes_editable(FILES, armed=False, recording=False))
        self.assertFalse(boxes_editable(TAB, armed=True, recording=False))
        self.assertFalse(boxes_editable(TAB, armed=False, recording=True))

    def test_position_of(self):
        self.assertEqual(position_of("tab"), TAB)
        for raw in ("files", "", None, "Tab", 1):
            self.assertEqual(position_of(raw), FILES)


class ResetTest(unittest.TestCase):
    def test_first_animal_seen_makes_a_reset_due(self):
        r = SwitchReset()
        r.see_animal("")
        self.assertTrue(r.take(locked=False))
        self.assertFalse(r.take(locked=False))          # handed out once

    def test_same_animal_does_not_reset(self):
        r = SwitchReset(animal="600")
        r.see_animal("600")
        self.assertFalse(r.take(locked=False))

    def test_new_animal_and_stop_each_make_a_reset_due(self):
        r = SwitchReset(animal="600")
        r.see_animal("601")
        self.assertEqual(r.animal, "601")
        self.assertTrue(r.take(locked=False))
        r.see_stop()
        self.assertTrue(r.take(locked=False))

    def test_a_reset_waits_while_locked(self):
        r = SwitchReset(animal="600")
        r.see_stop()
        self.assertFalse(r.take(locked=True))
        self.assertFalse(r.take(locked=True))
        self.assertTrue(r.take(locked=False))

    def test_clearing_the_animal_resets_at_the_next_look(self):
        r = SwitchReset(animal="600")
        r.animal = None
        r.see_animal("600")
        self.assertTrue(r.take(locked=False))


class FreezeTest(unittest.TestCase):
    def test_a_tick_takes_values_only_when_none_are_held(self):
        self.assertTrue(fresh_arm(values_held=False))
        self.assertFalse(fresh_arm(values_held=True))

    def test_an_untick_ends_the_run_only_outside_a_recording(self):
        self.assertTrue(release_on_untick(recording=False))
        self.assertFalse(release_on_untick(recording=True))

    def test_a_stop_ends_the_run_only_once_unticked(self):
        self.assertTrue(release_after_stop(armed=False))
        self.assertFalse(release_after_stop(armed=True))


def _rules_file() -> dict:
    with open(host_dir() / "rules.json", "r", encoding="utf-8") as fh:
        return json.load(fh)


class ConfigChangesTest(unittest.TestCase):
    def test_phase3_output_unchanged_incl_probe_windows_compared_whole(self):
        before = default_config()
        after = copy.deepcopy(before)
        after["reward"]["pulse_ms"] = 321
        after["sequence"]["probe_blocks"]["windows"] = [[30, 100]]
        after["_schema"] = {"note": "edited doc"}
        expected = [
            ("reward.pulse_ms", before["reward"]["pulse_ms"], 321),
            ("sequence.probe_blocks.windows",
             before["sequence"]["probe_blocks"]["windows"], [[30, 100]])]
        self.assertEqual(config_changes(before, after), expected)
        self.assertEqual(phase3_config.config_changes(before, after),
                         expected)

    def test_a_key_one_side_lacks_reads_none(self):
        self.assertEqual(config_changes({"a": {"b": 1}}, {"a": {}}),
                         [("a.b", 1, None)])
        self.assertEqual(config_changes(None, {"x": 2}), [("x", None, 2)])

    def test_doc_keys_are_ignored_at_every_level(self):
        self.assertEqual(
            config_changes({"a": {"_note": 1, "k": 1}},
                           {"a": {"_note": 2, "k": 1}}), [])
        self.assertEqual(
            config_changes({"m": 1}, {"m": 2}, doc_keys=("m",)), [])

    def test_rules_are_matched_by_id(self):
        before = _rules_file()
        after = copy.deepcopy(before)
        rule = after["profiles"]["phase1"]["rules"][0]
        rule_id = rule["id"]
        old = rule["reward_ul"]
        rule["reward_ul"] = old + 10
        self.assertEqual(
            config_changes(before, after),
            [(f"profiles.phase1.rules.{rule_id}.reward_ul", old, old + 10)])

    def test_an_added_or_removed_rule_is_one_line_with_the_whole_rule(self):
        before = {"rules": [{"id": "a", "x": 1}]}
        after = {"rules": [{"id": "a", "x": 1}, {"id": "b", "x": 2}]}
        self.assertEqual(config_changes(before, after),
                         [("rules.b", None, {"id": "b", "x": 2})])
        self.assertEqual(config_changes(after, before),
                         [("rules.b", {"id": "b", "x": 2}, None)])

    def test_reordered_rules_are_no_change(self):
        a = {"rules": [{"id": "a", "x": 1}, {"id": "b", "x": 2}]}
        b = {"rules": [{"id": "b", "x": 2}, {"id": "a", "x": 1}]}
        self.assertEqual(config_changes(a, b), [])

    def test_lists_without_distinct_ids_are_compared_whole(self):
        for before, after in (
                ({"r": [{"id": "a"}, {"id": "a", "x": 1}]},
                 {"r": [{"id": "a"}, {"id": "a", "x": 2}]}),
                ({"r": [{"x": 1}]}, {"r": [{"x": 2}]}),
                ({"r": [{"id": "a", "x": 1}]}, {"r": [{"x": 2}]}),
                ({"r": [{"id": "a", "x": 1}]}, {"r": []})):
            with self.subTest(before=before):
                self.assertEqual(config_changes(before, after),
                                 [("r", before["r"], after["r"])])

    def test_change_lines(self):
        self.assertEqual(
            change_lines([("reward.pulse_ms", 300, 365),
                          ("cue.stimulus", "tone", "am_noise")]),
            "  reward.pulse_ms: 300 -> 365\n"
            "  cue.stimulus: 'tone' -> 'am_noise'")
        self.assertEqual(change_lines([]), "")


if __name__ == "__main__":
    unittest.main()
