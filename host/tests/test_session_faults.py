"""WP-DC14b: the session shell applies the fault policy (docs/decisions/0318).

Headless: a real Session panel and Phase 3 tab, a stand-in camera whose health
the test controls, and ``_poll_faults()`` called where the Tk poll would."""
import os
import time
import unittest
from unittest import mock

from tests import test_phase3_presets_wiring as presets
from tests import test_session_phase3_wiring as wiring
from tests import test_session_day
from tmaze.core import disk_space, runtime_errors
from tmaze.core.session import fault_policy, recording_layout
from tmaze.ui import session_controller


class SessionFaultsTest(presets._Harness):
    _use_tab = wiring.SessionPhase3WiringTest._use_tab
    _settle = test_session_day.SessionDay._settle
    _stop = test_session_day.SessionDay._stop

    def setUp(self):
        super().setUp()
        self.box = "600"
        self.phase3._animal_id = self.session._animal_id = lambda: self.box
        self.camera.write_files = True
        self.health = {"camera_open": True, "codec": "h264", "head_mode": False,
                       "head_helper_running": True, "stale": False,
                       "tracking_on": True, "track_stale": False}
        self.camera.health = self._health
        self.addCleanup(runtime_errors.clear)

    def _health(self):
        now = time.monotonic()
        h = self.health
        return {"camera_open": h["camera_open"],
                "last_frame": now - (30 if h["stale"] else 0),
                "tracking_on": h["tracking_on"],
                "last_usable_track": (now - (30 if h["track_stale"] else 0)
                                      if h["tracking_on"] else None),
                "codec": h["codec"], "head_mode": h["head_mode"],
                "head_helper_running": h["head_helper_running"]}

    def _begin(self):
        self._prepare()
        folder = self._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        return folder

    def _poll(self):
        self.session._poll_faults()
        self._settle()

    def _quiet_start(self, seconds=3.0):
        """Move the session's start back so the grace period is over."""
        self.session._fault_started_mono -= seconds

    # ---- what does not pause -------------------------------------------
    def test_healthy_rig_does_not_pause(self):
        self._begin()
        self._quiet_start()
        self._poll()
        self.assertFalse(self.phase3.is_paused())
        self.assertEqual(self.session.resume_refusal(), "")

    def test_unseen_rat_with_a_healthy_tracker_does_not_pause(self):
        self._begin()
        self._quiet_start()
        self.health["track_stale"] = False      # tracker answers "no rat"
        self._poll()
        self.assertFalse(self.phase3.is_paused())

    def test_deliberate_video_off_does_not_pause(self):
        self._begin()
        self._quiet_start()
        self.session._video_wanted = False
        self.camera._recording = False
        self._poll()
        self.assertFalse(self.phase3.is_paused())
        self.assertNotIn(fault_policy.VIDEO_LOST, self.session._fault_kinds)

    # ---- pauses, with the cause saved -----------------------------------
    def test_camera_stall_pauses_and_labels_the_attempt_as_a_fault(self):
        self._begin()
        self._quiet_start()
        self.health["stale"] = True
        self._poll()
        self.assertTrue(self.phase3.is_paused())
        self.assertEqual(self.phase3._interrupt_cause, "fault")
        self.assertIn(fault_policy.CAMERA_FAILED, self.session._fault_kinds)

    def test_tracking_off_pauses_and_resume_needs_it_back(self):
        self._begin()
        self._quiet_start()
        self.health["tracking_on"] = False
        self._poll()
        self.assertTrue(self.phase3.is_paused())
        self.assertIn("tracking", self.session.resume_refusal().lower())
        self.session.toggle_pause(self.phase3)
        self.assertTrue(self.phase3.is_paused())          # refused
        self.health["tracking_on"] = True
        self._poll()
        self.assertTrue(self.phase3.is_paused())          # never automatic
        self.assertEqual(self.session.resume_refusal(), "")
        self.session.toggle_pause(self.phase3)
        self.assertFalse(self.phase3.is_paused())

    def test_second_fault_after_resume_pauses_again(self):
        self._begin()
        self._quiet_start()
        self.health["stale"] = True
        self._poll()
        self.health["stale"] = False
        self.session.toggle_pause(self.phase3)
        self.assertFalse(self.phase3.is_paused())
        self.health["tracking_on"] = False
        self._poll()
        self.assertTrue(self.phase3.is_paused())

    def test_simultaneous_faults_are_all_listed(self):
        self._begin()
        self._quiet_start()
        self.health["stale"] = True
        self.health["tracking_on"] = False
        self._poll()
        self.assertGreaterEqual(len(self.session._fault_kinds), 2)
        why = self.session.resume_refusal()
        self.assertTrue(why)
        self.health["stale"] = False
        self.assertTrue(self.session.resume_refusal())   # one fault remains

    # ---- record files ---------------------------------------------------
    def test_lost_record_file_halts_and_stays_halted(self):
        self._begin()
        self._quiet_start()
        self.session._write_errors["serial"] = "serial.csv"
        self._poll()
        self.assertTrue(self.session._faults.halted)
        self.assertTrue(self.phase3.is_paused())
        self.session._write_errors.clear()               # the disk "recovers"
        self._poll()
        self.assertTrue(self.session._faults.halted)
        self.assertTrue(self.session.resume_refusal())
        self.assertIsNone(self.session.command_permission())
        refusal = self.session._manual_refusal(2, 1)
        self.assertIn("NOT SENT", refusal)

    def test_halt_clears_for_the_next_session(self):
        self._begin()
        self._quiet_start()
        self.session._write_errors["serial"] = "serial.csv"
        self._poll()
        self.assertTrue(self.session._faults.halted)
        self._stop()
        self._begin2 = self._start_at(7)
        self.assertFalse(self.session._faults.halted)

    # ---- video ----------------------------------------------------------
    def test_video_loss_needs_a_recovery_segment_before_resume(self):
        self._begin()
        self._quiet_start()
        self.assertTrue(self.session._video_open())
        self.session._end_segment("lost")                # as _resolve_paths does
        self.camera._recording = False
        self._poll()
        self.assertIn(fault_policy.VIDEO_LOST, self.session._fault_kinds)
        self.assertTrue(self.phase3.is_paused())
        self.assertIn("video", self.session.resume_refusal().lower())
        self.assertTrue(self.session._start_video_segment())
        segments = self.session._video_segments()
        self.assertEqual([s["started_by"] for s in segments], ["start", "recovery"])
        self.assertEqual(self.session.resume_refusal(), "")
        self.assertTrue(self.phase3.is_paused())         # still no auto-resume
        self.session.toggle_pause(self.phase3)
        self.assertFalse(self.phase3.is_paused())

    def test_partial_files_of_a_failed_segment_are_kept(self):
        self._begin()
        folder = self.session._video_dir
        stem = recording_layout.segment_stem(self.session._session_id, 2)
        for name in (stem + ".mkv", stem + ".csv"):
            with open(os.path.join(folder, name), "w") as fh:
                fh.write("partial")
        self.session._keep_partial_segment_files(2)
        left = sorted(os.listdir(folder))
        self.assertIn(stem + ".mkv.partial1", left)
        self.assertIn(stem + ".csv.partial1", left)
        self.assertNotIn(stem + ".mkv", left)
        with open(os.path.join(folder, stem + ".mkv"), "w") as fh:
            fh.write("again")
        self.session._keep_partial_segment_files(2)
        self.assertIn(stem + ".mkv.partial2", os.listdir(folder))
        with open(os.path.join(folder, stem + ".mkv.partial1")) as fh:
            self.assertEqual(fh.read(), "partial")

    # ---- disk space -----------------------------------------------------
    def test_critical_space_pauses_and_closes_the_video(self):
        self._begin()
        self._quiet_start()
        with mock.patch.object(session_controller.disk_space, "storage_level",
                               return_value=disk_space.LEVEL_CRITICAL):
            self._poll()
            self.assertTrue(self.phase3.is_paused())
            self.assertFalse(self.camera._recording)
            self.assertIn("lost", [s.get("ended_by") for s in self.session._video_segments()])
            self.assertTrue(self.session.resume_refusal())
        self.assertTrue(self.phase3.is_paused())          # never automatic

    def test_low_space_only_warns(self):
        self._begin()
        self._quiet_start()
        with mock.patch.object(session_controller.disk_space, "storage_level",
                               return_value=disk_space.LEVEL_LOW):
            self._poll()
        self.assertFalse(self.phase3.is_paused())

    def test_start_is_refused_when_the_drive_cannot_hold_the_session(self):
        self._prepare()
        shown = []
        with mock.patch.object(self.session, "_show_refusal", shown.append), \
                mock.patch.object(session_controller.shutil, "disk_usage",
                                  return_value=mock.Mock(free=10 * 1024 * 1024)):
            self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(len(shown), 1)
        self.assertIn("space", shown[0].title.lower())

    def test_video_close_failure_is_reported_and_stop_still_works(self):
        self._begin()
        self._quiet_start()
        with mock.patch.object(session_controller.disk_space, "storage_level",
                               return_value=disk_space.LEVEL_IMMEDIATE), \
                mock.patch.object(self.camera, "stop_recording",
                                  side_effect=OSError("close failed")):
            self._poll()
        self.assertTrue(self.phase3.is_paused())
        self.assertIn("video_close", [e.source for e in runtime_errors.entries()])
        self._stop()
        self.assertFalse(self.session.is_active())

    # ---- after the limit ------------------------------------------------
    def test_after_the_limit_a_fault_only_warns_but_a_lost_record_halts(self):
        self._begin()
        self._quiet_start()
        with mock.patch.object(self.phase3, "limit_reached", return_value={"at": 1}):
            self.health["stale"] = True
            self._poll()
            self.assertFalse(self.phase3.is_paused())
            self.assertIn("limit", self.session.resume_refusal().lower())
            self.session._write_errors["deliveries"] = "deliveries.csv"
            self._poll()
            self.assertTrue(self.session._faults.halted)

    # ---- stop and restart ------------------------------------------------
    def test_a_new_session_starts_without_the_last_one_faults(self):
        self._begin()
        self._quiet_start()
        self.health["stale"] = True
        self._poll()
        self.assertTrue(self.session._fault_kinds)
        self._stop()
        self.health["stale"] = False
        self._start_at(8)
        self.assertEqual(self.session._fault_kinds, set())
        self.assertFalse(self.session._faults.halted)
        self.assertEqual(self.session.resume_refusal(), "")

    def test_stop_works_with_a_fault_active(self):
        self._begin()
        self._quiet_start()
        self.health["stale"] = True
        self._poll()
        self._stop()
        self.assertFalse(self.session.is_active())

    def test_fault_notes_reach_the_session_notes(self):
        folder = self._begin()
        self._quiet_start()
        self.health["stale"] = True
        self._poll()
        self._stop()
        found = False
        for root, _dirs, files in os.walk(folder):
            for name in files:
                if name.endswith((".json", ".txt", ".csv")):
                    with open(os.path.join(root, name), encoding="utf-8",
                              errors="ignore") as fh:
                        if "FAULT camera_failed" in fh.read():
                            found = True
        self.assertTrue(found)


if __name__ == "__main__":
    unittest.main()
