"""Tests for tmaze.core.dlc_frame_pick and tmaze.tools.dlc_pick_frames (no video)."""

import unittest

from tmaze.core import dlc_frame_pick as P
from tmaze.core.maze_state import ZoneMap
from tmaze.tools import dlc_pick_frames as T


class TestUnwrap(unittest.TestCase):
    def test_restart_adds_one_cycle_and_small_drops_do_not(self):
        # The counter runs 1..65535 then restarts at 1 (ADR-0241).
        self.assertEqual(P.unwrap_block_ids([65534, 65535, 1, 2]), [65534, 65535, 65536, 65537])
        self.assertEqual(P.unwrap_block_ids([10, 12, 11]), [10, 12, 11])

    def test_a_late_row_at_the_restart_is_not_a_second_restart(self):
        # ADR-0250: the old rule made this 65533, 65536, 131070, ...
        self.assertEqual(P.unwrap_block_ids([65533, 1, 65535, 3]), [65533, 65536, 65535, 65538])


class TestPick(unittest.TestCase):
    def test_lowest_first_spaced_and_capped_per_region(self):
        c = [P.Candidate(100, "well_side", 0.1), P.Candidate(101, "well_side", 0.05),
             P.Candidate(300, "well_side", 0.3), P.Candidate(500, "well_side", 0.2),
             P.Candidate(102, "returns", 0.0), P.Candidate(900, "returns", 0.5),
             P.Candidate(950, "returns", 0.9)]
        got = P.pick(c, per_region=2, min_gap=50)
        self.assertEqual([(g.frame_idx, g.region) for g in got],
                         [(102, "returns"), (300, "well_side"), (500, "well_side"),
                          (900, "returns")])

    def test_only_frames_where_the_body_is_seen_and_the_head_is_not(self):
        self.assertTrue(P.head_unsure_body_seen(0.2, [0.1, 0.9, None, 0.3]))
        self.assertFalse(P.head_unsure_body_seen(-1.0, [-1.0, -1.0, -1.0, -1.0]))
        self.assertFalse(P.head_unsure_body_seen(0.7, [0.9]))
        self.assertFalse(P.head_unsure_body_seen(None, [0.9]))

    def test_region_and_image_name(self):
        self.assertEqual(P.region_of("LEFT_RETURN"), "returns")
        self.assertIsNone(P.region_of(None))
        self.assertEqual(P.image_name(42, 93276), "img00042.png")


class TestCandidates(unittest.TestCase):
    def test_join_survives_the_block_id_restart(self):
        zones = ZoneMap.from_dict({"zones": [
            {"name": "HUB", "polygon_norm": [[0, 0], [0.5, 0], [0.5, 1], [0, 1]]},
            {"name": "CENTRAL_STEM", "polygon_norm": [[0.5, 0], [1, 0], [1, 1], [0.5, 1]]}]})
        ids = [65534, 65535, 1, 2]
        side = [{"frame_idx": str(i), "cam_block_id": str(b), "track_state": "TRACKING",
                 "track_cx": "10", "track_cy": "10"} for i, b in enumerate(ids)]
        side[1]["track_state"] = "LOST"
        lk = ["0.9", "0.1", "0.2", "0.3"]
        neck = ["0.9", "0.9", "0.9", "0.1"]
        dlc = [{"cam_block_id": str(b), "dlc_status": "low", "head_center_likelihood": l,
                "neck_likelihood": n} for b, l, n in zip(ids, lk, neck)]
        cands, rows = T.candidates(side, dlc, zones, 100, 100, ["well_side"])
        self.assertEqual([(c.frame_idx, c.likelihood) for c in cands], [(2, 0.2)])
        self.assertIs(rows[2], dlc[2])

    def test_unwrapped_column_is_used_when_present(self):
        zones = ZoneMap.from_dict({"zones": [
            {"name": "HUB", "polygon_norm": [[0, 0], [1, 0], [1, 1], [0, 1]]}]})
        ids = [65534, 65535, 1, 2]
        side = [{"frame_idx": str(i), "cam_block_id": str(b), "track_state": "TRACKING",
                 "track_cx": "10", "track_cy": "10"} for i, b in enumerate(ids)]
        # Late row at the restart; the written column has it right (ADR-0250).
        order = [(65534, 65534), (1, 65536), (65535, 65535), (2, 65537)]
        dlc = [{"cam_block_id": str(b), "cam_block_id_unwrapped": str(u), "dlc_status": "low",
                "head_center_likelihood": "0.2", "neck_likelihood": "0.9"} for b, u in order]
        cands, rows = T.candidates(side, dlc, zones, 100, 100, ["well_side"])
        self.assertEqual([c.frame_idx for c in cands], [0, 1, 2, 3])
        self.assertIs(rows[2], dlc[1])

    def test_sidecar_column_is_used_when_both_files_have_it(self):
        # Format 8 (ADR-0252): the video started at 65533, so the sidecar's
        # first row (2) is already past the restart. Unwrapping the sidecar on
        # its own would call it 2; the written column says 65537, like the DLC.
        zones = ZoneMap.from_dict({"zones": [
            {"name": "HUB", "polygon_norm": [[0, 0], [1, 0], [1, 1], [0, 1]]}]})
        side = [{"frame_idx": "0", "cam_block_id": "2", "cam_block_id_unwrapped": "65537",
                 "track_state": "TRACKING", "track_cx": "10", "track_cy": "10"}]
        dlc = [{"cam_block_id": "65535", "cam_block_id_unwrapped": "65535",
                "dlc_status": "low", "head_center_likelihood": "0.2", "neck_likelihood": "0.9"},
               {"cam_block_id": "2", "cam_block_id_unwrapped": "65537",
                "dlc_status": "low", "head_center_likelihood": "0.3", "neck_likelihood": "0.9"}]
        cands, rows = T.candidates(side, dlc, zones, 100, 100, ["well_side"])
        self.assertEqual([(c.frame_idx, c.likelihood) for c in cands], [(0, 0.3)])
        self.assertIs(rows[0], dlc[1])


