"""
test_fault_policy.py - headless tests for the session fault decisions.

Covers fault_policy.SessionFaults (docs/decisions/0317, design section 9):
which observations are faults, their priority and action, the latched loss of
a behavioural record, Free Recording and after-limit downgrades, deliberate
video-off and tracking-off, the unseen-rat case, and what blocks Resume.

Run from host/:  python -m unittest tests.test_fault_policy
"""

from __future__ import annotations

import unittest

from tmaze.core import disk_space
from tmaze.core.session import fault_policy as fp
from tmaze.vision import tracker

T0 = 1000.0


def obs(now: float = T0 + 60.0, **kw) -> fp.Observations:
    """A healthy session 60 s after Start unless overridden."""
    kw.setdefault("last_frame_at", now - 0.04)
    kw.setdefault("last_usable_track_at", now - 0.08)
    return fp.Observations(now=now, started_at=T0, **kw)


class TestHealthy(unittest.TestCase):
    def test_healthy_session_has_no_fault(self):
        a = fp.SessionFaults().assess(obs())
        self.assertEqual(a.faults, ())
        self.assertEqual(a.action, fp.ACTION_NONE)
        self.assertEqual(a.pause_cause, "")
        self.assertTrue(a.manual_rewards_allowed)
        self.assertFalse(a.close_video)

    def test_priority_order(self):
        self.assertEqual(fp.PRIORITY, (
            fp.RECORD_LOST, fp.CAMERA_FAILED, fp.TRACKER_FAILED, fp.VIDEO_LOST,
            fp.SPACE_IMMEDIATE, fp.TRACKING_OFF, fp.SPACE_CRITICAL,
            fp.SPACE_LOW, fp.HEAD_HELPER_STOPPED))


class TestRecordLost(unittest.TestCase):
    def test_each_behavioural_writer_halts_and_blocks_manual_rewards(self):
        for source in sorted(fp.RECORD_SOURCES):
            with self.subTest(source=source):
                a = fp.SessionFaults().assess(obs(failed_sources=frozenset({source})))
                self.assertEqual(a.action, fp.ACTION_HALT)
                self.assertEqual(a.pause_cause, fp.RECORD_LOST)
                self.assertTrue(a.halted)
                self.assertFalse(a.manual_rewards_allowed)
                self.assertIn(source, a.faults[0].text)

    def test_other_sources_are_not_a_lost_record(self):
        for source in ("session_summary", "manifest", "notes", "tracker",
                       "camera_grab", "phase3_cue_send", "dlc_head_file"):
            with self.subTest(source=source):
                a = fp.SessionFaults().assess(obs(failed_sources=frozenset({source})))
                self.assertNotIn(fp.RECORD_LOST, a.kinds())

    def test_halt_latches_after_the_file_saves_again(self):
        faults = fp.SessionFaults()
        faults.assess(obs(failed_sources=frozenset({"phase3_trial_file"})))
        a = faults.assess(obs(now=T0 + 90.0))
        self.assertEqual(a.action, fp.ACTION_HALT)
        self.assertFalse(a.manual_rewards_allowed)
        self.assertIn("phase3_trial_file", a.faults[0].text)
        blockers = faults.resume_blockers(obs(now=T0 + 90.0), limit_reached=False,
                                          new_segment_confirmed=True)
        self.assertEqual(len(blockers), 1)
        self.assertIn("Start a new session", blockers[0])

    def test_lost_record_outranks_a_camera_failure(self):
        a = fp.SessionFaults().assess(obs(camera_open=False,
                                          failed_sources=frozenset({"serial_file"})))
        self.assertEqual(a.kinds()[:2], (fp.RECORD_LOST, fp.CAMERA_FAILED))
        self.assertEqual(a.action, fp.ACTION_HALT)
        self.assertEqual(a.pause_cause, fp.RECORD_LOST)

    def test_free_recording_still_blocks_manual_rewards(self):
        a = fp.SessionFaults().assess(obs(task_active=False,
                                          failed_sources=frozenset({"manual_pulse"})))
        self.assertEqual(a.action, fp.ACTION_HALT)
        self.assertFalse(a.manual_rewards_allowed)


