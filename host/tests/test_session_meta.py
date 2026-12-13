"""
test_session_meta.py - headless tests for the sticky session-metadata core.

Covers session_meta.build (auto-derived vs overridden stage), the SessionMeta
JSON round-trip, the committed-defaults load (missing + malformed tolerance,
per docs/decisions/0079) and the remembered-vs-committed precedence
(docs/decisions/0243). Pure stdlib; no hardware/Tk.

Run from host/:  python -m unittest test_session_meta
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from tmaze.core import config_problems
from tmaze.core.session import session_meta


class TestBuild(unittest.TestCase):
    def test_stage_auto_derived_when_no_override(self):
        m = session_meta.build(
            "RAT600_20260806_120000", trainer="Celine",
            reward_type="sucrose", auto_stage="Phase 3")
        self.assertEqual(m.stage, "Phase 3")
        self.assertEqual(m.stage_source, session_meta.STAGE_SOURCE_AUTO)
        self.assertEqual(m.trainer, "Celine")
        self.assertEqual(m.reward_type, "sucrose")

    def test_override_wins_and_is_flagged(self):
        m = session_meta.build(
            "s1", trainer="Celine", auto_stage="Phase 3",
            stage_override="Reversal")
        self.assertEqual(m.stage, "Reversal")
        self.assertEqual(m.stage_source, session_meta.STAGE_SOURCE_OVERRIDE)

    def test_text_is_trimmed(self):
        m = session_meta.build(
            "s1", trainer="  Celine  ", reward_type=" water ",
            auto_stage="  Phase 3  ", stage_override="   ")
        # Blank (whitespace-only) override -> falls back to the auto stage.
        self.assertEqual(m.trainer, "Celine")
        self.assertEqual(m.reward_type, "water")
        self.assertEqual(m.stage, "Phase 3")
        self.assertEqual(m.stage_source, session_meta.STAGE_SOURCE_AUTO)


class TestSessionMetaJson(unittest.TestCase):
    def test_render_carries_schema_and_fields(self):
        m = session_meta.build(
            "s1", trainer="Celine", reward_type="sucrose", auto_stage="Phase 3")
        data = json.loads(m.render())
        self.assertEqual(data["schema_version"], session_meta.SCHEMA_VERSION)
        self.assertEqual(data["session_id"], "s1")
        self.assertEqual(data["trainer"], "Celine")
        self.assertEqual(data["stage"], "Phase 3")
        self.assertEqual(data["stage_source"], "auto")
        self.assertEqual(data["reward_type"], "sucrose")

    def test_round_trip_through_from_dict(self):
        m = session_meta.build(
            "s1", trainer="Celine", reward_type="sucrose",
            auto_stage="Phase 3", stage_override="Probe")
        again = session_meta.SessionMeta.from_dict(json.loads(m.render()))
        self.assertEqual(again, m)

    def test_from_dict_tolerates_missing_keys(self):
        m = session_meta.SessionMeta.from_dict({"session_id": "s1"})
        self.assertEqual(m.session_id, "s1")
        self.assertEqual(m.trainer, "")
        self.assertEqual(m.stage_source, session_meta.STAGE_SOURCE_AUTO)


class TestSessionTags(unittest.TestCase):
    """The five session labels (docs/decisions/0244)."""

    def test_build_writes_new_phase3_labels(self):
        m = session_meta.build("600_20261210_120000", auto_stage="Phase 3")
        data = json.loads(m.render())
        self.assertEqual(data["schema_version"], 2)
        self.assertEqual(data["session_mode"], "phase3")
        self.assertEqual(data["epoch"], "task")
        self.assertEqual(data["session_group"], "600_20261210")
        self.assertIs(data["test"], False)
        self.assertIsNone(data["ephys"])

    def test_build_takes_given_tags(self):
        tags = session_meta.new_session_tags(
            "600_20261210_120000", session_mode="passive", epoch="post_sleep")
        m = session_meta.build("600_20261210_120000", tags=tags)
        self.assertEqual(m.tags, tags)

    def test_group_is_derived_from_the_id(self):
        g = session_meta.session_group_for
        self.assertEqual(g("600_20261210_120000"), "600_20261210")
        self.assertEqual(g("rat_a_20261210_120000"), "rat_a_20261210")
        self.assertIsNone(g("not-an-id"))
        self.assertIsNone(g(""))

    def test_new_tags_reject_unknown_values(self):
        with self.assertRaises(ValueError):
            session_meta.new_session_tags("s", session_mode="sleep")
        with self.assertRaises(ValueError):
            session_meta.new_session_tags("s", epoch="nap")
        self.assertIsNone(session_meta.new_session_tags("s", epoch=None).epoch)

    def test_free_recording_label(self):
        # docs/decisions/0284: a recording with no task; not a passive epoch.
        tags = session_meta.new_session_tags("s", session_mode="free")
        self.assertEqual(tags.session_mode, session_meta.MODE_FREE)
        self.assertFalse(tags.is_passive)
        self.assertEqual(
            session_meta.resolve_tags({"session_mode": "free"}).session_mode,
            "free")

    def test_missing_keys_mean_cohort1(self):
        t = session_meta.resolve_tags(None, None)
        self.assertEqual(t, session_meta.SessionTags(
            session_mode="phase3", epoch="task", session_group=None,
            test=False, ephys=None))
        v1 = session_meta.SessionMeta.from_dict(
            {"trainer": "RJ", "stage": "Phase 3", "schema_version": 1})
        self.assertEqual(v1.tags, t)
        self.assertEqual(v1.schema_version, 1)

    def test_manifest_wins_then_meta(self):
        t = session_meta.resolve_tags(
            {"session_mode": "passive"},
            {"session_mode": "rules", "epoch": "pre_sleep", "test": True})
        self.assertEqual(t.session_mode, "passive")
        self.assertEqual(t.epoch, "pre_sleep")
        self.assertTrue(t.is_test)
        self.assertTrue(t.is_passive)

    def test_present_null_epoch_stays_null(self):
        self.assertIsNone(session_meta.resolve_tags({"epoch": None}).epoch)

    def test_values_are_coerced_leniently(self):
        t = session_meta.resolve_tags({"test": "true", "ephys": "junk",
                                       "session_mode": " odd ",
                                       "session_group": ""})
        self.assertTrue(t.test)
        self.assertIsNone(t.ephys)
        self.assertEqual(t.session_mode, "odd")     # kept, so it can be reported
        self.assertIsNone(t.session_group)
        self.assertFalse(session_meta.resolve_tags({"test": 0}).test)


class TestDefaults(unittest.TestCase):
    def test_missing_file_is_empty(self):
        d = session_meta.load_defaults(
            os.path.join(tempfile.gettempdir(), "no_such_session_meta.json"))
        self.assertEqual(d.trainer, "")
        self.assertEqual(d.reward_type, "")

    def setUp(self):
        config_problems.clear()
        self.addCleanup(config_problems.clear)

    def test_committed_file_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "session_meta.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(session_meta.SessionMetaDefaults(
                    trainer="Celine", reward_type="sucrose").render())
            d = session_meta.load_defaults(path)
            self.assertEqual(d.trainer, "Celine")
            self.assertEqual(d.reward_type, "sucrose")
            self.assertEqual(config_problems.problems(), [])

    def test_malformed_file_is_empty_and_reported(self):
        """docs/decisions/0243: a broken file still starts the panel, but the
        operator is told."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "session_meta.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("not json {")
            d = session_meta.load_defaults(path)
            self.assertEqual(d.trainer, "")
            problem = config_problems.get("session_meta.json")
            self.assertIsNotNone(problem)
            self.assertIn("JSONDecodeError", problem.error)

    def test_non_object_json_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "session_meta.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("[1, 2, 3]")
            d = session_meta.load_defaults(path)
            self.assertEqual(d.reward_type, "")
            self.assertIsNotNone(config_problems.get("session_meta.json"))


class TestResolveDefaults(unittest.TestCase):
    """docs/decisions/0243: what this machine last used (rig_prefs.json) wins
    over the committed host/session_meta.json, key by key."""

    COMMITTED = session_meta.SessionMetaDefaults(trainer="RJ",
                                                 reward_type="10% sucrose")

    def test_remembered_values_win(self):
        d = session_meta.resolve_defaults(
            {"trainer": "GY", "reward_type": "water"}, self.COMMITTED)
        self.assertEqual((d.trainer, d.reward_type), ("GY", "water"))

    def test_each_key_falls_back_on_its_own(self):
        d = session_meta.resolve_defaults({"trainer": "GY"}, self.COMMITTED)
        self.assertEqual((d.trainer, d.reward_type), ("GY", "10% sucrose"))

    def test_blank_or_non_text_values_fall_back(self):
        d = session_meta.resolve_defaults(
            {"trainer": "  ", "reward_type": 5}, self.COMMITTED)
        self.assertEqual(d, self.COMMITTED)

    def test_no_prefs_uses_committed(self):
        self.assertEqual(session_meta.resolve_defaults({}, self.COMMITTED),
                         self.COMMITTED)


if __name__ == "__main__":
    unittest.main()
