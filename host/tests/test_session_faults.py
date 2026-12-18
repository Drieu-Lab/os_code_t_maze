"""WP-DC14b: the session shell applies the fault policy (docs/decisions/0318).

Headless: a real Session panel and Phase 3 tab, a stand-in camera whose health
the test controls, and ``_poll_faults()`` called where the Tk poll would."""
import json
import os
import time
import unittest
from unittest import mock

from tests import test_phase3_presets_wiring as presets
from tests import test_session_phase3_wiring as wiring
from tests import test_session_day
from tmaze.core import disk_space, runtime_errors
from tmaze.core.session import fault_policy, recording_layout, session_notes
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

    def _lost_before_poll(self, fail):
        """A record writer fails between two polls: no reward may pass."""
        self._begin()
        self._quiet_start()
        self.assertIsNotNone(self.session.command_permission())
        self.assertEqual(self.session._manual_refusal(2, 1), "")
        fail()                                            # no _poll() between
        self.assertIsNone(self.session.command_permission())
        self.assertIn("NOT SENT", self.session._manual_refusal(2, 1))
        self.assertTrue(self.session._faults.halted)
        self.session._write_errors.clear()
        runtime_errors.clear()                            # the disk "recovers"
        self.assertIsNone(self.session.command_permission())

    def test_a_serial_write_failure_closes_rewards_before_the_next_poll(self):
        self._lost_before_poll(lambda: self.session._write_errors.__setitem__(
            "serial", "serial.csv"))

    def test_a_tracking_write_failure_closes_rewards_before_the_next_poll(self):
        self._lost_before_poll(lambda: runtime_errors.report(
            "tracking_file", OSError("disk full")))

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

    def test_a_stalled_writer_needs_a_recovery_segment_that_saves(self):
        """The writer stalls, then would recover by itself: the segment is
        lost all the same, and only a new segment that has saved a frame
        lets Resume through (ADR-0320)."""
        self._begin()
        self._quiet_start()
        extra = {"last_write": time.monotonic() - 5.0}
        healthy = self.camera.health
        self.camera.health = lambda: dict(healthy(), **extra)
        self._poll()
        self.assertIn(fault_policy.VIDEO_LOST, self.session._fault_kinds)
        self.assertTrue(self.phase3.is_paused())
        self.assertEqual(self.session._video_segments()[-1]["ended_by"], "lost")
        self.assertFalse(self.session._video_open())
        extra.clear()                                   # the writer is fine again
        self._poll()
        self.assertIn("video", self.session.resume_refusal().lower())
        extra.update(last_write=time.monotonic(), frames_saved=0)
        self.assertTrue(self.session._start_video_segment())
        self.assertEqual(self.session._video_segments()[-1]["started_by"], "recovery")
        self.assertIn("video", self.session.resume_refusal().lower())
        extra["frames_saved"] = 1
        self.assertEqual(self.session.resume_refusal(), "")
        self.session.toggle_pause(self.phase3)
        self.assertFalse(self.phase3.is_paused())

    def _stall_writer(self):
        """The writer saves nothing while frames keep arriving; returns the
        health overrides so the test can let it recover."""
        extra = {"last_write": time.monotonic() - 5.0}
        healthy = self.camera.health
        self.camera.health = lambda: dict(healthy(), **extra)
        return extra

    def _watch_close(self):
        """What the task allowed at the moment the lost segment's files were
        being closed (closing a stalled writer can take
        WRITER_CLOSE_TIMEOUT_S on the Tk thread)."""
        seen = []
        stop = self.camera.stop_recording

        def closing():
            seen.append((self.phase3.is_paused(), self.session.command_permission()))
            return stop()

        self.camera.stop_recording = closing
        return seen

    def test_a_lost_segment_is_closed_only_after_the_task_is_paused(self):
        """D-07: pause first, so no automatic command can go out while a
        stalled writer is being closed; and again on a second loss."""
        self._begin()
        self._quiet_start()
        seen = self._watch_close()
        extra = self._stall_writer()
        self._poll()
        self.assertEqual(seen, [(True, None)])
        self.assertEqual(self.session._video_segments()[-1]["ended_by"], "lost")
        extra.clear()
        extra.update(last_write=time.monotonic(), frames_saved=3)
        self.assertTrue(self.session._start_video_segment())
        self.session.toggle_pause(self.phase3)
        self.assertFalse(self.phase3.is_paused())
        extra["last_write"] = time.monotonic() - 5.0     # a second loss
        self._poll()
        self.assertEqual(seen, [(True, None), (True, None)])
        self.assertTrue(self.phase3.is_paused())

    def test_the_scheduled_poll_pauses_before_it_writes_any_note(self):
        """D-07 (ADR-0321): the timer callback, not only _poll_faults, takes
        permission away before a note is saved (a slow write on a failing
        drive must not hold the pause back)."""
        self._begin()
        self._quiet_start()
        self.assertIsNotNone(self.session.command_permission())    # control
        seen = []
        persist = self.session._persist_notes

        def saving():
            seen.append((self.phase3.is_paused(), self.session.command_permission()))
            return persist()

        self.session._persist_notes = saving
        runtime_errors.report("video_sidecar", OSError("disk full"),
                              kind=runtime_errors.KIND_WRITE)
        self.session._schedule_cap_poll()
        self.addCleanup(self.session.frame.after_cancel, self.session._cap_after)
        self.assertTrue(seen)
        self.assertEqual(set(seen), {(True, None)})

    def _lost_then_video_off(self):
        """Video is lost, a recovery segment opens but saves nothing, and the
        operator turns video off again (owner decision D-05)."""
        self._begin()
        self._quiet_start()
        extra = self._stall_writer()
        self._poll()
        self.assertTrue(self.phase3.is_paused())
        extra.clear()
        extra.update(last_write=time.monotonic(), frames_saved=0)
        self.assertTrue(self.session._start_video_segment())
        self.session._video_var.set(False)
        self.session._on_video_toggle()
        self.assertFalse(self.session._video_open())
        return extra

    def _answer(self, answer):
        asked = []
        self.session._confirm = lambda title, message: asked.append(message) or answer
        return asked

    def _resume_without_video_notes(self):
        return [e for e in self.session._notelog.entries()
                if e.tag == session_notes.AUTO_RESUME_WITHOUT_VIDEO]

    def test_resume_without_video_after_a_loss_needs_confirmation(self):
        """Owner decision D-05 (ADR-0321): with tracking still live, Resume
        after a loss asks first (default No) and notes the choice."""
        self._lost_then_video_off()
        asked = self._answer(False)
        self.session.toggle_pause(self.phase3)
        self.assertTrue(self.phase3.is_paused())          # No keeps it paused
        self.assertEqual(len(asked), 1)
        self.assertIn("without video", asked[0])
        self.assertEqual(self._resume_without_video_notes(), [])
        asked = self._answer(True)
        self.session.toggle_pause(self.phase3)
        self.assertFalse(self.phase3.is_paused())
        notes = self._resume_without_video_notes()
        self.assertEqual(len(notes), 1)
        self.assertIn("without video", notes[0].text)

    def test_the_dialog_comes_without_ticking_video_again(self):
        """After a loss the box unticks itself; Resume then asks, with no
        tick-and-untick needed first."""
        self._begin()
        self._quiet_start()
        extra = self._stall_writer()
        self._poll()
        self.assertTrue(self.phase3.is_paused())
        self.assertFalse(self.session._video_open())
        extra.clear()
        asked = self._answer(True)
        self.session.toggle_pause(self.phase3)
        self.assertEqual(len(asked), 1)
        self.assertFalse(self.phase3.is_paused())
        self.assertEqual(len(self._resume_without_video_notes()), 1)

    def test_a_fault_that_begins_while_asking_still_refuses(self):
        self._lost_then_video_off()

        def yes_but_the_camera_stalls(title, message):
            self.health["stale"] = True
            return True

        self.session._confirm = yes_but_the_camera_stalls
        self.session.toggle_pause(self.phase3)
        self.assertTrue(self.phase3.is_paused())
        self.assertIsNone(self.session.command_permission())
        self.assertIn("Resume refused", self.session._status_var.get())
        self.assertEqual(len(self._resume_without_video_notes()), 1)

    def test_another_fault_refuses_before_asking(self):
        self._lost_then_video_off()
        self.health["stale"] = True               # the camera sends no frames
        asked = self._answer(True)
        self.session.toggle_pause(self.phase3)
        self.assertEqual(asked, [])
        self.assertTrue(self.phase3.is_paused())
        self.assertIn("Resume refused", self.session._status_var.get())

    def test_the_path_poll_pauses_before_it_writes_a_lost_segment(self):
        """Review D round 4 (ADR-0321): the camera stops by itself and the path
        poll notices before the fault poll. Nothing is written while the task
        still has permission."""
        self._begin()
        self._quiet_start()
        self.assertIsNotNone(self.session.command_permission())   # control
        seen = []
        for name in ("_write_manifest", "_persist_notes", "_write_deliveries"):
            real = getattr(self.session, name)

            def watched(*a, _real=real, **k):
                seen.append((self.phase3.is_paused(), self.session.command_permission()))
                return _real(*a, **k)

            setattr(self.session, name, watched)
        self.camera._recording = False            # the encode thread stopped it
        self.session._resolve_paths(reschedule=True)
        self.addCleanup(self.session.frame.after_cancel, self.session._resolve_after)
        self.assertEqual(self.session._video_segments()[-1]["ended_by"], "lost")
        self.assertTrue(seen)
        self.assertEqual(set(seen), {(True, None)})

    def test_unticking_after_the_camera_stopped_itself_is_a_loss(self):
        """Review D round 4 (ADR-0321): the fault poll paused, then the
        operator unticked Record video before the path poll ran. That is
        still a loss, and Resume asks before going on without video."""
        self._begin()
        self._quiet_start()
        self.camera._recording = False            # the encode thread stopped it
        self._poll()
        self.assertTrue(self.phase3.is_paused())
        self.session._video_var.set(False)
        self.session._on_video_toggle()
        self.assertEqual(self.session._video_segments()[-1]["ended_by"], "lost")
        asked = self._answer(False)
        self.session.toggle_pause(self.phase3)
        self.assertEqual(len(asked), 1)
        self.assertTrue(self.phase3.is_paused())
        self.assertIsNone(self.session.command_permission())

    def test_resume_after_a_saved_recovery_segment_asks_nothing(self):
        """Control: once a recovery segment has saved a frame, turning video
        off later is ordinary deliberate video-off."""
        self._begin()
        self._quiet_start()
        extra = self._stall_writer()
        self._poll()
        extra.clear()
        extra.update(last_write=time.monotonic(), frames_saved=2)
        self.assertTrue(self.session._start_video_segment())
        self.assertEqual(self.session.resume_refusal(), "")
        self.session._video_var.set(False)
        self.session._on_video_toggle()
        self.session._confirm = lambda *_: self.fail("asked")
        self.session.toggle_pause(self.phase3)
        self.assertFalse(self.phase3.is_paused())

    def test_stop_with_video_files_still_open_is_not_a_clean_end(self):
        folder = self._begin()
        self._quiet_start()
        stop = self.camera.stop_recording

        def timed_out():
            stop()
            return False

        self.camera.stop_recording = timed_out
        self._stop()
        self.assertIn("VIDEO NOT CLOSED CLEANLY", self.session._status_var.get())
        sid = os.path.basename(folder)
        with open(os.path.join(folder, f"session_{sid}.json"), encoding="utf-8") as fh:
            manifest = json.load(fh)
        seg = manifest["video"]["segments"][-1]
        self.assertEqual(seg["ended_by"], "lost")
        self.assertTrue(seg["close_incomplete"])
        layout = recording_layout.from_manifest(manifest)
        self.assertTrue(layout.segments[-1].close_incomplete)

    def test_a_camera_that_stopped_a_failed_segment_itself_is_asked_at_stop(self):
        """D-06 (ADR-0321): a frame write failed just before Stop and the
        camera ended the recording by itself; Stop still asks it, so the
        segment is lost and close_incomplete with a Stop warning."""
        folder = self._begin()
        self._quiet_start()
        stop = self.camera.stop_recording
        asked = []

        def claimed():
            asked.append(self.camera._recording)
            stop()
            return False

        self.camera._recording = False          # the encode thread stopped it
        self.camera.stop_recording = claimed
        self._stop()
        self.assertEqual(asked, [False])
        self.assertIn("VIDEO NOT CLOSED CLEANLY", self.session._status_var.get())
        sid = os.path.basename(folder)
        with open(os.path.join(folder, f"session_{sid}.json"), encoding="utf-8") as fh:
            seg = json.load(fh)["video"]["segments"][-1]
        self.assertEqual(seg["ended_by"], "lost")
        self.assertTrue(seg["close_incomplete"])

    def test_a_recovery_segment_keeps_the_lost_segments_close_failure(self):
        """P1 (ADR-0321): the camera stopped segment 1 by itself and its close
        failed. Starting a recovery segment must not wipe that: segment 1
        keeps close_incomplete through Stop, with the Stop warning."""
        folder = self._begin()
        self._quiet_start()
        stop = self.camera.stop_recording
        failure = {"unclaimed": True}

        def claimed():
            if not self.camera._recording and failure["unclaimed"]:
                failure["unclaimed"] = False      # what CameraView reports once
                return False
            return stop()

        start = self.camera.start_recording

        def opened(*args, **kwargs):
            failure["unclaimed"] = False          # CameraView forgets it at open
            return start(*args, **kwargs)

        self.camera.stop_recording = claimed
        self.camera.start_recording = opened
        self.camera._recording = False            # the encode thread stopped it
        self.session._resolve_paths(reschedule=True)
        self.assertEqual(self.session._video_segments()[-1]["ended_by"], "lost")
        self.assertTrue(self.session._start_video_segment())
        self._stop()
        self.assertIn("VIDEO NOT CLOSED CLEANLY", self.session._status_var.get())
        sid = os.path.basename(folder)
        with open(os.path.join(folder, f"session_{sid}.json"), encoding="utf-8") as fh:
            first, second = json.load(fh)["video"]["segments"]
        self.assertEqual(first["ended_by"], "lost")
        self.assertTrue(first.get("close_incomplete"))
        self.assertFalse(second.get("close_incomplete"))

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

    def test_partial_files_of_a_failed_first_segment_are_kept(self):
        self._begin()
        folder = self.session._video_dir
        sid = self.session._session_id
        other = recording_layout.segment_stem(sid, 2) + ".mkv"
        for name in (sid + ".mkv", sid + ".csv", other):
            with open(os.path.join(folder, name), "w") as fh:
                fh.write("partial")
        before = set(os.listdir(folder))
        self.session._keep_partial_segment_files(1)
        left = set(os.listdir(folder))
        self.assertIn(sid + ".mkv.partial1", left)
        self.assertIn(sid + ".csv.partial1", left)
        self.assertNotIn(sid + ".mkv", left)
        self.assertIn(other, left)                        # segment 2's, untouched
        self.assertEqual(len(left), len(before))

    def test_retrying_video_from_off_keeps_the_failed_first_try(self):
        self._prepare()
        self.session._video_var.set(False)
        self.session._on_choice_changed()
        self._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        folder = self.session._video_dir
        sid = self.session._session_id
        with open(os.path.join(folder, sid + ".mkv"), "w") as fh:
            fh.write("first try")                         # a failed open left it
        self.session._open_segment(1)
        names = os.listdir(folder)
        self.assertIn(sid + ".mkv.partial1", names)
        with open(os.path.join(folder, sid + ".mkv.partial1")) as fh:
            self.assertEqual(fh.read(), "first try")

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

    def _start_space(self, free_gb):
        """Try Start with ``free_gb`` free; the minutes and codec checked."""
        seen = []
        real = disk_space.start_space_check

        def spy(free, codec, minutes):
            seen.append((codec, minutes))
            return real(free, codec, minutes)
        self._prepare()
        with mock.patch.object(self.session, "_show_refusal",
                               lambda r: self._refusals.append(r)), \
                mock.patch.object(session_controller.disk_space,
                                  "start_space_check", spy), \
                mock.patch.object(session_controller.shutil, "disk_usage",
                                  return_value=mock.Mock(free=int(free_gb * 1e9))):
            self.session._start_session()
        return seen[-1]

    def test_start_space_uses_the_frozen_session_limit(self):
        """Final review FINAL-SPACE-LIMIT: Start read no limit and assumed
        90 min (admitted 120 min at 41 GB, refused 60 min at 30 GB)."""
        self._check_start_space(
            [({"enabled": True, "max_minutes": 120}, 41, 120.0, False),
             ({"enabled": True, "max_minutes": 180}, 41, 180.0, False),
             ({"enabled": True, "max_minutes": 60}, 30, 60.0, True)])

    def test_start_space_without_a_limit_assumes_the_default(self):
        self._check_start_space(
            [({"enabled": False, "max_minutes": 60}, 30, None, False),
             ({"enabled": False, "max_minutes": 60}, 41, None, True)])

    def _check_start_space(self, cases):
        """One admitted Start per test: a second within the same second
        would reuse the session id."""
        for cap, free_gb, minutes, admitted in cases:
            with self.subTest(cap=cap, free_gb=free_gb):
                self._refusals = []
                wiring._change_config(self.phase3, session_cap=cap)
                codec, used = self._start_space(free_gb)
                self.assertEqual((codec, used), ("h264", minutes))
                self.assertEqual(self.session.is_active(), admitted,
                                 [r.title for r in self._refusals]
                                 or self.session._status_var.get())
                self.assertEqual(bool(self._refusals), not admitted)
                if admitted:
                    self.assertEqual(self.session._plan_minutes, minutes)
                    self._stop()

    def _minutes_left(self):
        seen = []

        def spy(free, codec, warn_gb, minutes_left=None):
            seen.append(minutes_left)
            return disk_space.LEVEL_OK
        with mock.patch.object(session_controller.disk_space, "storage_level", spy):
            self._poll()
        return seen[-1]

    def test_running_warning_counts_training_time_not_pauses(self):
        wiring._change_config(self.phase3, session_cap={"enabled": True,
                                                        "max_minutes": 120})
        self._begin()
        self._quiet_start(600)                          # 10 min of training
        self.assertAlmostEqual(self._minutes_left(), 110, delta=0.1)
        self.session.toggle_pause(self.phase3)
        self.assertTrue(self.phase3.is_paused())
        self._minutes_left()                            # the poll sees the pause
        self.session._fault_started_mono -= 1200        # 20 min paused
        self.session._paused_since -= 1200
        self.assertAlmostEqual(self._minutes_left(), 110, delta=0.1)
        self.session.toggle_pause(self.phase3)
        self.assertAlmostEqual(self._minutes_left(), 110, delta=0.1)
        self.assertAlmostEqual(self.session._paused_s, 1200, delta=6)

    def test_free_recording_has_no_plan_limit(self):
        from tmaze.core.session import session_meta
        self.assertIsNone(self.session._plan_limit_minutes(None, session_meta.MODE_FREE))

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
