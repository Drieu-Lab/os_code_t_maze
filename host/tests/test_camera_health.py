"""
test_camera_health.py - headless unit tests for the pure camera-health core
(camera_health.py). No hardware, no Tk. See docs/decisions/0147.

The one thing worth pinning: an incomplete grab must ADVANCE last_block so it
does not manufacture a phantom source drop for the next good frame (the pre-0147
double-count where src-drop mirrored incomplete one-for-one, bug #260810).

Run from host/:
    python -m unittest test_camera_health
"""

from __future__ import annotations

import unittest

from tmaze.core.camera_health import (BlockIdUnwrapper, account_block_gap, block_id_step,
                                      fps_measured, recording_deltas)


def unwrap(ids):
    u = BlockIdUnwrapper()
    return [u.feed(i) for i in ids]


class TestBlockIdUnwrapper(unittest.TestCase):
    """ADR-0250: a count that never restarts, safe for rows one frame late."""

    def test_restart_adds_one_cycle(self):
        self.assertEqual(unwrap([65534, 65535, 1, 2]), [65534, 65535, 65536, 65537])
        self.assertEqual(unwrap([65534, 2]), [65534, 65537])        # 65535 and 1 dropped

    def test_first_id_is_kept_as_is(self):
        self.assertEqual(unwrap([36896, 36897]), [36896, 36897])

    def test_rows_one_frame_late_across_the_restart(self):
        # Seen in 600_20261102_150401 / 602_20261109_142308 / 602_20261119_144414.
        self.assertEqual(unwrap([65533, 1, 65535, 3, 2, 5]),
                         [65533, 65536, 65535, 65538, 65537, 65540])
        self.assertEqual(unwrap([10, 12, 11]), [10, 12, 11])

    def test_two_restarts(self):
        out = unwrap([65535, 1, 65535, 1])
        self.assertEqual(out, [65535, 65536, 65535, 65536])   # back and forth by one
        out = unwrap(list(range(65530, 65536)) + list(range(1, 65536)) + [1, 2])
        self.assertEqual(out[-1], 65530 + len(out) - 1)

    def test_blank_ids_are_skipped_without_losing_the_count(self):
        u = BlockIdUnwrapper()
        self.assertEqual([u.feed(65535), u.feed(""), u.feed(None), u.feed("1")],
                         [65535, None, None, 65536])

    def test_anchor_removes_the_start_offset_mismatch(self):
        # ADR-0252: the video started at 65534; the sidecar's first row is
        # 65535 and the DLC file's first row is 2 (past the restart). Without
        # the anchor the DLC file would read 2 for a frame the sidecar calls
        # 65537; with the shared anchor both agree.
        side, dlc = BlockIdUnwrapper(65534), BlockIdUnwrapper(65534)
        self.assertEqual([side.feed(i) for i in (65535, 1, 2)], [65535, 65536, 65537])
        self.assertEqual([dlc.feed(i) for i in (2, 3)], [65537, 65538])
        self.assertEqual(BlockIdUnwrapper().feed(2), 2)

    def test_anchor_allows_a_row_from_just_before_it(self):
        self.assertEqual(BlockIdUnwrapper(1).feed(65535), 0)


class TestBlockIdStep(unittest.TestCase):
    def test_steps(self):
        self.assertEqual(block_id_step(10, 12), 2)
        self.assertEqual(block_id_step(10, 10), 0)
        self.assertEqual(block_id_step(65535, 1), 1)
        self.assertEqual(block_id_step(65534, 2), 3)
        self.assertEqual(block_id_step(12, 10), 65533)   # behind = a huge step