class TestCamera(unittest.TestCase):
    def test_camera_not_open_pauses_at_once(self):
        a = fp.SessionFaults().assess(obs(camera_open=False))
        self.assertEqual(a.kinds(), (fp.CAMERA_FAILED,))
        self.assertEqual(a.action, fp.ACTION_PAUSE_NOW)
        self.assertEqual(a.pause_cause, fp.CAMERA_FAILED)
        self.assertTrue(a.manual_rewards_allowed)

    def test_longest_measured_normal_gap_is_not_a_fault(self):
        a = fp.SessionFaults().assess(obs(last_frame_at=T0 + 60.0 - 0.497))
        self.assertEqual(a.faults, ())

    def test_stall_threshold_boundary(self):
        at = fp.SessionFaults().assess(obs(last_frame_at=T0 + 60.0 - fp.STALL_S,
                                           last_usable_track_at=T0 + 59.0))
        self.assertNotIn(fp.CAMERA_FAILED, at.kinds())
        past = fp.SessionFaults().assess(obs(last_frame_at=T0 + 60.0 - 2.1))
        self.assertEqual(past.kinds(), (fp.CAMERA_FAILED,))
        self.assertIn("2.1 s", past.faults[0].text)

    def test_no_frame_since_start_counts_from_start(self):
        early = fp.SessionFaults().assess(obs(now=T0 + 1.5, last_frame_at=None,
                                              last_usable_track_at=None))
        self.assertEqual(early.faults, ())
        late = fp.SessionFaults().assess(obs(now=T0 + 2.5, last_frame_at=None,
                                             last_usable_track_at=None))
        self.assertEqual(late.kinds(), (fp.CAMERA_FAILED,))

    def test_a_failed_camera_is_not_also_reported_as_the_tracker(self):
        a = fp.SessionFaults().assess(obs(last_frame_at=T0 + 50.0,
                                          last_usable_track_at=T0 + 50.0))
        self.assertEqual(a.kinds(), (fp.CAMERA_FAILED,))


class TestTracker(unittest.TestCase):
    def test_no_usable_result_while_frames_arrive_pauses(self):
        a = fp.SessionFaults().assess(obs(last_usable_track_at=T0 + 57.0))
        self.assertEqual(a.kinds(), (fp.TRACKER_FAILED,))
        self.assertEqual(a.action, fp.ACTION_PAUSE_NOW)
        self.assertEqual(a.pause_cause, fp.TRACKER_FAILED)

    def test_unseen_rat_states_are_usable_answers(self):
        for state in (tracker.STATE_ACQUIRING, tracker.STATE_COASTING,
                      tracker.STATE_LOST, tracker.STATE_TRACKING):
            with self.subTest(state=state):
                self.assertTrue(fp.usable_track_state(state))

    def test_no_reference_and_mismatch_are_not_answers(self):
        self.assertEqual(fp.UNUSABLE_TRACK_STATES,
                         {tracker.STATE_NO_REFERENCE, tracker.STATE_REF_MISMATCH})
        self.assertFalse(fp.usable_track_state(tracker.STATE_NO_REFERENCE))
        self.assertFalse(fp.usable_track_state(tracker.STATE_REF_MISMATCH))
        self.assertFalse(fp.usable_track_state(None))

    def test_rat_climbing_for_ten_minutes_never_pauses(self):
        faults = fp.SessionFaults()
        for s in range(0, 600, 5):
            now = T0 + 60.0 + s
            a = faults.assess(obs(now=now, last_frame_at=now - 0.04,
                                  last_usable_track_at=now - 0.08))
            self.assertEqual(a.faults, (), f"paused at {s} s")

    def test_tracker_is_not_judged_while_tracking_is_off(self):
        a = fp.SessionFaults().assess(obs(task_active=False, tracking_on=False,
                                          last_usable_track_at=T0))
        self.assertEqual(a.faults, ())


class TestTrackingOff(unittest.TestCase):
    def test_tracking_off_during_a_task_pauses(self):
        a = fp.SessionFaults().assess(obs(tracking_on=False))
        self.assertEqual(a.kinds(), (fp.TRACKING_OFF,))
        self.assertEqual(a.pause_cause, fp.TRACKING_OFF)

    def test_resume_allowed_once_tracking_is_back_on(self):
        faults = fp.SessionFaults()
        self.assertTrue(faults.resume_blockers(obs(tracking_on=False),
                                               limit_reached=False,
                                               new_segment_confirmed=True))
        self.assertEqual(faults.resume_blockers(obs(), limit_reached=False,
                                                new_segment_confirmed=True), [])