class TestSpatialCore(unittest.TestCase):
    def test_cell_and_tally(self):
        self.assertEqual(P.cell_of(43.0, 21.4, 21.5), (2, 0))
        t = P.CellTally()
        t.add({"head_center": 0.1, "neck": 0.9, "tail_base": None}, "HUB")
        t.add({"head_center": 0.8, "neck": 0.9, "tail_base": 0.7}, "HUB")
        t.add({"head_center": 0.1, "neck": 0.2, "tail_base": 0.1}, None)
        self.assertEqual((t.frames, t.head_missed), (3, 1))
        self.assertAlmostEqual(t.share("neck"), 2 / 3)
        self.assertEqual(t.share("nose"), 0.0)
        self.assertEqual(t.zone(), "HUB")

    def test_allocate_is_proportional_and_capped(self):
        self.assertEqual(P.allocate({(0, 0): 3.0, (1, 0): 1.0}, 4, cap=10), {(0, 0): 3, (1, 0): 1})
        # The heavy square is full at 2; the rest goes to the others.
        got = P.allocate({(0, 0): 100.0, (1, 0): 1.0, (2, 0): 1.0}, 5, cap=2)
        self.assertEqual(got, {(0, 0): 2, (1, 0): 2, (2, 0): 1})
        # More asked than the squares can hold: everything full, no more.
        self.assertEqual(sum(P.allocate({(0, 0): 1.0, (1, 0): 1.0}, 9, cap=2).values()), 4)
        self.assertEqual(P.allocate({(0, 0): 0.0}, 3, cap=2), {})

    def test_animal_budgets_follow_miss_rate_with_a_floor(self):
        got = P.animal_budgets({"600": 0.06, "601": 0.06, "602": 0.12}, 75, minimum=12)
        self.assertEqual(sum(got.values()), 75)
        self.assertGreater(got["602"], got["600"])
        self.assertEqual(got["600"], got["601"])
        got = P.animal_budgets({"600": 0.0, "602": 1.0}, 20, minimum=5)
        self.assertEqual(got["600"], 5)

    def test_spread_takes_sessions_in_turn_and_keeps_the_gap(self):
        c = [P.FrameRef("a", 100, 0.0), P.FrameRef("a", 110, 0.1), P.FrameRef("a", 500, 0.2),
             P.FrameRef("b", 100, 0.3)]
        taken = []
        got = P.spread(c, 3, min_gap=50, taken=taken)
        self.assertEqual([(g.session, g.frame_idx) for g in got],
                         [("a", 100), ("b", 100), ("a", 500)])
        self.assertEqual(taken, got)
        # A frame near one already taken in the same session is passed over.
        self.assertEqual(P.spread([P.FrameRef("a", 120, 0.0)], 1, 50, taken), [])