class TestAccountBlockGap(unittest.TestCase):
    def test_first_frame_seeds_last_block_no_drop(self):
        self.assertEqual(account_block_gap(None, 10), (10, 0))

    def test_consecutive_frames_no_drop(self):
        self.assertEqual(account_block_gap(10, 11), (11, 0))

    def test_single_frame_gap_counts_one(self):
        # block 10 -> 12 means block 11 was never received.
        self.assertEqual(account_block_gap(10, 12), (12, 1))

    def test_multi_frame_gap_counts_the_whole_run(self):
        # block 10 -> 15 means 11,12,13,14 were never received.
        self.assertEqual(account_block_gap(10, 15), (15, 4))

    def test_missing_block_id_leaves_tally_untouched(self):
        self.assertEqual(account_block_gap(10, None), (10, 0))

    def test_missing_block_id_on_first_frame_stays_unseeded(self):
        self.assertEqual(account_block_gap(None, None), (None, 0))

    def test_duplicate_block_id_counts_nothing(self):
        self.assertEqual(account_block_gap(10, 10), (10, 0))

    def test_out_of_order_keeps_running_max_no_negative(self):
        # A lower BlockID (out-of-order / counter wrap) must not yield a negative
        # drop or rewind last_block.
        self.assertEqual(account_block_gap(10, 7), (10, 0))

    def test_counter_wrap_is_a_step_forward(self):
        # The BlockID counts 1..65535 then starts again at 1 (ADR-0241); before
        # the fix last_block froze at 65535 and drops went uncounted afterwards.
        self.assertEqual(account_block_gap(65535, 1), (1, 0))
        self.assertEqual(account_block_gap(65534, 2), (2, 2))   # 65535 and 1 lost
        self.assertEqual(account_block_gap(1, 3), (3, 1))       # counting continues

    def test_out_of_order_across_the_wrap_counts_nothing(self):
        self.assertEqual(account_block_gap(1, 65535), (1, 0))

    def test_incomplete_grab_does_not_double_count(self):
        # Walk a good frame, then an INCOMPLETE grab (still a delivered buffer,
        # so its BlockID is folded in the same way), then the next good frame.
        # The incomplete grab advances last_block, so the next good frame sees no
        # gap - i.e. incomplete is counted once (by the caller), never twice.
        last = 100
        last, gap = account_block_gap(last, 101)   # good frame
        self.assertEqual((last, gap), (101, 0))
        last, gap = account_block_gap(last, 102)   # incomplete grab (delivered)
        self.assertEqual((last, gap), (102, 0))
        last, gap = account_block_gap(last, 103)   # next good frame
        self.assertEqual((last, gap), (103, 0))

    def test_true_source_drop_around_incomplete_still_counted(self):
        # If frames are genuinely lost, the gap is still counted even though an
        # incomplete grab sits in the middle.
        last = 100
        last, gap = account_block_gap(last, 103)   # 101,102 truly lost
        self.assertEqual((last, gap), (103, 2))


class TestRecordingDeltas(unittest.TestCase):
    def test_deltas_are_current_minus_baseline(self):
        base = {"grabbed": 1000, "src_drops": 5, "incomplete": 2,
                "queue_drops": 1, "track_skips": 3, "saved": 0}
        cur = {"grabbed": 1600, "src_drops": 8, "incomplete": 2,
               "queue_drops": 4, "track_skips": 3, "saved": 590}
        self.assertEqual(
            recording_deltas(cur, base),
            {"grabbed": 600, "src_drops": 3, "incomplete": 0,
             "queue_drops": 3, "track_skips": 0, "saved": 590})

    def test_missing_baseline_key_treated_as_zero(self):
        self.assertEqual(recording_deltas({"grabbed": 10}, {}), {"grabbed": 10})

    def test_negative_delta_clamped_to_zero(self):
        # A counter reset (current below baseline) must never report a negative.
        self.assertEqual(recording_deltas({"src_drops": 2}, {"src_drops": 9}),
                         {"src_drops": 0})


class TestFpsMeasured(unittest.TestCase):
    def test_mean_rate_over_saved_span(self):
        # 31 frames over a 1.0 s span = 30 intervals -> 30 fps.
        self.assertAlmostEqual(fps_measured(31, 1000.0, 1001.0), 30.0)

    def test_uses_n_minus_one_intervals(self):
        # 2 frames 0.5 s apart is one interval -> 2 fps (not 4).
        self.assertAlmostEqual(fps_measured(2, 100.0, 100.5), 2.0)

    def test_none_below_two_frames(self):
        self.assertIsNone(fps_measured(1, 100.0, 100.0))
        self.assertIsNone(fps_measured(0, None, None))

    def test_none_on_nonpositive_or_absent_span(self):
        self.assertIsNone(fps_measured(100, 100.0, 100.0))   # zero span
        self.assertIsNone(fps_measured(100, 101.0, 100.0))   # negative span
        self.assertIsNone(fps_measured(100, None, 100.0))    # no first stamp
        self.assertIsNone(fps_measured(100, 100.0, None))    # no last stamp


if __name__ == "__main__":
    unittest.main()