class TestVideo(unittest.TestCase):
    def test_requested_video_not_saving_pauses(self):
        a = fp.SessionFaults().assess(obs(video_requested=True, video_saving=False))
        self.assertEqual(a.kinds(), (fp.VIDEO_LOST,))
        self.assertEqual(a.action, fp.ACTION_PAUSE_NOW)

    def test_video_writer_failure_pauses(self):
        for source in sorted(fp.VIDEO_SOURCES):
            with self.subTest(source=source):
                a = fp.SessionFaults().assess(obs(video_requested=True,
                                                  failed_sources=frozenset({source})))
                self.assertEqual(a.kinds(), (fp.VIDEO_LOST,))
                self.assertIn(source, a.faults[0].text)

    def test_a_writer_saving_nothing_while_frames_arrive_pauses(self):
        now = T0 + 60.0
        a = fp.SessionFaults().assess(obs(video_requested=True,
                                          video_last_write_at=now - 5.0))
        self.assertEqual(a.kinds(), (fp.VIDEO_LOST,))
        self.assertEqual(a.action, fp.ACTION_PAUSE_NOW)
        self.assertIn("no frame saved for 5.0 s", a.faults[0].text)
        for healthy in (now - 0.5, None):
            self.assertEqual(fp.SessionFaults().assess(obs(
                video_requested=True, video_last_write_at=healthy)).faults, ())
        # A camera that sends nothing is the camera's fault, not the writer's.
        a = fp.SessionFaults().assess(obs(video_requested=True,
                                          last_frame_at=now - 5.0,
                                          video_last_write_at=now - 5.0))
        self.assertEqual(a.kinds(), (fp.CAMERA_FAILED,))

    def test_a_lost_record_latches_between_assessments(self):
        faults = fp.SessionFaults()
        self.assertFalse(faults.latch_record_loss({"video_file"}))
        self.assertTrue(faults.latch_record_loss({"serial_file"}))
        self.assertTrue(faults.latch_record_loss(set()))
        self.assertTrue(faults.assess(obs()).halted)

    def test_deliberate_video_off_is_not_a_fault(self):
        a = fp.SessionFaults().assess(obs(video_requested=False, video_saving=False,
                                          failed_sources=frozenset({"video_close"})))
        self.assertEqual(a.faults, ())


class TestHeadHelper(unittest.TestCase):
    def test_stopped_helper_in_head_mode_warns_only(self):
        a = fp.SessionFaults().assess(obs(head_mode=True, head_helper_running=False))
        self.assertEqual(a.kinds(), (fp.HEAD_HELPER_STOPPED,))
        self.assertEqual(a.action, fp.ACTION_WARN)
        self.assertEqual(a.pause_cause, "")

    def test_body_centre_session_ignores_the_helper(self):
        a = fp.SessionFaults().assess(obs(head_mode=False, head_helper_running=False))
        self.assertEqual(a.faults, ())


class TestSpace(unittest.TestCase):
    def test_low_warns(self):
        a = fp.SessionFaults().assess(obs(space_level=disk_space.LEVEL_LOW))
        self.assertEqual(a.kinds(), (fp.SPACE_LOW,))
        self.assertEqual(a.action, fp.ACTION_WARN)

    def test_critical_pauses_between_trials_and_closes_video(self):
        a = fp.SessionFaults().assess(obs(space_level=disk_space.LEVEL_CRITICAL,
                                          video_requested=True))
        self.assertEqual(a.action, fp.ACTION_PAUSE_BETWEEN_TRIALS)
        self.assertEqual(a.pause_cause, fp.SPACE_CRITICAL)
        self.assertTrue(a.close_video)

    def test_immediate_pauses_now_and_closes_video(self):
        a = fp.SessionFaults().assess(obs(space_level=disk_space.LEVEL_IMMEDIATE,
                                          video_requested=True))
        self.assertEqual(a.action, fp.ACTION_PAUSE_NOW)
        self.assertEqual(a.pause_cause, fp.SPACE_IMMEDIATE)
        self.assertTrue(a.close_video)

    def test_no_video_to_close_after_video_off(self):
        a = fp.SessionFaults().assess(obs(space_level=disk_space.LEVEL_IMMEDIATE))
        self.assertFalse(a.close_video)