class TestSpatialTool(unittest.TestCase):
    ZONES = ZoneMap.from_dict({"zones": [
        {"name": "HUB", "polygon_norm": [[0, 0], [0.5, 0], [0.5, 0.9], [0, 0.9]]},
        {"name": "CENTRAL_STEM", "polygon_norm": [[0.5, 0], [1, 0], [1, 0.9], [0.5, 0.9]]}]})

    @staticmethod
    def rows(n, x, y, head, body=0.9, start=0):
        side = [{"frame_idx": str(start + i), "cam_block_id": str(start + i + 1),
                 "track_state": "TRACKING", "track_cx": str(x), "track_cy": str(y)}
                for i in range(n)]
        dlc = [{"cam_block_id": str(start + i + 1), "dlc_status": "ok",
                **{f"{p}_likelihood": str(body) for p in P.ALL_PARTS},
                "head_center_likelihood": str(head)} for i in range(n)]
        return side, dlc

    def test_scan_sorts_frames_into_weak_good_and_edge(self):
        scan = T.Scan()
        s1, d1 = self.rows(50, 10, 10, head=0.1)                # HUB, head missed
        s2, d2 = self.rows(50, 80, 10, head=0.9, start=50)      # stem, all found
        s3, d3 = self.rows(10, 10, 95, head=0.0, start=100)     # outside every zone
        share = T.scan_session(scan, "600_x", s1 + s2 + s3, d1 + d2 + d3, self.ZONES,
                               100, 100, cell_px=20, good_every=10)
        self.assertEqual(share, 1.0)
        self.assertEqual(len(scan.weak[(0, 0)]), 50)
        self.assertEqual(sum(len(v) for v in scan.good.values()), 5)
        self.assertEqual(len(scan.edge), 10)
        self.assertEqual((scan.in_zone, scan.in_zone_missed), (100, 50))
        self.assertEqual(scan.cells[(4, 0)].share("head_center"), 1.0)
        self.assertEqual(scan.zones[""].frames, 10)

    def test_scan_reports_a_bad_join(self):
        side, dlc = self.rows(10, 10, 10, head=0.1)
        for r in dlc[:6]:
            r["cam_block_id"] = str(int(r["cam_block_id"]) + 1000)
        self.assertAlmostEqual(T.scan_session(T.Scan(), "600_x", side, dlc, self.ZONES,
                                              100, 100, 20), 0.4)

    def test_scan_joins_on_the_unwrapped_columns_when_both_files_have_them(self):
        side, dlc = self.rows(10, 10, 10, head=0.1)
        for s, d in zip(side, dlc):
            s["cam_block_id_unwrapped"] = d["cam_block_id_unwrapped"] = \
                str(int(s["cam_block_id"]) + 65535)
            d["cam_block_id"] = str(int(d["cam_block_id"]) + 1000)   # raw ids disagree
        self.assertEqual(T.scan_session(T.Scan(), "600_x", side, dlc, self.ZONES,
                                        100, 100, 20), 1.0)

    def test_spatial_skips_a_folder_its_video_check_refuses(self):
        import csv
        import os
        import tempfile
        import types
        from unittest import mock
        with tempfile.TemporaryDirectory() as out:
            a = types.SimpleNamespace(out=out)
            with mock.patch.object(T, "video_problem", return_value="2 video segments"), \
                    mock.patch.object(T, "find_video", return_value="v.mp4"), \
                    mock.patch.object(T, "read_table") as read:
                self.assertEqual(T.run_spatial(a, {"600_x": "b"}, ["600_x"]), 1)
            read.assert_not_called()
            with open(os.path.join(out, "sessions.csv"), encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
        self.assertEqual([(r["session"], r["status"]) for r in rows],
                         [("600_x", "skipped: 2 video segments")])

    def test_plan_spends_the_budget_by_kind(self):
        scan = T.Scan()
        s1, d1 = self.rows(2000, 10, 10, head=0.1)
        s2, d2 = self.rows(2000, 80, 10, head=0.9, start=2000)
        s3, d3 = self.rows(200, 10, 95, head=0.0, start=4000)
        T.scan_session(scan, "600_x", s1 + s2 + s3, d1 + d2 + d3, self.ZONES, 100, 100, 20)
        picks = T.plan({"600": scan}, budget=10, cap=10, good_share=0.1,
                       edge_per_animal=2, min_gap=50)
        kinds = [p.kind for p in picks]
        self.assertEqual((kinds.count("good"), kinds.count("edge"), kinds.count("weak")), (1, 2, 7))
        frames = sorted(p.ref.frame_idx for p in picks)
        self.assertTrue(all(b - a >= 50 for a, b in zip(frames, frames[1:])))

    def test_weak_squares_weighted_by_rate_times_sqrt_time(self):
        # Busy square: 1000 frames, 50 missed (5%); quiet square: 100 frames,
        # 50 missed (50%). By count they tie; rate x sqrt(time) favours the quiet one.
        scan = T.Scan()
        sa, da = self.rows(950, 10, 10, head=0.9)
        sb, db = self.rows(50, 10, 10, head=0.1, start=950)
        sc, dc = self.rows(50, 80, 10, head=0.9, start=1000)
        sd, dd = self.rows(50, 80, 10, head=0.1, start=1050)
        T.scan_session(scan, "600_x", sa + sb + sc + sd, da + db + dc + dd, self.ZONES,
                       100, 100, 20)
        picks = T.plan({"600": scan}, budget=3, cap=10, good_share=0.0,
                       edge_per_animal=0, min_gap=1)
        by = {c: sum(1 for p in picks if p.cell == c) for c in [(0, 0), (4, 0)]}
        self.assertEqual(by, {(0, 0): 1, (4, 0): 2})

    def test_select_sessions_by_date_animal_and_roster(self):
        bundles = {s: "" for s in ["600_20261026_100000", "600_20261027_100000",
                                   "601_20261201_100000", "000_20261101_100000"]}
        got = T.select_sessions(bundles, [], "20261027", "", [], ["600", "601"])
        self.assertEqual(got, ["600_20261027_100000", "601_20261201_100000"])
        self.assertEqual(T.select_sessions(bundles, [], "20261027", "20261130", ["600"], None),
                         ["600_20261027_100000"])
        self.assertEqual(T.select_sessions(bundles, ["x"], "", "", [], None), ["x"])


if __name__ == "__main__":
    unittest.main()