class TestCombined(unittest.TestCase):
    def test_camera_failure_with_critical_space_pauses_now(self):
        a = fp.SessionFaults().assess(obs(camera_open=False,
                                          space_level=disk_space.LEVEL_CRITICAL,
                                          video_requested=True, video_saving=False,
                                          head_mode=True, head_helper_running=False))
        self.assertEqual(a.kinds(), (fp.CAMERA_FAILED, fp.VIDEO_LOST,
                                     fp.SPACE_CRITICAL, fp.HEAD_HELPER_STOPPED))
        self.assertEqual(a.action, fp.ACTION_PAUSE_NOW)
        self.assertEqual(a.pause_cause, fp.CAMERA_FAILED)


class TestNoActiveTask(unittest.TestCase):
    def test_free_recording_warns_instead_of_pausing(self):
        a = fp.SessionFaults().assess(obs(task_active=False, camera_open=False,
                                          video_requested=True, video_saving=False,
                                          space_level=disk_space.LEVEL_CRITICAL))
        self.assertEqual(a.kinds(), (fp.CAMERA_FAILED, fp.VIDEO_LOST,
                                     fp.SPACE_CRITICAL))
        self.assertTrue(all(f.action == fp.ACTION_WARN for f in a.faults))
        self.assertEqual(a.action, fp.ACTION_WARN)
        self.assertEqual(a.pause_cause, "")
        self.assertIn("gap is recorded", a.faults[0].text)
        self.assertFalse(a.close_video)

    def test_free_recording_closes_video_when_space_is_urgent(self):
        a = fp.SessionFaults().assess(obs(task_active=False, video_requested=True,
                                          space_level=disk_space.LEVEL_IMMEDIATE))
        self.assertEqual(a.action, fp.ACTION_WARN)
        self.assertTrue(a.close_video)

    def test_tracking_off_without_a_task_is_fine(self):
        a = fp.SessionFaults().assess(obs(task_active=False, tracking_on=False))
        self.assertEqual(a.faults, ())

    def test_after_the_limit_resume_cannot_reopen_training(self):
        faults = fp.SessionFaults()
        blockers = faults.resume_blockers(obs(task_active=False), limit_reached=True,
                                          new_segment_confirmed=True)
        self.assertEqual(len(blockers), 1)
        self.assertIn("limit", blockers[0])


class TestResume(unittest.TestCase):
    def test_blocked_while_a_pausing_fault_remains(self):
        blockers = fp.SessionFaults().resume_blockers(
            obs(camera_open=False), limit_reached=False, new_segment_confirmed=True)
        self.assertEqual(len(blockers), 1)
        self.assertIn("camera", blockers[0])

    def test_warnings_do_not_block(self):
        blockers = fp.SessionFaults().resume_blockers(
            obs(space_level=disk_space.LEVEL_LOW, head_mode=True,
                head_helper_running=False),
            limit_reached=False, new_segment_confirmed=True)
        self.assertEqual(blockers, [])

    def test_video_needs_a_confirmed_new_segment(self):
        faults = fp.SessionFaults()
        waiting = faults.resume_blockers(obs(video_requested=True),
                                         limit_reached=False,
                                         new_segment_confirmed=False)
        self.assertEqual(len(waiting), 1)
        self.assertIn("new video segment", waiting[0])
        self.assertEqual(faults.resume_blockers(obs(video_requested=True),
                                                limit_reached=False,
                                                new_segment_confirmed=True), [])

    def test_no_segment_needed_after_video_off(self):
        self.assertEqual(fp.SessionFaults().resume_blockers(
            obs(video_requested=False), limit_reached=False,
            new_segment_confirmed=False), [])

    def test_critical_space_blocks_even_with_a_new_segment(self):
        blockers = fp.SessionFaults().resume_blockers(
            obs(video_requested=True, space_level=disk_space.LEVEL_CRITICAL),
            limit_reached=False, new_segment_confirmed=True)
        self.assertEqual(len(blockers), 1)
        self.assertIn("nearly full", blockers[0])


if __name__ == "__main__":
    unittest.main()
